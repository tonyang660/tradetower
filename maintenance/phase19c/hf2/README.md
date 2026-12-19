# TradeTower — Phase 19C HF2: backtest cache capacity, reproducibility and performance
Status: HF2A storage recovery accepted on staging (root LV +40 GiB, from 58.47 to 98.47 GiB).
HF2B–D implementation ready for staging, not yet accepted. This overlay requires HF1 already applied.

## Why
Run 95 (C1 2025 Q1, 18 symbols, one feature worker) had zero persistent hits, 21,402 misses,
21,376 writes, ~828 ms/cycle; 641s feature wall time through cycle 825. Run 92 in August
had 2.72m hits/0 misses (~339 ms/cycle). Legacy namespace began 1aefa767..., current
namespace d01cb496...; either production source/schema or Pandas/NumPy changed. The
exact changed input has not been established. Cache was 24 GiB, shared staging root
and Postgres filesystem 99% full. It is important not to force old namespace use.

## Changes and defaults
- `backtest_storage.py`: admission before worker launch and before run record; runtime
  critical checks at most every five seconds, evaluated between simulation cycles and
  after warmup. A critical condition stops the run through its failure path, not a
  fake completion. No new SQL tables, migrations or trading logic.
- Environment variables (GiB = 2^30 bytes):
  - `BACKTEST_CACHE_BUDGET_GIB=40`: soft aggregate file budget for standard dataset
    SQLite files (main + WAL + SHM + journal) under BACKTEST_FEATURE_CACHE_ROOT plus
    active custom cache path; SQLite main-file max_page_count is a second backstop.
  - `BACKTEST_DISK_WARNING_PCT=80`
  - `BACKTEST_CACHE_WRITE_STOP_PCT=85`: existing hits remain usable after writes
    suspend; misses compute exactly and are not stored.
  - `BACKTEST_DISK_CRITICAL_PCT=95`: new-run admission refused and in-flight run failed.
  - `BACKTEST_MIN_FREE_GIB=10`: new-run refusal and cache-write suspension.
  - `BACKTEST_CRITICAL_FREE_GIB=5`: in-flight run failed (leaves recovery headroom).
  Checks cover container root, default historical data mount, configured cache root
  and active custom cache path when known. Postgres on a different/remote mount
  requires its own host monitoring. Shared root was verified on staging. Thresholds
  are conservative, not an OS disk quota: SQLite page allocation/WAL, competing
  writers, logs, and a mount becoming full between checks can still exceed them.
- Bounded batches: 128 blocks / 4 MiB trigger, oversized payloads skipped, disk
  checks before each transaction, conservative pending/WAL estimate; on any
  flush failure roll back and discard batch rather than accumulate memory or
  retry forever. Write suspension is sticky until the next run; no automatic
  eviction, namespace deletion, or VACUUM. Existing caches can be opened read-only
  at capacity. 64 MiB SQLite page-cache target, 2s busy timeout.
- Canonical closed-candle memo: only retains previous fetch window per symbol/timeframe.
  Frozen LocalCandle/CandleBar scalar fields and strong references allow overlap reuse.
  Unknown/mutable row types fall back to the original normalization path.
  All candle dictionaries exposed to computations are copies. Concatenation of
  per-row canonical JSON bytes produces **identical** v1 full-window hash; keeps
  namespace, pickle/zlib encoding, indicator outputs, execution and warmup unchanged.
  Decompression occurs outside the SQLite lock. No unsafe weak keys, lookahead,
  automatic multi-worker changes, or changes to indicator calculations.
- Runtime endpoint retains HF1 worker/job interface, now version phase19c_hf2
  with disk states and installed dependency versions; logs record namespace
  inputs, read/encode/decode/flush/key durations, budget and suspension reason.
  Performance diagnostics are additive (same stage counters plus HF2).
- Dependency lock must be generated from current staging image using included
  script before building. This deliberately avoids guessing the installed
  package versions or invalidating the existing warm namespace. Python base
  image tag remains python:3.12-slim; compare logged Python version and source
  hash. A full immutable image digest can be pinned later once verified.

## Install (only backtest engine)

1. From ~/apps/trading-platform/infra/staging confirm there is no active job:
   ```bash
   curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool
   ```
   Expect active_job=null, db_error=null. If run 95 is still active, cancel it via
   UI or HF1 cancellation endpoint and wait until worker exits. Do not destroy cache
   files or rebuild while a job is active. If run 95 was cancelled, it should already
   be terminal; do not reconcile it to failed merely because it was incomplete.

