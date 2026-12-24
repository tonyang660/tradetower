# Phase 19E.2 HF1 — Native cross-clock quarantine
The staging trainer reported BTCUSDT 1h/4h close mismatch at native 4h open 2023-11-10 12:00 UTC (shared close 16:00 UTC). BTC row counts 35,064 and 8,766 are complete; the observed discrepancy is a price consistency problem, not a cache issue. Its magnitude and frequency remain unverified on staging.

This training-only hotfix preserves the original 1e-9 relative tolerance, full expected rows, clock alignment, valid OHLC and all native data. It records discrepant close values and excludes every observation whose 72 completed native 4h context contains any discrepant bar (up to 288 decision hours per isolated mismatch). BTC context invalidity therefore excludes all training symbols over the same affected window. Overlapping exclusions are counted once; temporal transitions are not learned across excluded observations and the validation allocator resets across gaps. The first excluded decision uses the affected completed block; future discrepancies cannot exclude prior observations. Both native series remain read-only. The runtime strategy and model feature/execution rules stay unchanged, so the historical training policy is deliberately more conservative than runtime's readily available overlapping 1h checks.

New quality gate: at least 90% usable eligible observations in each symbol and in each chronological split (fit 2021–2023, validation 2024). This replaces the fixed original row floors, which would reject almost any 2024 quarantine. This is a predeclared data-coverage guard, not a profitability criterion, not proof the market-state sample is unbiased; 100 samples/state minimum and model constraints remain unchanged. If coverage is inadequate, stdout receives a complete JSON report with ok=false; training exits nonzero without writing a model. Review the excluded times and do not relax the guard blindly. Missing rows, duplicate/misaligned timestamps or malformed OHLC remain fatal. Successful reports and immutable artifacts include the exact close discrepancies, per-split coverage, data hashes, trainer hash and quality policy.

## Install
From repo root, with backtest engine idle (assuming the original Phase 19E.2 patch was installed):
    python3 ~/phase19e2_hf1_bundle/maintenance/phase19e2_hf1/apply.py
    cd infra/staging
    docker compose up -d --build --no-deps backtest-engine

The installer only replaces train.py and requires known original hashes for trainer/model/core. No changes to raw Parquet, feature cache, database, dashboard, V2.0 or V2.1 simulated execution rules.

## Retry training
    docker compose exec -T -e PYTHONPATH=/app/app \
      -e PGOPTIONS='-c default_transaction_read_only=on' \
      backtest-engine python -m strategies.tradetower_portfolio_v21.train \
      > phase19e2_training_report.json
    python3 -m json.tool phase19e2_training_report.json

The trainer logs counts and the first ten exact discrepancies per symbol to stderr, including shared-close timestamps and values. The JSON inventory contains the complete list and per-split counts. If the report indicates ok=false or trainer exits nonzero, send diagnostics and do not start the comparison. If ok=true, use the new model_sha256 and original Phase 19E.2 start_comparison.sh (same exact run 105 configuration). Send training report and, after run, compact result archive, as planned.

Local validation: syntax compile; synthetic native series with exact 1h/4h clock, clean data, one mismatch in local/BTC/both, causal 288-hour exclusion, identical unaffected feature vectors, overlap accounting, gate at 90%, failed clock check. Staging native discrepancy count and actual training not verified.
