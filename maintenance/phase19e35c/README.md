# TradeTower Phase 19E.3.5C — local volatility expansion gate (2026-12-25)

## Research status

DP1–DP3 scalability intervention passed staging verification. Phase 19 continues on the backtest/research track. The four-layer V2.1 architecture remains the intended research architecture (market context, regime classifier, allocation/transition, sleeve execution/risk); no paper/live deployment or shadow/Blofin/account-linking changes.

Focus is now isolated Trend Long, with the other sleeves parked. Run 117 (EMA reclaim) is the retired entry reference: -$599.24 net, 164 closed positions, PF 0.653, 33.39% max drawdown. Run 118 (24h channel continuation) is the new annual development reference: +$15.24 net (+0.76%), 299 positions, 924 proposals, PF 1.0045, 17.24% max drawdown, mean net R 0.0122, fees $270.52 out of $285.76 gross. The default independent-position bootstrap reproduced P5 -28.43%, P50 +2.59%, P95 +45.06%, P95 maximum drawdown 35.81%; approximately 45.1% paths ended at a loss. This is a model of resampled historical positions, not a calibrated forecast or proof of safety (it ignores dependence/clustering). Small positive historical P&L is not sufficient evidence of profitable deployment.

From the actual archived Run 118, using only a recorded pre-entry local volatility measurement:

| Local volatility | Proposals | Closed positions | Net P&L |
|---|---:|---:|---:|
| Recent RMS < prior RMS | 230 | 91 | -$514.31 |
| Recent RMS >= prior RMS | 661 | 190 | +$383.58 |
| Unavailable | 33 | 18 | +$145.97 |

The contracting subgroup lost in each calendar quarter; the expansion subgroup still lost Q1 and Q4. This is one data-derived hypothesis on 2025 development data, not a causal replay or holdout result. Risk budgets, guardian state, overlapping orders and equity change the actual positions if signals are removed. The +$383.58 subgroup is NOT a forecast of this backtest. Wider stops in expansion observations may confound the association. No broad BTC shock veto, April blackout, news calendar, combination with other sleeves, threshold sweep, risk sizing change or exit work in this phase.

## Sole change

Retain both existing modes, including default `ema_reclaim`. Add opt-in `channel_break_24h_expansion` (UI "24h channel + local volatility expansion — isolated research").

After the existing channel geometry, exclusive Trend Long sleeve and BTC alignment pass, require:

- Exactly the existing completed 169 contiguous 1h closes (168 hourly log returns). Core computes RMS of latest 24 hourly log returns (including just-completed trigger hour) and RMS of the preceding disjoint 144 returns (6 days); the existing core uses a positive numerical floor of 1e-8.
- Ratio = recent RMS / prior RMS. Accept >= 1.0; reject < 1.0. Nonfinite, missing or nonpositive inputs/ratio fail closed. No future bars or model fitting.
- Gate evaluated only for otherwise eligible channel proposals; log outcome, source RMS values, ratio, threshold, and decision cutoff. Rejection reasons `V21_TREND_LONG_VOLATILITY_CONTRACTING` or `V21_TREND_LONG_VOLATILITY_UNAVAILABLE`, no emitted plan. Valid proposals use exactly Run 118's channel geometry.
- Isolated sleeve, hourly trigger, fixed exit management and BTC alignment enforced UI/server/strategy. 5-minute decision loop unchanged (hourly entry triggers; 5m historical execution with existing virtual 1m model). Preserve all execution, leverage, fees, risk, guardian, TP fractions and immutable market-only classifier settings. No retraining or cold cache rebuild needed due to this change. No DB migration.

Expected raw eligible channel proposals = 924; expected gate outcomes = 661 passed / 230 contracting / 33 unavailable. This is an engineering parity check, not expected fills. Exact qualifying timestamp/symbol/plan list and observed model/price digests are in `reference_118.json`. Expected 105,121 5m cycles due to reference's inclusive Jan 1 2026 00:00 UTC candle-open; do not "correct" it or change end time for this comparison.

## Install (staging1)

Unzip outside repo, e.g. ~/phase19e35c_bundle. Check no active backtest before rebuilding:

```bash
cd ~/apps/trading-platform/infra/staging
curl -fsS http://localhost:8114/backtests/runtime | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p.get("ok") and not p.get("db_error") and not p.get("active_job"),p;print("Engine idle")'
```

If the above fails, stop and wait or inspect. Then:

```bash
cd ~/apps/trading-platform
python3 ~/phase19e35c_bundle/maintenance/phase19e35c/apply.py
git diff --stat
git status --short
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e35c_bundle/maintenance/phase19e35c/verify.sh
```

