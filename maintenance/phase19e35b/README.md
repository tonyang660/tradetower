# TradeTower Phase 19E.3.5B — isolated Trend Long (25 December 2026)

Research-only implementation. The user reports a new 2025 isolated EMA Trend Long run with net -$599.24 (run ID/config/trade data not supplied yet). Preserve it as development reference A if its configuration matches the experiment. No need to rerun A just to add telemetry.

## What existing evidence says about April and volatility

Previous *mixed portfolio* Run 111 (not the user's new isolated run): 141 Trend Long fills, -$494.06 net, -$396.76 gross, -0.201R expectancy. April 16 fills, -$257.49, only one net winner, 14 stopped before TP1; all occurred Apr 13 or later, not necessarily at the initial tariff news shock. The recorded 4h uptrend probability is not a calibrated probability of trade success; 79 positions with >=0.90 probability lost -$305.91. On Apr 23, four positions initiated across two decision hours lost $65.93 in total. This suggests failed continuation and correlated exposure, not a proof of news causation.

One prospective-at-entry diagnostic: BTC's completed previous 24 hourly log-return RMS >= twice the disjoint preceding six-day RMS, OR latest completed hourly log-return <= -3 times that earlier RMS. No calendar or future data. Descriptive results: 7 flagged fills +$81.03; 124 normal -$628.86; 10 unavailable +$53.77. None of the 16 April fills flagged. For the previously specified 24h continuation opportunity set, 120 flagged proposals had +4.528% average 24h close marks; 771 normal -0.033%; 33 unavailable +1.688% (forward mark counts may exclude end-of-window censoring). These are overlapping price marks before costs, not actual fills or causal evidence; one small subgroup does not prove shock entries are good. In particular a blanket veto would discard some of the strongest directional opportunity in this development sample.

Decision: implement no volatility veto, no event-date blacklist, no external calendar integration in this step. Log/derive shocks, broader BTC context and failure clusters. Only after examining the user's actual isolated A and B review whether a single causal market-risk filter merits a separate A/B ablation (not a combined hidden change). Scheduled event windows need an as-published UTC timestamped calendar and independent testing. Unscheduled headlines cannot be known in advance from OHLCV; price reaction is observable only after it happens. Avoid retrospective April exclusions.

## Implementation

- V2.1 parameter `v21_trend_long_mode` = `ema_reclaim` (unchanged default) or `channel_break_24h` (new replace-entry branch, never OR-combined with EMA).
- New mode requires `v2_sleeve=trend_long`, `v2_btc_alignment=true`, `v21_entry_timeframe=1h`, `v21_trend_management=fixed`; enforced UI, server payload, runtime constructor. Original six-sleeve router remains unchanged, including existing Range Short modes.
- Confirmed active probabilistic trend_up state and local qualified 4h uptrend, same existing BTC directional macro alignment (BTC itself uses its own qualified state). Trigger current completed hourly close strictly above the highest high of previous 24 completed hourly bars. No candle-body or extra 5m confirmation. Entry = close. Stop anchored at prior high - 0.5 prior ATR1h, risk floor 0.75 ATR1h, reject risk >3 ATR1h or invalid level. Existing 1/2/3R targets and fixed 50/30/20 exit fractions, all other execution unchanged.
- Same 5m simulation cycle and logical 1m execution on 5m data, same frozen classifier/hysteresis/feature contract, risk, fee/slippage, guardian, limit order management. No production service changes, schema migration, cache warmup, retraining, or artifact rewrite. Runtime and strategy names retained. Baseline telemetry only for isolated hourly Trend Long; does not change reference routing.
- Source guard checked GitHub default branch: exact match with Phase 19E.3.5 files/dependencies. Installer refuses unfamiliar local content, does not commit/push. No backup/test packages.

Preflight using Run 114's archived hourly data: 10,924 BTC-aligned and structurally qualified uptrend symbol-hours, 950 channel closes, 26 risk width rejects, 924 valid candidate proposals vs 371 old reference, only 2 shared. Quarters 140/234/417/133. Mean close marks at 6/24/72h +0.441/+0.621/+1.309%, 24h median -0.351%; positive 24h average across quarters but sensitive to the tails. No trade performance claim. Expected count conditional on exact 2025 observation/model parity.

## Install

Unzip outside the repo, e.g. ~/phase19e35b_bundle on staging1. No active backtest before rebuild.

```bash
cd ~/apps/trading-platform
python3 ~/phase19e35b_bundle/maintenance/phase19e35b/apply.py
git diff --stat
git status --short
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e35b_bundle/maintenance/phase19e35b/verify.sh
```

If STOP, send error and do not bypass. UI selector: Trend Long entry → EMA reclaim (reference) or 24h channel continuation (isolated research). All other sleeves unaffected.

## Run only B if A is comparable

In staging, identify your existing completed isolated EMA reference run ID in dashboard history. Use it in the following command (example placeholder REPLACE_WITH_RUN_ID; replace with integer). First command only validates and prints the normalized source settings; second submits exactly once. The helper checks strategy, sleeve, BTC alignment, hourly entry, fixed exits, dataset mode, full 2025 window, completed status, and preserves the actual persisted configuration including the exact end timestamp. If an explicit fee override exists, map it back to the runner input key. It checks engine idle before submitting. Compare recorded configurations after run; this is not a guarantee against any unexpected normalization change.

```bash
cd ~/apps/trading-platform/infra/staging
RUN_ID=REPLACE_WITH_RUN_ID
python3 ~/phase19e35b_bundle/maintenance/phase19e35b/start_comparison.py --reference-run "$RUN_ID"
python3 ~/phase19e35b_bundle/maintenance/phase19e35b/start_comparison.py --reference-run "$RUN_ID" --start
```

If the reference does not have the requested settings, STOP and compare configs before spending time on a rerun. Fixed A/B payloads based on the prior annual run configuration are included; use only if no comparable reference exists. They contain the model SHA 4acc23d07dcba09072840defdbacf7bf3d8a915e0424482c6778cc43c5d9447d, 18-symbol universe, dataset 1, $2,000 starting simulation equity, 1% risk, 2/6 bps fees and 3 bps slippage. Intended exact year 2025-01-01 00:00 through 2025-12-31 23:55 UTC candle-open inclusive, 105,120 cycles. The clone explicitly retains a previous 2026-01-01 00:00 end if that was stored, so both runs have same coverage; check any boundary trades rather than silently deleting them.

```bash
# Only if needed, wait for A to complete before starting B.
python3 ~/phase19e35b_bundle/maintenance/phase19e35b/start_comparison.py --variant A --start
python3 ~/phase19e35b_bundle/maintenance/phase19e35b/start_comparison.py --variant B --start
```

No retry on uncertain submission; inspect /backtests/runtime and job progress. Do not run other sleeves or combine variants yet.

## Small research export (Mac or staging, offline)

Export the completed A and B result ZIPs on the Backtest page. Keep them compressed and intact. The new standard-library script accepts either original complete exports or earlier full compact exports (not slim diagnostic archives). Keep both `tradetower_trend_long_research.py` and `compact_base.py` together. Run with their actual paths, A and B original filenames here are examples.

```bash
python3 ~/Downloads/phase19e35b_bundle/maintenance/phase19e35b/tradetower_trend_long_research.py TL-A.zip TL-B.zip --out phase19e35b_TL_research.zip
```

Or transmit A first if already exported, then B individually. The compactor verifies original member hashes/row counts via the existing compactor (may need temporary disk for its internally generated compact archive); verifies compact member hashes; retains whole-position/trade-accounting checks, exact config and model/price/window parity; independently audits each channel candidate from recorded prior high, ATR, close, clock, alignment and matched actual position plans. Old compact versions without digests or window checks are recomputed from the retained clocks, model data, and equity evidence. The small result (~1.2 MiB for prior Run 111) contains all Trend Long fills, proposals including unfilled, entry/exit/MAE/MFE/initial R/fees, breakdowns by month, day, symbol, probability, BTC 4h state, local and BTC volatility, market breadth, BTC 7/30-day context, worst 20 trades, all April positions, hourly BTC diagnostics, and base audit results. No need to send huge full compact logs. Send result even if audit says REVIEW; retain originals. No news labels inferred. Missing long lookback at start of exported year marked unavailable rather than normal. BTC RMS available only when BTC logged its context; all diagnostics use completed bars at decision time. Forward marks strictly retrospective and not used by engine.

## Next decision

First target: an isolated strategy with nontrivial activity, net positive or near break-even and improving gross expectancy, PF, drawdown against A. Focus on understanding losers and why they entered; compare shock/normal, April vs other months, maximum adverse/favorable excursion, and clusters. If profitable before costs but not after, separate entry quality vs transaction friction. If both gross and net materially negative, revisit the hypothesis. If B improves, freeze B and use just one evidence-led follow-up (e.g., market-risk or structure/exhaustion filter, exit management independently); do not optimize ten gates simultaneously. 2025 is development only; later validation will be on genuinely unseen windows/prospective data (some of 2026 previously examined). Trend Long focus until it has a plausible edge; then other sleeves individually, portfolio allocator compatibility, cost/robustness and validation. No shadow/live/Blofin work.

## Verification scope

Locally compiled all changed Python, verified hash-guard install/idempotency/refusal, synthetic strategy-adapter routing and geometry, bad configuration refusal, hourly wait on 5m cycle, tested reference cloning against a mocked API, replayed actual archived 10,924 context observations (924 expected proposals, 26 wide stops), verified prior compact source hashes and recovered old clock/digests on Run 111; tested original-export path and geometry corruption detection with synthetic complete export (no fills), both existing Range Short runs also checked for archive/digest compatibility. No actual staging run, dashboard build, or actual continuation fills tested locally. Synthetic fixtures not included. No investment or performance claim.