2. Unzip patch to a separate directory. From repo root verify existing HF1 files,
   substituting the absolute extracted patch path:
   ```bash
   cd ~/apps/trading-platform
   PATCH=/tmp/tradetower-hf2
   sha256sum -c "$PATCH/maintenance/phase19c/hf2/base_sha256.txt"
   ```
   If any mismatch or same-name new module already exists, stop and reconcile local
   changes instead of blindly overwriting. Preserve Git state or file backup.
   Copy only the supplied overlay:
   ```bash
   cp -a "$PATCH/services/." services/
   cp -a "$PATCH/maintenance/." maintenance/
   ```

3. Capture the dependency lock from the still-running HF1 container BEFORE building:
   ```bash
   bash maintenance/phase19c/hf2/capture_runtime_lock.sh
   ```
   This creates services/backtest-engine/requirements.lock from pip freeze,
   verifies exact pins and pip check, refuses a differing existing lock. Commit
   the generated lock with the overlay. The Dockerfile now requires this generated
   file; no arbitrary lock is included. If capture fails, do not build or start
   using unverified packages.
   ```bash
   cd infra/staging
   docker compose build backtest-engine
   docker compose up -d --no-deps backtest-engine
   docker compose exec -T backtest-engine python -m pip freeze > /tmp/hf2-after-pip.txt
   diff -u ../../services/backtest-engine/requirements.lock /tmp/hf2-after-pip.txt
   docker compose exec -T backtest-engine python -m pip check
   curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool
   ```
   Expect no pip diff, version phase19c_hf2, no storage admission blockers,
   no new interrupted rows. No rebuild of production/evaluator/dashboard.
   If Python or package versions differ, do not use new runs as comparable
   research data until reconciled. Cache namespace should remain d01cb496...
   if source/schema/dependencies are unchanged. Do not reuse incompatible namespace.

4. Reconcile only the six confirmed interrupted IDs after confirming engine idle:
   ```bash
   docker compose exec -T postgres sh -c \
     'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' \
     < ../../maintenance/phase19c/hf2/reconcile_confirmed_orphans.sql
   ```
   Expect six updates if none were already reconciled. Completed runs, run 95,
   child records and logs are not touched. completed_at records reconciliation
   time for these rows, not the historical time of interruption.

## Cache lifecycle: inspect, optionally compact (manual, engine stopped)

Inspect from engine container when no run is active (read-only on SQLite; may
access WAL/SHM SQLite metadata):
```bash
docker compose exec -T backtest-engine python /app/app/feature_cache_maintenance.py --dataset-id 1
```
Shows actual current namespace contract, old namespace names, budget and filesystem.
No full-table namespace scan: ordered indexed seeks; no pickles read or modified.
If current namespace is absent, **do not delete old cache**; resolve source/lock mismatch
or decide explicitly to start cold.

Optional recovery of obsolete namespace space: stop the main engine and ensure no
other service/process accesses this cache. Do not use SQLite VACUUM or DELETE on
the 24 GiB file. Copy just CURRENT namespace into a new DB, leaving source intact:
```bash
docker compose stop backtest-engine
docker compose run --rm --no-deps --entrypoint python backtest-engine \
  /app/app/feature_cache_maintenance.py --dataset-id 1 \
  --copy-current-to /data/historical/binance/.backtest-feature-cache/dataset-1.current.sqlite3
```
The copy requires free space >= original main file size + minimum-free guard
(conservative upper bound), no nonempty source WAL, no already-existing output or
sidecars. It copies exact SQL rows without deserialization, checks row count and
quick_check. It cannot reclaim physical space until an operator replaces or removes
the old source. If it reports insufficient space or nonempty WAL, stop; never
delete WAL/SHM to unblock the copy. If copy not desired, skip this step and leave
the original intact.

After copy verified, while engine remains stopped, use a unique archive name for
original; only proceed if no WAL/SHM/journal files exist for either DB (if any
remain, investigate instead of force deleting). From infra/staging:
```bash
cd ~/apps/trading-platform/data/historical/binance/.backtest-feature-cache
OLD=dataset-1.sqlite3
NEW=dataset-1.current.sqlite3
ARCHIVE="dataset-1.sqlite3.pre-hf2-$(date +%Y%m%d-%H%M%S)"
if [ -f "$OLD" ] && [ -f "$NEW" ] && [ ! -e "$ARCHIVE" ] &&
   [ ! -e "$OLD-wal" ] && [ ! -e "$OLD-shm" ] && [ ! -e "$OLD-journal" ] &&
   [ ! -e "$NEW-wal" ] && [ ! -e "$NEW-shm" ] && [ ! -e "$NEW-journal" ]; then
    sudo mv -- "$OLD" "$ARCHIVE" &&
      { sudo mv -- "$NEW" "$OLD" || sudo mv -- "$ARCHIVE" "$OLD"; }
    echo "Inspect both file names before restarting: $OLD $ARCHIVE"
else
    echo "STOP: required offline swap conditions not met"
fi
ls -lh
```
Do not automatically delete the archive. Restart the engine, verify current
namespace and a smoke run (including cache hits), and then explicitly choose to
move the archive to separate storage or permanently delete that exact closed
archive. No original history/Parquet/Postgres data is part of this cache. Old
namespace caches are reproducible but expensive to warm. No pruning is triggered
by the patch itself. If original has to be restored, stop engine first, verify
no sidecars, preserve newly warmed DB if desired, restore archived main file.

