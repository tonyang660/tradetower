# Phase 19E.3.5E — Trend Long exit/risk research and independent sleeve management

## Status and rationale

DP1–DP3 accepted; Phase 19E research only. Phase 19E.3.5D historical entry comparison completed. Run 119 (2025) and Run 122 (2024) are the provisional Trend Long entry references, NOT production-approved. Freeze entry logic, probabilistic classifier, allocator, dataset universe, BTC alignment for channel Long, risk per trade, and 5m management / 1h trigger. No new 2026 sleeve runs, no API/live/shadow changes.

| Reference | Positions | Net PnL | Whole-position net PF | DD |
| --- | ---: | ---: | ---: | ---: |
| 2024 / Run 122 | 284 | -220.11 | 0.9196 | 31.77% |
| 2025 / Run 119 | 201 | +174.31 | 1.0783 | 18.16% |

The expansion gate consistently outperformed earlier entry variants, but its pooled 2024/2025 net PF was about 0.991; no proven standalone edge. Do not conclude that a higher regime-state probability predicts profitable trades.

2024: 138 direct-stop positions lost $2,695.14 total, median favorable excursion about 0.28R, median 1.5h duration. 42 TP1-then-stop positions lost $43.14 total. 79 full TP3 positions earned $2,174.00; 25 TP1/TP2 then stop positions earned $344.17. Of 104 winners, 63 experienced price-extrema MAE at or below -0.5R. There were 22 realized outcomes below -1.25R (15 below -1.5R, worst -4.18R); all 22 exited via market stop fallback, not maker stop fills. XRP and LTC had simultaneous February 28 losses. This motivates examining execution leakage, not retrospectively capping losses. The path telemetry includes closing bar extrema, excludes entry bar, uses original quantity, and lacks intrabar ordering; two positions had zero observations. 2025: 92 direct stops -$2,198.21, 29 TP1-then-stop -$27.78, 21 realized outcomes below -1.25R. These are historical associations, not counterfactual PnL or an assertion that stops are incorrectly simulated.

## Reference and management architecture

* New default V2.1 Trend Long is channel_break_24h_expansion. EMA reclaim and plain channel remain explicit experimental controls to reproduce historical runs. Channel applies in isolated Trend Long and all-sleeve runs; aligned BTC is mandatory for non-BTC channel longs regardless of global BTC toggle (other strategies retain previous toggle behavior). Channel still requires hourly entry when Trend Long is active. Other isolated sleeves can use historical 5m modes without being blocked by inactive Trend Long. No classifier, core, model artifact or market data/cache changes.
* v21_sleeve_management is a map of all six entry sleeves. Missing keys default to fixed (legacy v21_trend_management applies only to trend keys not explicitly set). Full resolved map persists in run configuration; entry debug saves the selected profile and version. No management selection based on later regime. Experiment profiles are mutually exclusive per sleeve deliberately, preventing confounded tests. Range and breakout default to fixed; they may elect fast fallback independently; additional sleeve-specific rules can be added later.
* Fixed keeps existing protective level geometry, 50/30/20 TP allocations and execution behavior. Other profiles:
  * fast_stop_fallback: on a stop touch with breached observed close, existing fallback market path immediately, zero reprice attempts. Retains normal maker stop path if close has recovered. Same fees + slippage. No guaranteed 1R cap or claim of real intrabar stop-market fill; a large move can still exceed 1R.
  * atr_floor_1_5: only channel Trend Long; initial stop risk = max(entry - (prior 24h high - 0.5 ATR), 1.5 ATR), replacing existing 0.75 ATR floor. Existing 3 ATR ceiling, 1/2/3R targets, actual fill repricing and risk sizing preserved. More distance means fewer units at an unchanged intended dollar risk; targets intentionally move with R. Does not change trigger/volatility gate. 1.5 is one predeclared hypothesis, not a fitted optimum.
  * tp1_half_risk: only trend; after actual TP1 fill tighten remaining existing primary stop to -0.5R, no TP2 change; earlier management can cost later TP2/TP3 wins. Uses the established lifecycle and stop handling. Hourly entries required.
  * tp_runner_30_30_40: trend only; same stop and targets, 30/30/40 tranche quantities instead of 50/30/20. Order creation and simulated partial fills use the same resolved allocation, with TP3 closing remaining quantity. Optional later experiment; retains more size for extended winners but can worsen reversals.
* No time-stop (previously removed Phase18L stale/timeout policy remains disabled), no ex-post MAE cap, no news-calendar exclusions. A causal stall rule should first examine elapsed-time paths at fixed horizons, account for already-closed trades/censoring, and be evaluated separately using completed-bar signals. MFE after actual exit is unavailable in the old exports. Do not choose time or excursion thresholds by retrospectively discarding losing positions.
* No real-market fill or funding claim. No database migration. Strategy version remains 0.2.0 to preserve frozen artifact compatibility; new management contract is phase19e35e_sleeve_management_v1.

## Installation

Extract ZIP into a fresh directory OUTSIDE repo (example ~/phase19e35e_bundle).
Before install/rebuild, drain active and queued jobs. Queue state is volatile across engine restarts. Never rebuild while jobs are active or pending.

