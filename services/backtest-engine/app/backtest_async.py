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
    return deepcopy({key: job.get(key) for key in keys if key in job})


def _append_log(job, level, event_type, message):
    job["logs"].append({"timestamp": _now(), "level": level,
                        "event_type": event_type, "message": message})
    job["logs"] = job["logs"][-200:]


def _prune_finished_jobs() -> None:
    finished = [key for key, job in _JOBS.items()
                if job["status"] in ("completed", "failed", "cancelled")
                and key != _ACTIVE_JOB_ID]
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
            "current_status": event.get("message", job["current_status"]),
        })
        if event.get("log"):
            job["logs"].append(event["log"])
            job["logs"] = job["logs"][-200:]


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
        if _ACTIVE_JOB_ID == job_id:
            _ACTIVE_JOB_ID = None
        _prune_finished_jobs()


def start_backtest_job(payload: dict[str, Any]) -> dict[str, Any]:
    global _ACTIVE_JOB_ID
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_run_payload"}
    with _LOCK:
        if _ACTIVE_JOB_ID is not None:
            active = _JOBS[_ACTIVE_JOB_ID]
            return {"ok": False, "error": "backtest_already_running",
                    "active_job_id": _ACTIVE_JOB_ID,
                    "active_run_id": active.get("run_id")}
        try:
            storage = run_storage_status(payload.get("backtest_persistent_feature_cache_path"))
        except Exception as exc:
            return {"ok": False, "error": "backtest_storage_probe_failed", "details": str(exc)}
        if storage["admission_blockers"]:
            return {"ok": False, "error": "backtest_storage_admission_blocked", "storage": storage}
        job_id = uuid.uuid4().hex
        cancel_event = _CTX.Event()
        job = {
            "ok": True, "job_id": job_id, "status": "queued", "run_id": None,
            "created_at": _now(), "started_at": None, "completed_at": None,
            "started_at_monotonic": None, "elapsed_seconds": 0.0,
            "estimated_remaining_seconds": None, "progress_pct": 0.0,
            "candles_processed": 0, "cycles_processed": 0, "trades_generated": 0,
            "current_simulated_date": None, "current_status": "queued",
            "logs": [], "payload": deepcopy(payload), "result": None, "error": None,
            "cancel_requested": False, "cancel_event": cancel_event,
            "worker_pid": None, "worker_exitcode": None, "worker_signal": None,
        }
        _append_log(job, "INFO", "ASYNC_JOB_CREATED", "Backtest async job queued.")
        thread = threading.Thread(target=_monitor, args=(job_id,),
                                  name=f"backtest-monitor-{job_id[:8]}", daemon=True)
        job["thread"] = thread
        _JOBS[job_id] = job
        _ACTIVE_JOB_ID = job_id
        try:
            thread.start()
        except Exception as exc:
            _ACTIVE_JOB_ID = None
            job.update(status="failed", current_status="failed", completed_at=_now(),
                       error="worker_monitor_start_failed")
            job["result"] = {"ok": False, "error": job["error"], "details": str(exc)}
            return {"ok": False, "job_id": job_id, **job["result"]}
        return {"ok": True, "job_id": job_id, "job": _public(job)}


def run_backtest_sync(payload: dict[str, Any]) -> dict[str, Any]:
    # The legacy synchronous API must share the same admission/isolated worker
    # rather than bypass the single-run gate with an in-process execution.
    started = start_backtest_job(payload)
    if not started.get("ok"):
        return started
    with _LOCK:
        job = _JOBS[started["job_id"]]
        thread = job["thread"]
    thread.join()
    with _LOCK:
        return deepcopy(job.get("result") or {"ok": False, "error": "worker_exited_without_result"})


def get_backtest_job(job_id: str) -> dict[str, Any]:
    with _LOCK:
        job = _JOBS.get(str(job_id))
        if not job:
            return {"ok": False, "error": "job_not_found", "job_id": job_id,
                    "active_job_id": _ACTIVE_JOB_ID,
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
        return {"ok": db_error is None, "version": "phase19c_hf2",
                "storage": storage, "environment": runtime_environment(),
                "worker_process_mode": "spawn", "engine_pid": os.getpid(),
                "active_job": ({k: active.get(k) for k in ("job_id","run_id","status","worker_pid","current_status")} if active else None),
                "incomplete_runs": rows, "db_error": db_error,
                "possibly_interrupted_runs": rows if active is None and db_error is None else [],
                "note": "Single-engine assumption; incomplete rows with no active job may be orphaned. No rows auto-rewritten."}
