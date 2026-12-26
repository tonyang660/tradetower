# TradeTower — Phase 19E.3.5D queue, progress recovery and unrestricted dates
2026-12-26. Research infrastructure only; unchanged strategy and portfolio research roadmap.

## Scope

* No date cutoff in V2.1 run validation for any sleeve or mode. Date syntax, date ordering (if an end is supplied), artifact SHA-256, source contract, model schema, dataset 1 and ordinary strategy validation still apply. Actual dataset coverage is separately checked. Start before 2024 is flagged as retrospective (may overlap classifier fit); start in 2024 is flagged as classifier validation period. Warnings do not block runs. Keep model.py and core.py byte-identical so the frozen artifact remains usable.
* Both dashboard POST /backtest/start (proxy) and terminal POST /backtests/start on port 8114 use the same engine-side serial FIFO. One isolated spawned worker at a time. Requests are validated using the same normalized config as the worker and existing storage admission; worker checks again before execution. Pending configurations are copied and immutable from the submitted client's perspective. The active slot is not released until worker exit and reconciliation, including crashes and cooperative cancellation. Up to 50 waiting jobs. Queued cancellation does not start a worker or create a backtest_runs row. Legacy sync /backtests/run shares the FIFO but may time out waiting; prefer async start.
* Public GET /backtests/jobs (dashboard /backtest/jobs) lists active, FIFO queued and up to 50 recently terminal jobs without logs, payload or result bundle. GET /backtests/progress?job_id=... (or ?run_id=...) retrieves selected job data. Job ID is assigned at submission; database run ID at actual worker initialization. History merges live job list with persisted runs, avoids duplicate active rows and exposes failed/cancelled pre-run jobs. It polls summaries separately from selected job progress. Refreshing or navigating away/reopening the page does not stop a job. On page entry the active job is automatically selected if present, and History can reopen any retained job. Cancel works on selected active or queued job. Displayed progress retains the bounded 200 latest logs, including stage markers and throttled cycle milestones. Temporary progress request errors retry; a missing job registry entry is explicitly reported. Completed jobs with a saved run can open Results; incomplete legacy rows without live jobs are labeled as such and saved data can be inspected.
* Chosen deliberately: queue and live snapshots remain in engine memory, as in the existing process-isolated job registry. Browser reload/navigation is safe, engine/container restart is NOT: pending jobs disappear and interrupted running DB rows may remain. No automatic replay, no DB migration, no changes to historical cache namespace, simulation parameters, accounting or paper/live services. Completed saved results remain in Postgres. Do not rebuild while active or queued jobs exist. When a submission response is lost, inspect jobs/history before resubmitting; no auto-retry or deduplication across requests.

## Install

Copy ZIP to staging1 and extract into ~/phase19_queue_bundle outside the repository. Confirm engine idle before installing. Run only if no active job and zero queued jobs.

```bash
cd ~/apps/trading-platform/infra/staging
curl -fsS http://localhost:8114/backtests/runtime | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p.get("ok") and not p.get("db_error") and not p.get("active_job") and not p.get("queued_count",0),p;print("Engine idle; no queued jobs")'
cd ~/apps/trading-platform
python3 ~/phase19_queue_bundle/maintenance/phase19_queue/apply.py
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-api dashboard-web
curl -fsS http://localhost:8114/backtests/jobs | python3 -m json.tool
curl -fsS http://localhost:8112/backtest/jobs | python3 -m json.tool
```

If STOP, send error; do not bypass source hashes. Installer accepts known pre-HF1 or HF1 validation source, all other files current checked GitHub. No tests or backup package. Hard-refresh browser after web rebuild.

## Queue all four frozen Trend Long transfer runs from terminal

New batch helper supersedes previous start_run.py, same configs byte-for-byte from Phase 19E.3.5D. First validates all requested cases and native dataset metadata before submitting any. Submit only cases not already submitted/completed; don't duplicate runs after a lost reply.

```bash
cd ~/apps/trading-platform/infra/staging
P=~/phase19_queue_bundle/maintenance/phase19_queue
python3 "$P/start_run.py" 2024-channel 2024-expansion 2026-channel 2026-expansion --start
```

Omit --start to validate without submission. A single argument works too. First starts if idle, remaining wait FIFO; if an unrelated job runs all wait. Prints job ID and queue position (run ID appears after worker starts). Direct JSON submissions use:
```bash
curl -fsS -X POST http://localhost:8114/backtests/start \
  -H 'Content-Type: application/json' --data-binary @your_config.json
```
UI uses same endpoint through dashboard API. Display queue and check live progress:
```bash
curl -fsS http://localhost:8114/backtests/jobs | python3 -m json.tool
curl -fsS "http://localhost:8114/backtests/progress?job_id=YOUR_JOB_ID" | python3 -m json.tool
# Or once the database run ID is known:
curl -fsS "http://localhost:8114/backtests/progress?run_id=120" | python3 -m json.tool
```
Cancel a job (queued removes from FIFO; active cooperative):
```bash
curl -fsS -X POST http://localhost:8114/backtests/cancel \
  -H 'Content-Type: application/json' -d '{"job_id":"YOUR_JOB_ID"}'
```

After completion, use the previous bundle's small extractor with actual completed DB run IDs:
```bash
python3 ~/phase19e35d_bundle/maintenance/phase19e35d/collect_metrics.py 120 121 122 123
```
IDs are examples. No exports or Monte Carlo necessary. Research remains isolated Trend Long comparisons of channel vs expansion in 2024 and H1 2026; 2024 not independent holdout and H1 2026 not guaranteed untouched. No strategy tweaks/retraining or live actions.

## Quick staging verification
1. Submit two jobs (or the four frozen cases). History should show one running and remaining queued in order.
2. Reload/navigate away and back. History -> Progress restores selected job's cycles, status, simulated date, elapsed/ETA and recent logs. Select queued job to see its slot; optionally cancel a disposable queued job to see positions shift. Do not cancel desired comparison jobs.
3. When first worker finishes, next queued job starts without browser open. Completed results remain inspectable. Confirm no overlapping active workers through /backtests/jobs or docker stats.
4. Confirm earlier date validation with a data-supported V2.1 window, and artifact SHA remains same. Historical validation warning is expected.

Local verification: current repository files fetched and hash-guarded. Python compile and simulated date validation (real validation implementation, stub model file load/registry), real multiprocessing spawn tests with a small simulated runner covering serial FIFO, concurrent admissions, queue cap, progress retrieval by run ID, queued cancellation, cooperative active cancellation, abnormal child exit and successor handoff, sync caller wait; TypeScript noEmit on modified page/API/types and current imported components with repository npm dependencies. Actual staging Docker rebuild, database and visual verification pending. No git push or production changes.