```sh
cd ~/apps/trading-platform/infra/staging
curl -fsS http://localhost:8114/backtests/runtime | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p.get("ok") and not p.get("db_error") and not p.get("active_job"),p;print("No active job")'
curl -fsS http://localhost:8114/backtests/jobs | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p.get("ok") and not p.get("active_job_id") and p.get("queued_count")==0,p;print("Queue empty")'
cd ~/apps/trading-platform
python3 ~/phase19e35e_bundle/maintenance/phase19e35e/apply.py
git diff --stat
git status --short
cd infra/staging
docker compose build backtest-engine dashboard-web
docker compose up -d --no-deps backtest-engine dashboard-web
curl -fsS http://localhost:8114/health
curl -fsS http://localhost:8114/backtests/jobs | python3 -m json.tool
```

Installer checks all affected paths and required frozen dependencies before writing. If unfamiliar content is reported, stop and provide the reported path/hash; do not force replacement. The source is based on current GitHub, not an assumption about staging.

## Comparison protocol

Use the exact saved Run 122 2024 window/config (inclusive Jan 1 2025 00:00 candle open, matches historical run). Do not need to rerun that fixed control initially. 2025 comparison cases end Dec 31 23:55 UTC; Run 119 had 33 unavailable volatility ratios before corrected warmup and had one extra boundary candle. If later testing 2025, queue fresh 2025-fixed plus only the viable 2024 candidates for matched current-engine comparisons. This is not independent OOS; 2024/25 have already been examined. Reserve 2026 for final portfolio, not sleeve experiments.

First two 2024 runs: compare fast-stop vs fixed to isolate execution losses; compare ATR floor vs fixed to test wider noise allowance. TP1/TP runner can be considered afterward, independently. Do not fit a grid of thresholds or combine experiments until their individual effect is understood. First run validation without --start, then submit once using --start. Script submits to the same FIFO as dashboard (no extra workers).

```sh
cd ~/apps/trading-platform/infra/staging
P=~/phase19e35e_bundle/maintenance/phase19e35e
python3 "$P/start_run.py" 2024-fast-stop 2024-atr-floor
python3 "$P/start_run.py" 2024-fast-stop 2024-atr-floor --start
curl -fsS http://localhost:8114/backtests/jobs | python3 -m json.tool
```

Optional additional independent cases: 2024-tp1-half-risk, 2024-tp-runner. For 2025, 2025-fixed, 2025-fast-stop, 2025-atr-floor, 2025-tp1-half-risk, 2025-tp-runner. Submit only desired cases. Do not resubmit if response uncertain; inspect queues. Reference control 2024-fixed also available for a direct parity check.

UI: choose V2.1, Trend Long; default entry "24h channel + volatility expansion — reference"; 1h entry. Select a management profile under Trend Long. All-sleeve selection shows independent profiles. Queue History shows active/queued profile, and selected live run shows progress after reloading. The experiment configs use all 18 historical symbols, frozen digest of trained model, $2,000 start, 1% intended risk, 2/6 bps maker/taker, 3 bps slippage. Retain these settings for fair comparisons.

Export each completed run ZIP using dashboard. No need to transmit huge logs; copy collect_metrics.py from bundle to your Downloads and run:
```sh
python3 collect_metrics.py runA.zip runB.zip --out trend_long_exits_2024.json
```
Send only the JSON. Reader validates member hashes, per-position legs, run accounting and drawdown; reads only run, positions, exit legs, lifecycle close events and equity, not logs. Includes outcome groups, net PF, R, monthly realized PnL, MFE/MAE, stop/ATR distribution median, stop execution type, tail counts and worst positions. No replay, no post-exit excursion data.

Evaluate: position-level after-cost PF, average win/loss, expectancy R, trade count, tail frequency/size, drawdown, fee burden, monthly stability and TP3 retention. Improvement is meaningful only if not obtained by simply deleting the opportunity set or shifting losses elsewhere. Do not promote based on one year or a small number of trades. Portfolio PF target 1.5+ remains a goal, not an assumed result; aggregate PF is sum of winning net PnL divided by absolute sum of losing net PnL, not an average of sleeve PF. Correlation and simultaneous exposure matter. The provisional near-breakeven Trend Long can contribute diversification, but should not receive automatic capital allocation without portfolio evaluation.

## Verification performed / remaining

Local Python compile and synthetic validation/routing tests; all 284 archived 2024 entry plans exactly reproduced under the reference, 206 changed levels under the new ATR floor; verify management isolated by entry sleeve; legacy config override behavior, TP1 update and no TP2 update, breached-stop maker/fallback routing, TP quantities match protective order and actual fill calculation; TypeScript check passed. Install preflight/idempotence with fetched source. Collector tested against Run 122 with fully reconciled ledger. Full candle replay and staging deployment not performed here. Inspect actual backtests and ledger outcomes before promoting a profile.

Roadmap: 19E.3.5E management ablation -> 19E.3.6 Trend Short reconstruction -> other individual sleeves and exits -> combine only viable candidates under exclusive allocator -> annual portfolio backtests plus robustness/execution drag -> reserved 2026 portfolio evaluation -> later shadow and live readiness gates, not before satisfactory backtest evidence.