Installer guards six replaced source files and dependent code including the frozen model.py and core.py. GitHub current default branch exactly matched the previous delivered source hashes. No commit/push. If STOP, send error; do not bypass. No backup/test package. Original modes/defaults stay available.

## Run one new annual test only

Clone exact persisted Run 118 (same model SHA, dataset 1, 18 symbols, $2,000 simulated starting capital, 1% risk, 2/6 bps fees, 3 bps slippage, 5m cycle and 1h entry). No need to rerun 117 or 118. Helper refuses any reference config difference from the archived Run 118 (UTC-equivalent date strings are accepted). First command validates/prints only; second submits once if engine idle.

```bash
cd ~/apps/trading-platform/infra/staging
python3 ~/phase19e35c_bundle/maintenance/phase19e35c/start_comparison.py --reference-run 118
python3 ~/phase19e35c_bundle/maintenance/phase19e35c/start_comparison.py --reference-run 118 --start
```

If Run 118 is unavailable, stop and report; do not change risk or date bounds. There is no auto-retry after uncertain submit; inspect /backtests/runtime. UI can also select the new mode, but cloning is preferred to ensure parity.

## Compact export (Mac or staging, offline)

Export only the new completed run's original ZIP from the Backtest dashboard. Place these three included files together: `tradetower_trend_long_research.py`, `compact_base.py`, `reference_118.json` (already together in unpacked bundle). Replace the example filename with your actual export filename.

```bash
cd ~/Downloads
python3 ~/Downloads/phase19e35c_bundle/maintenance/phase19e35c/tradetower_trend_long_research.py NEW_RUN_COMPLETE.zip --out phase19e35c_TL_research.zip
```

Send the one resulting ZIP, compressed. Keep original exports. Compactor can also accept previous FULL compact exports retaining hourly logs; older slim archives cannot be reprocessed, but the original Run 118 already supplied is represented by its verified frozen comparator. Original export member checks and ledger checks carried forward. Independently checks the channel geometry, local volatility gate telemetry and clock, position-to-proposal linkage, candidate funnel, exact expected qualifying timestamp/symbol/plans, both digests and configuration parity. Includes all channel candidate gate outcomes, whole-position trade facts, daily equity if retained, original default robustness JSON if present, BTC context, April/month/symbol attribution. The daily marks include the reference's boundary date; use consistent UTC treatment for comparison. Send even if REVIEW; missing robustness files explicitly noted. Temporary disk space needed for full input compaction. No need to send the original large ZIP or the older Run 118 again.

## Acceptance / next step

1. Engineering parity: all audit checks pass, 924 raw candidates, 661 proposals, 230 contracting, 33 unavailable. Same date window, model/price digests, settings except mode, identical plan on every surviving candidate.
2. Research: compare new actual yearly gross/net P&L, position PF, net R, max drawdown, quarterly/monthly persistence, activity, clustered losses and fees against Run 118. Compare default-bootstrap tails, then evaluate clustered/day-based risk with the daily equity information. Do not infer future returns from development sample.
3. If entry improves, retain new reference and separately diagnose tail-loss execution (>1.25R), cost sensitivity and risk concentration, without mixing changes. If it fails, inspect lost winners, accepted losses and changed fill/guardian behavior before making one more reasoned entry experiment. No threshold grid or capital adjustment just to manufacture positive P&L.
4. Once a plausible development edge is demonstrated, test independent unexamined time windows / forward data (some 2026 already examined; not pristine holdout). Then research the remaining sleeves individually, validate portfolio interactions, robustness and execution parity; shadow, exchange API, account linkage and live remain deferred.

## Local verification

Fresh GitHub source and dependencies matched prior hashes. Installer verified install, idempotency and refusal on changed frozen-model source. All changed Python compiled, shell syntax checked. Tested synthetic completed contiguous OHLC histories with actual core and adapter (allocator state stubbed): original channel still enters, expanding mode same geometry/model telemetry, contracting and missing skip, BTC rejection retains prior precedence and off-hour wait unchanged. Tested exact threshold, missing/invalid numeric values, UI changes inspected, validation/persistence/constructor restrictions, cloned archived Run 118 config and refusal on changed risk. Replayed 924 archived stored ratios to verify counts and qualifying IDs/plans (not a raw candle replay); original complete-export fixture with all three outcomes, corrupt telemetry and optional robustness/daily equity retention passed expected checks. No actual staging annual run, no full dashboard TypeScript build, no model retraining, no production changes. New mode is not yet validated for profitability. Synthetic tests not included.