## Verification / Phase 19C gate

Before C1/C2, use identical 300-cycle C1 smoke payloads sequentially:
```bash
cd ~/apps/trading-platform/infra/staging
python3 - ../../maintenance/phase19c/configs/C1_baseline.json <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
p["max_cycles"] = 300
with open("/tmp/hf2-smoke.json","w") as f:
    json.dump(p, f, indent=2)
PY
curl -fsS -H 'Content-Type: application/json' --data-binary @/tmp/hf2-smoke.json \
  http://localhost:8114/strategies/validate-run | python3 -m json.tool
# Only start if validation and storage preflight are good and no active job:
curl -fsS -H 'Content-Type: application/json' --data-binary @/tmp/hf2-smoke.json \
  http://localhost:8114/backtests/start | python3 -m json.tool
```
When complete inspect per-run diagnostics using the exact HF1 CYCLE_DECISIONS
queries already used for run 95, including cache namespace, hit/miss counts,
timings_seconds (key, lookup, decode, encode, flush), budget and write_stop_reason.
Repeat same 300-cycle payload once (warm repeat; same dates, symbols, config).
Check:
- engine no restart, worker exitcode 0 and job completed, no new orphans;
- storage admission clear, cached payloads reused (ideally 100% of eligible
  persistent lookups on repeat, unless storage policy stopped writes or symbol
  lacks valid warmup); old namespace remains untouched;
- both runs have identical completed metrics/trades/equity/decisions aside from IDs,
  wall-clock timestamps and diagnostics, same dataset and source/dependency versions;
- stable expected cache size growth, no errors or unexpected write suspensions.
- benchmark median batch/average cycle ms on same replay; distinguish cold vs warm
  cache and startup time. August 339 ms/cycle warm, ~399 ms partially warm; run
  95 828 ms cold. Those are real historical observations but not a controlled
  HF2 A/B. Aim to recover prior warm performance, do not assume cold matches warm.

If smoke passes, resume original C1 (90 days, baseline) then C2 (identical
range/control with only planned research switch), one at a time. Do not use
smoke runs as year validation samples. Do not launch full-year research from an
unverified cache/engine configuration.

Local verification (no staging DB or historical data mounted here):
- changed Python files compiled, shell capture script syntax checked;
- actual repository production feature factory exercised with synthetic closed
  LocalCandle windows, original HF1 and HF2 adapter. Exact same namespace/hash,
  including float edge cases; mutation isolation and bounded rolling memo.
- HF1 populated SQLite; HF2 recovered 360/360 existing entries across 90 cycles
  x four timeframe blocks, identical complete feature snapshots; HF2 cold
  recomputation matched HF1 for six cycles.
- synthetic warm single-symbol replay in local workspace: HF1 ~0.174s, HF2
  ~0.065s (2.67x faster component); deliberately not a prediction for 24 GiB
  staging disk, cold pandas computation or full strategy simulation.
- write-cap existing reads; no new cache file when capped; mid-batch storage
  suspension; injected SQLite insert failure, rollback and pending cleanup;
  concurrent 4-worker cache access; read-only source compaction and exact row counts;
  low-space admission and critical stop classification passed.
- No additional runtime/test package was added. Production feature factory,
  strategy/risk/execution policy, and DB schema are unchanged. Full runner
  PostgreSQL/Parquet integration, process stability and dependency lock capture
  remain staging acceptance gates.

## Roadmap
DP0–DP3 accepted; 19A and 19B implemented; Phase 19C diagnostics implemented, C1/C2
reruns pending. HF1 native-crash containment observed working on run 95 until
storage intervention; completion verification still pending. HF2A accepted from
user's 40 GiB expansion. HF2B (budget/maintenance), HF2C (runtime lock/provenance)
and HF2D (exact-key/cache-path optimization) delivered, staging benchmark pending.
Resume research only after verification, retaining thesis: distinguish clean trend,
range and chop, overhaul long behavior, develop validated strategy portfolio.
No BloFin account linkage, shadow/live execution or future phase work here.
