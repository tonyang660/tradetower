from __future__ import annotations

import faulthandler
import multiprocessing as mp
import os
import signal
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from backtest_storage import run_storage_status, runtime_environment

# Spawn starts a fresh interpreter instead of forking a multithreaded HTTP
# process that may already have imported pandas, Arrow or other native libraries.
_CTX = mp.get_context("spawn")
_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.RLock()
_ACTIVE_JOB_ID: str | None = None
_PENDING: deque[str] = deque()
_MAX_QUEUED_JOBS = 50
_MAX_FINISHED_JOBS = 50


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _elapsed(job: dict[str, Any]) -> float:
    start = job.get("started_at_monotonic")
    if not start:
        return float(job.get("elapsed_seconds") or 0.0)
    return max(0.0, time.monotonic() - float(start))


def _public(job: dict[str, Any]) -> dict[str, Any]:
    # A response must not expose mutable lists/dicts that another thread can
    # change during JSON encoding, nor internal IPC handles and thread objects.
    keys = (
        "ok", "job_id", "status", "run_id", "created_at", "started_at",
        "completed_at", "elapsed_seconds", "estimated_remaining_seconds",
        "progress_pct", "candles_processed", "cycles_processed",
        "trades_generated", "current_simulated_date", "current_status", "logs",
        "payload", "result", "error", "cancel_requested", "worker_pid",
        "worker_exitcode", "worker_signal",
    )
    public = deepcopy({key: job.get(key) for key in keys if key in job})
    public["queue_position"] = _queue_position(job["job_id"])
    return public


def _queue_position(job_id: str) -> int | None:
    try:
        return _PENDING.index(job_id) + 1
    except ValueError:
        return None


def _job_summary(job: dict[str, Any]) -> dict[str, Any]:
    # No logs, result bundle, or full configuration in list polls.
    keys = ("job_id", "status", "run_id", "created_at", "started_at",
            "completed_at", "progress_pct", "current_status", "cancel_requested", "error")
    out = {k: job.get(k) for k in keys}
    out["queue_position"] = _queue_position(job["job_id"])
    for k in ("strategy_name", "start_time", "end_time", "v2_sleeve", "v21_trend_long_mode", "v21_sleeve_management", "v21_trend_management"):
        out[k] = job["payload"].get(k)
    return out


def list_backtest_jobs() -> dict[str, Any]:
    with _LOCK:
        active = [_job_summary(_JOBS[_ACTIVE_JOB_ID])] if _ACTIVE_JOB_ID else []
        queued = [_job_summary(_JOBS[key]) for key in _PENDING]
        terminal = sorted(
            (j for j in _JOBS.values() if j["status"] in ("completed", "failed", "cancelled")),
            key=lambda j: j.get("completed_at") or "", reverse=True,
        )
        return {"ok": True, "active_job_id": _ACTIVE_JOB_ID,
                "queued_count": len(queued),
                "jobs": active + queued + [_job_summary(j) for j in terminal]}


def _append_log(job, level, event_type, message):
    job["logs"].append({"timestamp": _now(), "level": level,
                        "event_type": event_type, "message": message})
    job["logs"] = job["logs"][-200:]


def _prune_finished_jobs() -> None:
    finished = sorted(
        (key for key, job in _JOBS.items()
         if job["status"] in ("completed", "failed", "cancelled") and key != _ACTIVE_JOB_ID),
        key=lambda key: _JOBS[key].get("completed_at") or "",
    )
    for key in finished[:-_MAX_FINISHED_JOBS]:
        _JOBS.pop(key, None)


def _run_worker(payload, cancel_event, sender):
    """Only the fresh worker executes the simulation/native data path."""
    faulthandler.enable(all_threads=True)
    print(f"[backtest-worker] START pid={os.getpid()}", file=sys.stderr, flush=True)
    try:
        from runner import run_backtest

        def progress(event):
            # Stage markers are useful even if the worker subsequently dies
            # before it can persist another log or deliver its final result.
            if event.get("message") != "Backtest cycle progress":
                print(f"[backtest-worker] run={event.get('run_id')} "
                      f"stage={event.get('message')}", file=sys.stderr, flush=True)
            sender.send(("progress", event))

        result = run_backtest(payload, progress_callback=progress, cancel_event=cancel_event)
        sender.send(("result", result))
    except Exception as exc:
        traceback.print_exc()
        sender.send(("result", {
            "ok": False, "error": "async_worker_failed",
            "details": f"{type(exc).__name__}: {exc}",
        }))
    finally:
        sender.close()


