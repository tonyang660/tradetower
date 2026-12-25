# Phase 19E.3.2 — Failed-auction mean-reversion experiment
December 25, 2026. Research only; not production strategy admission.

## Evidence and hypothesis
Run 107 is the control (E3.0-C1, Q1 2025): total -$295.80, 136 closed positions, PF .784, expectancy -.107R, max DD 24.37%. Range sleeves combined -$249.76 over 45 positions (PF .561, expectancy -.295R): 25 never reached TP1, 20 reached it, seven of those still lost money, and only eight ultimately hit TP3. Range Short: 27 positions, -$202.02, PF .433, median MFE .462R. Range Long: 18, -$47.74. The original entry could fade an ordinary outer-zone touch and the exit ladder required a substantial traverse beyond equilibrium. The earlier 19D.4.3.0 market-only study also showed that simple proximity to a boundary was not sufficient (breach frequently preceded center touch). These are explored-period observations, not evidence that the new design wins.

Phase 19E.3.1 five-minute trigger experiment is rejected on Q1 development evidence (run 108: -$705.55, PF .717, DD 41.44%). The user specified a 5m operating cadence, not a universal 5m entry confirmation. Use 1h entries for this test, with the original five-minute cycle throughout. Do not rerun 107 or 108.

## Single range-sleeve variant: sweep_reclaim
A separate pure module, range_reversion.py, implements the following long/short mirror (one experiment, no grid search):
1. Only after the SAME existing hourly probabilistic classifier/allocator selects sideways and passes its original structure gate (24h range, ER, existing 2+ touches per boundary, 2–10 hourly ATR width, unqualified trend). No fallback to another family or change to the market state.
2. Keep the same 24 completed pre-trigger hourly bars and their low/high. Fixed midpoint = (support+resistance)/2. As an actionable-range filter each 12-bar half must have observed closes strictly on BOTH sides of the midpoint (two-sided auction, not merely a flat net move from beginning to end). No fitted threshold or added BTC direction gate for ranges.
3. Failed breach: long, the SINGLE completed hourly trigger's low strictly breaches frozen support and closes strictly inside the lower quarter; short, its high strictly breaches resistance and closes inside the upper quarter. An exact touch is not a sweep. A candle sweeping both edges is rejected because intrabar ordering is unknown. No second bar, no 5m entry filter, no chasing a close beyond the edge quartile. Uses the actual completed signal hour, never future candles.
4. Entry at trigger close, using the original limit-entry lifecycle. Stop beyond the failed breach extreme +/- 0.25 hourly ATR; retain core .75 ATR minimum risk, 3 ATR maximum and first target >=1R. No artificially tightened stop. Initial risk drives sizing as before.
5. New planned profit-taking is toward equilibrium: TP1 at 2/3 of the entry-to-midpoint distance, TP2 at 5/6, TP3 exactly midpoint. Retain fixed partial sizes 50/30/20. The existing engine reprices protective levels relative to the actual fill, so the final actual TP3 can be shifted by the entry-fill delta; planned levels and repricing are recorded. Do not change global engine repricing/exit behavior to enforce an exact midpoint after fill. No stale-time exits, SL2, new risk overrides, or new execution logic.

These fractions and the quartile are simple declared structural choices, not fitted to Q1 outcomes. This is a composite sleeve redesign (balance, trigger, targets), so an improvement would not isolate which component helped. The more selective signal may produce few trades; do not infer edge from a sparse result or tune thresholds to the same quarter to force profitability. If justified, follow up with independent range-only tests (legacy vs variant) to separate sleeve edge from portfolio interactions, then validate on more windows.

## Compatibility
- V2.1 only: v21_range_mode = "legacy" (default) or "sweep_reclaim". Strict validation, persisted in config and explicit mode-specific diagnostics. Sweep/reclaim requires v21_entry_timeframe="1h"; reject combining with the experimental 5m trigger rather than silently changing timing. V2.0 and V1 unaffected. Existing model.py and core.py hashes preserved: no retraining.
- Run 107 already used hourly entries (entry-timeframe field absent historically, logically "1h"). New config explicitly records "1h" and the range variant. Compression OFF, BTC alignment ON, all sleeves, identical risk, costs, dates and symbols. Non-range decision rules unchanged; fills can differ because portfolio equity, position slots, guardian cooldowns and risk gates interact.
- Five-minute decision/management cycle with five-minute execution candles and existing logical 1m lifecycle, not a new entry confirmation. No migration, feature-cache action, runner modification or additional detailed logs. Hourly candidate logs/position metadata contain new range diagnostic data. Old helper preserves underlying data, but new helper additionally audits geometry and records TP1/2/3 progression by sleeve.

## Deploy while engine idle
Extract into ~/phase19e32_bundle; from repository root:
```bash
python3 ~/phase19e32_bundle/maintenance/phase19e32/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e32_bundle/maintenance/phase19e32/verify.sh
```
Exact current source hashes plus key dependencies guarded. STOP before writing unfamiliar source; send the output if so. After refresh, V2.1 shows Range strategy: Legacy / Sweep-reclaim. Keep Entry trigger timeframe = 1h and compression disabled. Defaults preserved for existing runs.

## One paired test E3.2-C1
From infra/staging:
```bash
bash ~/phase19e32_bundle/maintenance/phase19e32/start_comparison.sh
```
The script checks registry then validates and submits exactly one asynchronous backtest, no retries. Exact run-107 config extracted from supplied manifest-verified compact archive, with new range mode and explicitly recorded reference entry clock. No control rerun. If response interrupted, check active job before resubmitting. Alternative UI: replicate exact run 107, choose 1h entry, sweep/reclaim, compression off; use only one method.

## Compact result
Export as E3.2-C1.zip and copy the new helper maintenance/phase19e32/tradetower_compact_phase19e32.py to the local Mac:
```bash
python3 tradetower_compact_phase19e32.py E3.2-C1.zip --out phase19e32_C1_research.zip
```
Send compact archive. Verify model SHA, expected 38,628 valid hourly model observations and state occupancy, no compression, range_research_audit passed and reconciled ledger. Audit uses recorded trigger time, frozen geometry, swept edge, targets, stop and unique proposal linkage; not an independent raw-candle validation. Compare per-sleeve and portfolio position PF, R expectancy, gross/net P&L, max DD, opportunity and fill counts, TP1 before stop, MFE/MAE, share of profitable TP1 hits, turnover/costs and holding. Pay attention to reduced opportunities: a smaller loss merely from sitting in cash is not sufficient. Q1 2025 remains explored development data, no claims of alpha.

## Roadmap
19E.3.0 ablation verified; 19E.3.1 rejected on development evidence; 19E.3.2 range reconstruction pending paired benchmark. Next 19E.3.3 trend refinement, 19E.3.4 transition/breakout reconstruction, followed by independent sleeves/portfolio allocation (19E.4) and frozen multi-year validation, cost and execution robustness (19E.5). Shadow, live, Blofin remain deferred until demonstrated net edge.

## Local verification
Inspected current repo; applied exact hashes. Guarded install refuses modified source before writes; idempotent. Python compile, manifest/run-107 config parity, strict compatibility, 56 synthetic default/range-only dispatch cases (non-range decisions identical), 19 pure geometry checks (symmetric long/short, tiny prices, stale/future-gap handling, ambiguity, balance, stop floors/caps, minimum room), synthetic compact audit valid and corrupted targets all passed. Staging full build, browser visual check, market-data replay and performance result remain pending. Synthetic tests validate mechanics, not profitability.
