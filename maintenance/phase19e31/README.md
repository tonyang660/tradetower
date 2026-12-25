# Phase 19E.3.1 — Multi-timeframe entry timing
December 25, 2026. Research only; no live signal or execution changes.

## Control and hypothesis
Run 107 (E3.0-C1, Q1 2025): $1,704.20 final equity, -$295.80 net, 24.37% max drawdown, 136 closed positions, position PF 0.784, expectancy -0.107R. Compression ablation verified with all 234 formerly eligible compression proposals blocked and identical 38,628 valid hourly regime observations. Sideways contributed -$249.76; range shorts had 16/27 positions without TP1, median MFE 0.462R. Trending was nearly flat (+$2.22), reversal sample too small. These observations motivate a timing experiment, not a claim of market edge.

Run 107 is the paired control. The only new persisted setting is `v21_entry_timeframe: "5m"`; compression stays disabled. Default is "1h" (legacy decisions preserved). V2.0, V1, registry identities and trained classifier artifact unchanged.

## Exactly what the experiment does
- On the same exact hourly boundaries as run 107, run the unmodified market-only Gaussian Markov filter and allocator, with the same feature cutoff, structural checks, 4h BTC/asset context, probabilities and hysteresis. The core.py and model.py files are unchanged; existing SHA artifact remains valid.
- At a valid routed hourly observation, freeze its existing hourly prior bars, 24h range, 12h breakout channel, 1h ATR, macro direction and selected state until the next hour. If warmup, clock, data, uncertain, chop, or structural checks fail, no setup is available. No reclassification intra-hour.
- At EVERY exact five-minute cycle close including the hour boundary, validate the latest and immediately preceding adjacent completed 5m OHLC candles. The current trigger candle must match the snapshot close and be exactly the bar ending at that cycle. Missing, stale, future or invalid data cannot produce entries; an invalid trigger pair discards that hour's setup.
- Apply the original pure router against frozen hourly structure, substituting the completed **5m** trigger OHLC for the old hourly trigger. Trend retains the original prior-hour EMA reclaim qualification and also requires a fresh immediate 5m close crossing the prior EMA. Range retains the original wick/return direction and range zones, now evaluated on 5m. Breakout retains the original 12h channel/ATR buffer and requires a fresh cross from preceding 5m close. Structural stop/TP formulas, 1h ATR floor/ceiling and 1R minimum room remain the same; actual levels may differ because the trigger price/wick differs. No tighter arbitrary 5m stops or new 15m gate.
- Example: at 12:00 UTC, the original hourly classifier's feature cutoff is 11:00. Its state/setup is available from 12:00, not before. The 12:00 trigger uses the completed 11:55 candle, the 12:05 trigger uses the completed 12:00 candle, and so on through 12:55. The 13:00 classification refreshes the setup. This intentionally preserves the established one-hour feature lag and does not retroactively apply a later state to previous 5m bars. Frozen context can therefore be older towards the end of the hour; this is a known limitation of the controlled experiment.
- A setup can emit at most ONE otherwise eligible proposal per symbol/hour, including when the proposal is later rejected by risk or exposure gates. Repeated reads of the same cycle return the same decision without consuming twice. No fallback family, no forced exits, no cancellation of previously accepted orders. Existing runner blocks another position or pending order on that symbol. Sleeve and BTC alignment gates and compression ablation retained.
- 15m strategy setup refinement is deferred to later sleeve work to avoid mixing another new filter into this paired test. The five-minute decision cycle, existing limit-entry lifecycle, logical 1m execution on 5m data, risk, guardian, costs, partial TP and exit policies remain unchanged.

## Telemetry
All hourly classifier observations and every eligible 5m proposal cycle are persisted; usual off-hour sampling remains. A bounded aggregate of all timing decisions (hour boundary/off-hour, state, sleeve, reason, action) is included in BACKTEST_COMPLETED. Do not count off-hour model reuse as new classifier observations. New compact extractor retains hourly diagnostics, all off-hour proposals, original position/exit ledger and timing audit. The audit compares proposals logged with aggregate counters, enforces unique symbol-hour setups, exact trigger/anchor timestamps and the anchor model fingerprint, and matches executed positions to logged proposals. An audit cannot prove price-data quality beyond these recorded checks. No large new every-cycle detailed logs.

## Install while engine idle
Extract bundle to ~/phase19e31_bundle, then from repository root:
```bash
python3 ~/phase19e31_bundle/maintenance/phase19e31/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e31_bundle/maintenance/phase19e31/verify.sh
```
Exact source hashes checked before any write; no database migration or feature cache changes. On STOP, send full output before further edits. Refresh dashboard; V2.1 shows Entry trigger timeframe 1h/5m. Existing default 1h is intentionally preserved.

## Run E3.1-C1 (one run)
From infra/staging:
```bash
bash ~/phase19e31_bundle/maintenance/phase19e31/start_comparison.sh
```
Exact config extracted from run 107; dataset 1, same 18 symbols, Jan 1–Apr 1 2025, same immutable SHA, same starting capital/risk/costs, compression disabled, BTC alignment enabled, all sleeves. Only entry timing changes. Script validates and submits one async job without retrying. No retraining, cache warm or control rerun. Alternatively set 5m and otherwise replicate run 107 in UI; do not use both methods. If submission response interrupted, check active job first.

## Send results
Export full result as E3.1-C1.zip. Copy **new** maintenance/phase19e31/tradetower_compact_phase19e31.py to local Mac and run:
```bash
python3 tradetower_compact_phase19e31.py E3.1-C1.zip --out phase19e31_C1_research.zip
```
Use this new helper (old one discards off-hour entries). Send compact archive only. Check model SHA, hourly state counts/occupancy and 38,628 valid observations vs run 107, no compressed entries, entry_timing_audit passed, position and decision accounting intact. Count of blocked compression proposals need not equal 234: trigger clock differs. Inspect proposal count and conversion to fills, same-position PF, expectancy in R, MFE/MAE, TP1 before stop, holding time, turnover, fees, drawdown and sleeve outcomes. New 5m mode may increase or decrease turnover and may worsen returns. No claimed profitability; Q1 2025 remains explored development data.

## Roadmap
- 19E.3.0: compression ablation verified, run 107 control.
- 19E.3.1: 5m timing integration and paired run; determine whether this helps before choosing next test.
- 19E.3.2: range strategy reconstruction; 19E.3.3: trend refinement; 19E.3.4: reversal/breakout reconstruction (compression reserved for a separately tested design).
- 19E.4 portfolio allocation and risk normalization after sleeve evidence.
- 19E.5 freeze configurations; walk-forward, stress, and untouched pass-forward data. Keep shadow/live/Blofin deferred pending proven net edge.

## Local verification
Inspected current repository sources, verified installed Phase 19E.3.0 hashes. Python compilation, exact run-107 config, strict option handling, guarded install (including mismatch refusal and reapply), 56 synthetic control decision parity cases, real pure-router range/EMA geometry, fresh crossing, data gap/future candle validation, duplicate suppression, hourly-only allocator calls, reset at new hour and compact audit valid/failing synthetic fixtures passed. No real staging run or full frontend build performed in this workspace; user verifies staging build and dashboard. The tests validate mechanics, not returns.