def _mark_failed_record(run_id: int, error: str) -> bool:
    """Only mark a known worker-owned incomplete backtest after it has exited.

    Keep any already terminal run or partially written audit evidence intact.
    No automatic edits of unknown/legacy orphan IDs.
    """
    from db import get_conn
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE backtest_runs
               SET status='failed', completed_at=NOW(), error=%s
               WHERE run_id=%s AND status IN ('created','running')
               RETURNING run_id""",
            (error, run_id),
        )
        return cur.fetchone() is not None


def _signal_name(exitcode):
    if exitcode is not None and exitcode < 0:
        try:
            return signal.Signals(-exitcode).name
        except ValueError:
            return f"signal_{-exitcode}"
    return None


def _apply_progress(job_id, event):
    with _LOCK:
        job = _JOBS[job_id]
        elapsed = _elapsed(job)
        previous_stage = job.get("current_status")
        pct = max(0.0, min(100.0, float(event.get("progress_pct", job["progress_pct"]) or 0.0)))
        # Do not release the active slot or advertise terminal state on a
        # progress packet. The child must actually finish and be reaped.
        job.update({
            "run_id": event.get("run_id") or job.get("run_id"),
            "elapsed_seconds": elapsed,
            "estimated_remaining_seconds": max(0.0, elapsed * (100.0-pct)/pct) if 0 < pct < 100 else None,
            "progress_pct": pct,
            "candles_processed": int(event.get("candles_processed", job["candles_processed"]) or 0),
            "cycles_processed": int(event.get("cycles_processed", job["cycles_processed"]) or 0),
            "trades_generated": int(event.get("trades_generated", job["trades_generated"]) or 0),
            "current_simulated_date": event.get("current_simulated_date", job["current_simulated_date"]),
            "current_status": "cancel_requested" if job["cancel_requested"] else event.get("message", job["current_status"]),
        })
        if event.get("log"):
            job["logs"].append(event["log"])
            job["logs"] = job["logs"][-200:]
        else:
            message = event.get("message")
            if message == "Backtest cycle progress":
                # Record bounded milestones, not one log for every cycle packet.
                if (pct - job.get("last_progress_log_pct", -1.0) >= 1.0
                        or elapsed - job.get("last_progress_log_elapsed", -60.0) >= 60.0):
                    _append_log(job, "INFO", "BACKTEST_CYCLE_PROGRESS",
                                f"{job['cycles_processed']} cycles · {pct:.1f}% · {job['current_simulated_date'] or '—'}")
                    job["last_progress_log_pct"] = pct
                    job["last_progress_log_elapsed"] = elapsed
            elif message and message != previous_stage:
                _append_log(job, "INFO", "BACKTEST_STAGE", str(message))


def _monitor(job_id: str) -> None:
    global _ACTIVE_JOB_ID
    receiver = sender = process = None
    result = None
    exitcode = None
    monitor_error = None
    started = False
    with _LOCK:
        job = _JOBS[job_id]
        job["status"] = "running"
        job["started_at"] = _now()
        job["started_at_monotonic"] = time.monotonic()
        job["current_status"] = "Starting isolated worker"
        payload = job["payload"]
        cancel_event = job["cancel_event"]
        _append_log(job, "INFO", "ASYNC_JOB_STARTED", "Starting isolated backtest worker.")

    try:
        receiver, sender = _CTX.Pipe(duplex=False)
        process = _CTX.Process(target=_run_worker,
                               args=(payload, cancel_event, sender),
                               name=f"backtest-worker-{job_id[:8]}")
        process.start()
        started = True
        sender.close()
        sender = None
        with _LOCK:
            job["worker_pid"] = process.pid
        while True:
            if receiver.poll(0.25):
                try:
                    kind, value = receiver.recv()
                except EOFError:
                    break
                if kind == "progress":
                    _apply_progress(job_id, value)
                elif kind == "result":
                    result = value
            elif not process.is_alive():
                # Drain the pipe before terminating the loop, including any
                # result/progress sent immediately before the child exited.
                if not receiver.poll():
                    break
        process.join()
        exitcode = process.exitcode
    except Exception as exc:
        monitor_error = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        if started:
            # Infrastructure/IPC failure only, not an ordinary job cancellation.
            # Never allow another run to start while this child is still alive.
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
                if process.is_alive():
                    process.kill()
            process.join()
            exitcode = process.exitcode
    finally:
        if sender is not None:
            sender.close()
        if receiver is not None:
            receiver.close()
        if process is not None:
            process.close()

    worker_signal = _signal_name(exitcode)
    with _LOCK:
        run_id = job.get("run_id")
    if isinstance(result, dict):
        run_id = result.get("run_id") or run_id
    if monitor_error:
        result = {"ok": False, "error": "worker_monitor_failed", "details": monitor_error}
    elif exitcode != 0:
        result = {"ok": False, "error": "backtest_worker_crashed",
                  "worker_exitcode": exitcode, "worker_signal": worker_signal,
                  "details": "Worker exited abnormally; inspect backtest-engine logs for fatal Python traceback."}
    elif not isinstance(result, dict):
        result = {"ok": False, "error": "worker_exited_without_result",
                  "worker_exitcode": exitcode}
    if run_id is not None:
        result.setdefault("run_id", run_id)
    if not result.get("ok") and not result.get("cancelled") and run_id is not None:
        try:
            detail = result.get("details") or result.get("error") or "unknown"
            if worker_signal:
                detail = f"{worker_signal} (exitcode {exitcode})"
            error = f"phase19c_hf2:{result.get('error')}: {detail}"
            result["incomplete_run_marked_failed"] = _mark_failed_record(run_id, error)
        except Exception as exc:
            # A DB outage must not hide the original failure or leave the
            # in-memory active slot blocked. Operator can inspect runtime.
            result["run_reconciliation_error"] = str(exc)
            traceback.print_exc()

    with _LOCK:
        cancelled = bool(result.get("cancelled"))
        status = "cancelled" if cancelled else "completed" if result.get("ok") else "failed"
        job.update({
            "status": status, "current_status": status,
            "run_id": run_id, "completed_at": _now(),
            "elapsed_seconds": _elapsed(job), "estimated_remaining_seconds": 0.0,
            "progress_pct": 100.0 if result.get("ok") else job["progress_pct"],
            "result": result, "error": result.get("error"),
            "worker_exitcode": exitcode, "worker_signal": worker_signal,
        })
        _append_log(job, "INFO" if result.get("ok") else "WARN",
                    "ASYNC_JOB_FINISHED", f"Backtest worker {status}; exitcode={exitcode}, signal={worker_signal}.")
        job.pop("cancel_event", None)
        job.pop("thread", None)
        job["done_event"].set()
        if _ACTIVE_JOB_ID == job_id:
            _ACTIVE_JOB_ID = None
        _prune_finished_jobs()
        _dispatch_next_locked()


def _dispatch_next_locked() -> None:
    """Start only the head of the queue, while holding _LOCK.

    The monitor releases the slot only after the isolated child is reaped.
    Never start a second monitor while a job owns the active slot.
    """
    global _ACTIVE_JOB_ID
    while _ACTIVE_JOB_ID is None and _PENDING:
        job_id = _PENDING.popleft()
        job = _JOBS[job_id]
        _ACTIVE_JOB_ID = job_id
        job.update(status="running", current_status="Starting isolated worker")
        try:
            job["cancel_event"] = _CTX.Event()
            thread = threading.Thread(target=_monitor, args=(job_id,),
                                      name=f"backtest-monitor-{job_id[:8]}", daemon=True)
            job["thread"] = thread
            thread.start()
        except Exception as exc:
            _ACTIVE_JOB_ID = None
            job.update(status="failed", current_status="failed", completed_at=_now(),
                       error="worker_monitor_start_failed")
            job["result"] = {"ok": False, "error": job["error"], "details": str(exc)}
            _append_log(job, "ERROR", "ASYNC_JOB_START_FAILED", str(exc))
            job.pop("cancel_event", None)
            job.pop("thread", None)
            job["done_event"].set()
            _prune_finished_jobs()


def start_backtest_job(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_run_payload"}
    # Validate the same normalized configuration the worker will execute;
    # reject an invalid terminal/UI request before occupying a queue slot.
    try:
        from runner import _normalize_config
        from strategies.validation import validate_strategy_run_config
        validation = validate_strategy_run_config(_normalize_config(payload))
    except Exception as exc:
        return {"ok": False, "error": "invalid_run_config", "details": str(exc)}
    if not validation.get("valid"):
        return {"ok": False, "error": "strategy_validation_failed", "validation": validation}
    # Preserve existing automatic storage admission. Runner checks again at
    # actual execution, since free space can change while awaiting the slot.
    try:
        storage = run_storage_status(payload.get("backtest_persistent_feature_cache_path"))
    except Exception as exc:
        return {"ok": False, "error": "backtest_storage_probe_failed", "details": str(exc)}
    if storage["admission_blockers"]:
        return {"ok": False, "error": "backtest_storage_admission_blocked", "storage": storage}
    with _LOCK:
        if len(_PENDING) >= _MAX_QUEUED_JOBS:
            return {"ok": False, "error": "backtest_queue_full", "max_queued": _MAX_QUEUED_JOBS}
        job_id = uuid.uuid4().hex
        job = {
            "ok": True, "job_id": job_id, "status": "queued", "run_id": None,
            "created_at": _now(), "started_at": None, "completed_at": None,
            "started_at_monotonic": None, "elapsed_seconds": 0.0,
            "estimated_remaining_seconds": None, "progress_pct": 0.0,
            "candles_processed": 0, "cycles_processed": 0, "trades_generated": 0,
            "current_simulated_date": None, "current_status": "Waiting for worker",
            "logs": [], "payload": deepcopy(payload), "result": None, "error": None,
            "cancel_requested": False, "done_event": threading.Event(),
            "worker_pid": None, "worker_exitcode": None, "worker_signal": None,
        }
        _append_log(job, "INFO", "ASYNC_JOB_CREATED", "Backtest async job queued.")
        _JOBS[job_id] = job
        _PENDING.append(job_id)
        _dispatch_next_locked()
        if job["status"] == "failed":
            return {"ok": False, "job_id": job_id, **job["result"], "job": _public(job)}
        return {"ok": True, "job_id": job_id, "job": _public(job)}


def run_backtest_sync(payload: dict[str, Any]) -> dict[str, Any]:
    # Legacy synchronous callers still share the same FIFO; prefer /start
    # for long jobs. A synchronous call waits without retaining the queue lock.
    # Hold the lock across admission and lookup so even a very fast job cannot
    # be pruned before this waiter obtains its reference.
    with _LOCK:
        started = start_backtest_job(payload)
        if not started.get("ok"):
            return started
        job = _JOBS[started["job_id"]]
    job["done_event"].wait()
    with _LOCK:
        return deepcopy(job.get("result") or {"ok": False, "error": "worker_exited_without_result"})


def get_backtest_job(job_id: str, run_id: int | None = None) -> dict[str, Any]:
    with _LOCK:
        if not job_id and run_id is not None:
            job = next((j for j in _JOBS.values() if j.get("run_id") == run_id), None)
            if job:
                job_id = job["job_id"]
        else:
            job = _JOBS.get(str(job_id))
        if not job:
            return {"ok": False, "error": "job_not_found", "job_id": job_id,
                    "active_job_id": _ACTIVE_JOB_ID, "run_id": run_id,
                    "hint": "Job registry is in memory. Check /backtests/runtime and persistent run history; do not blindly resubmit."}
        if job.get("status") == "running":
            job["elapsed_seconds"] = _elapsed(job)
        return {"ok": True, "job_id": job_id, "job": _public(job)}


def cancel_backtest_job(job_id: str) -> dict[str, Any]:
    with _LOCK:
        job = _JOBS.get(str(job_id))
        if not job:
            return {"ok": False, "error": "job_not_found", "job_id": job_id}
        if job["status"] not in ("queued", "running"):
            return {"ok": False, "error": "job_already_terminal", "job_id": job_id, "job": _public(job)}
        job["cancel_requested"] = True
        if job_id in _PENDING:
            _PENDING.remove(job_id)
            job.update(status="cancelled", current_status="cancelled", completed_at=_now(),
                       error="backtest_cancel_requested",
                       result={"ok": False, "cancelled": True, "error": "backtest_cancel_requested"})
            _append_log(job, "WARN", "ASYNC_JOB_CANCELLED", "Queued backtest cancelled before launch.")
            job["done_event"].set()
            public = _public(job)
            _prune_finished_jobs()
            return {"ok": True, "job_id": job_id, "job": public}
        job["current_status"] = "cancel_requested"
        job["cancel_event"].set()
        _append_log(job, "WARN", "ASYNC_JOB_CANCEL_REQUESTED", "Cooperative cancellation requested.")
        return {"ok": True, "job_id": job_id, "job": _public(job)}


def get_backtest_runtime() -> dict[str, Any]:
    """Read-only diagnostics. Incomplete rows are not automatically rewritten."""
    from db import get_conn
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT run_id, status, started_at, completed_at FROM backtest_runs
                   WHERE status IN ('created','running') ORDER BY run_id DESC LIMIT 50"""
            )
            rows = [dict(zip(("run_id", "status", "started_at", "completed_at"), row)) for row in cur.fetchall()]
        db_error = None
    except Exception as exc:
        rows = []
        db_error = str(exc)
    try:
        storage = run_storage_status()
    except Exception as exc:
        storage = {"error": str(exc)}
    with _LOCK:
        active = _public(_JOBS[_ACTIVE_JOB_ID]) if _ACTIVE_JOB_ID else None
        return {"ok": db_error is None, "version": "phase19_queue_v1",
                "storage": storage, "environment": runtime_environment(),
                "worker_process_mode": "spawn", "engine_pid": os.getpid(),
                "active_job": ({k: active.get(k) for k in ("job_id","run_id","status","worker_pid","current_status")} if active else None),
                "queued_jobs": [_job_summary(_JOBS[key]) for key in _PENDING],
                "queued_count": len(_PENDING),
                "incomplete_runs": rows, "db_error": db_error,
                "possibly_interrupted_runs": rows if active is None and db_error is None else [],
                "note": "Single-engine in-memory queue; engine restart loses queued jobs. Incomplete rows with no active job may be orphaned. No rows auto-rewritten."}
