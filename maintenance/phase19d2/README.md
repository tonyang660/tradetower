# TradeTower Phase 19D.2 — independent crypto-market classification
**2026-12-19 (Toronto). Repository inspected at main a701f2dee1097d1926af48a4a658f1a49f4b6146.**

## Purpose and scope

D1 did not establish robust entry edge. We will not repair that by increasing risk, changing thresholds in the old entry scorer, or automatically favoring short trades. First separate market-wide context from asset-specific structure. In the baseline backtest strategy, the field called macro_bias derives from the asset's primary regime; it is not independent market-wide evidence. This deliverable establishes and measures one simple candidate market-context classifier before connecting anything to the decision pipeline.

This is an offline, read-only research package. It does not update strategy-engine, paper execution, evaluator, risk, Guardian, dashboard, schemas, or the backtest feature-cache namespace. No engine rebuild, cold feature-cache construction, new simulated positions, or migration. It reads existing 4h candles through the deployed backtest-engine range-aware dataset adapter.

## Frozen research design (before viewing outcomes)

The market context is a **crypto-market directional bias**, not a global macroeconomic model, nor a local trend/ranging classifier. Fixed dataset #1 cohort: BTC plus ETH, XRP, LTC, LINK, ADA, BNB, ZEC, XLM, XMR, DOGE, DOT, SOL, HBAR, ARB, SUI, 1000PEPE, SEI (all USDT). The 18 assets are the same reference run universe. Do not substitute missing assets or choose a new cohort after seeing results. BTC is intentionally excluded from the broad 17-alt target and breadth calculation. The frozen research universe is not a time-varying historical market capitalization universe; historical selection/survivorship bias remains.

At each 4h boundary t in UTC:
- Use the actual completed close of the candle opened at t-4h; no incomplete or future bars. Calculate the simple BTC return and each other asset's return over the previous 7 calendar days.
- Bullish: BTC 7d return > 0 and at least 2/3 of the 17 alts (12 of 17) have positive 7d returns.
- Bearish: BTC 7d return < 0 and at least 12 of 17 alts have negative 7d returns.
- Neutral: neither test passes. An exactly flat asset is counted as neither up nor down; flat BTC produces neutral. **Neutral means directional market context unconfirmed, not local sideways, a lack of volatility, or permission to mean-revert.** Missing primary data fails the study, not neutral.
- Also calculate BTC7-only and BTC30-only sign classifiers as controls. BTC30 is an independent comparator, NOT a requirement or extra filter on the primary model. If the initial 30d history is unavailable, only a contiguous leading missing BTC prefix is permitted; primary 7d warmup must still be complete. Slow labels are then explicitly unavailable until enough history exists, and comparisons also report common eligible dates. Never interpret unavailable as neutral.

No moving average combinations, optimization loops, learned models, tuning knobs, risk changes, or additional indicators. The 7d and 2/3 choices are deliberately fixed, simple research hypotheses, not claims that these parameter values are optimal.

### Does breadth add value beyond directional exposure?

Evaluate 2025 (Jan 1 00:00 UTC through Jan 1 2026 00:00 UTC), already examined data, as diagnostic/development only. Compute 2,190 4h contexts. For market outcome evaluation use 00:00 UTC every day on the common 363-date sample Jan 1 through Dec 29, inclusive, to keep all future targets inside the reference year. Primary target is the arithmetic mean of the 17 alt simple price returns over the next 24h; 12h and 72h are sensitivity checks, not alternative selection criteria. 72h outcomes overlap. Basket outcomes are descriptive price changes, NOT executable fills, fee-adjusted returns or a compounded portfolio. Report BTC and median alt outcomes as supporting measures.

Compare:
1. No macro: unconditional distribution/mean return of the basket (not a trading arm).
2. BTC7 sign and BTC30 sign as cheap directional controls.
3. BTC7 + breadth7 as the candidate. It only suppresses unconfirmed BTC directions; it cannot reverse them. Confirmed dates have the same prediction as BTC7, so the central test is whether signed returns on confirmed dates are better than on unconfirmed dates, conditional on BTC sign separately.
4. Direction coverage, hit rate, per-state mean/median returns and signed mean; also a descriptive neutral-zero score over the known dates. That score is not a comparison at identical market exposure. Report paired neutral-zero score delta and quarterly dispersion. Calendar-week cluster resampling (2,000 seeded draws per horizon) describes uncertainty; the sample is dependent, not iid, and these ranges are not formal significance tests.

Review, without tuning:
- At least 30 daily observations in each bullish/bearish/neutral state for the primary target.
- Bullish mean alt return positive, bearish mean negative, and confirmed directional signed mean positive.
- Confirmation increment positive for BOTH BTC-up and BTC-down groups. Inspect group sizes, weekly resample ranges, 12h/72h sensitivity, and quarters. An encouraging point estimate with an interval spanning zero or concentrated in one quarter is weak evidence. Inspect coverage and episode durations; a rule that almost always abstains has limited practical value.
- Failure or sparse evidence is a finding, not a reason to tune until it passes. Even all descriptive flags passing is not a reason to integrate into live or paper execution. A macro layer is not itself a strategy or proof of edge. Its eventual policy (if justified) is another experiment.

### Does the old strategy behave differently in different contexts?

Join at latest 4h boundary <= actual recorded submission decision, NOT close/exit time:
- C1 run #96 D1 matched event results: 238 of 240 original entries share the 6/12h benchmark horizons and matching availability. Reuse their original net event R and paired control values; group by market alignment, regime, side, symbol, and quarter. Do not reconstruct full C1 equity from overlapping events.
- Earlier full-year baseline run #91: 873 closed-position outcomes (observed actual net P&L, realized R). Group by macro alignment, local regime and side, symbol, and quarter. The entire archived ledger reconciles to -1055.61547093 net. C1's complete ledger reconciles to +202.81746553.
- Aligned = long/bullish or short/bearish; opposed = long/bearish or short/bullish; neutral is its own group. Also report BTC-only alignment. These are conditional descriptions of old entries, not a replay in which all opposed trades are removed. Balance, capacity, execution and future trade selection would differ in a true replay.
- Never combine the two sets as independent samples; C1's calendar interval overlaps #91. D1 event R is not annual ledger R. All 2025 quarters have been seen and cannot be considered untouched OOS.

## Provenance and fail-closed checks

The included macro_reference.json was extracted offline from the original verified C1/C2 compact archive, D1 result ZIP, and completed annual #91 export. Each manifest member checksum and length was checked. Submission log timestamp, cycle, symbol, side and closed-position counts agree. D1's event keys match C1 reference decision keys, and its excluded entries account for the remaining two. Archive hashes are included.

The reference contains 1,261 distinct 4h close anchors, including 396 cross-timeframe checks from C1's 5m close maps at exact 4h boundaries. The study requires them to agree with staging candles, verifies complete required 4h grids, valid finite positive OHLC, no duplicates, and records a SHA-256 fingerprint of the consumed OHLC per asset. These are strong spot checks, not proof that every raw candle equals the original unarchived dataset. If a mismatch occurs, inspect the source; do not relax checks to make the study pass.

## Operator procedure (same model as 19D.1)

Copy the ZIP to staging. Extract from the repository root; only maintenance/phase19d2 is added. If that directory exists, inspect it first.

    cd ~/apps/trading-platform
    unzip /path/to/tradetower_phase19d2_independent_macro_classification.zip
    cd maintenance/phase19d2
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    git rev-parse HEAD
    docker compose ps backtest-engine
    curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool

Wait until the engine is idle and do not launch another backtest until this study completes. The runtime check is advisory, not a lock. The script uses a separate read-only PostgreSQL connection to look up existing historical asset files, plus raw file reads; no job is started in the engine. Do not rebuild or clear cache.

    bash ../../maintenance/phase19d2/run_staging.sh "$PWD/phase19d2_macro_results.zip"
    unzip -t phase19d2_macro_results.zip
    unzip -p phase19d2_macro_results.zip summary.md

Send **phase19d2_macro_results.zip** unchanged. It contains compact report.json (timeline, daily outcomes, grouped stats, joined entries, integrity), summary.md, and manifest.json with hashes. No original large ZIP exports or full engine replay. Raw 4h data read is only about 40k rows; actual staging duration is not measured. Errors fail the command without an accepted partial report; the output name must be new. No dependency install. Standard library Python for the research/packaging scripts; existing backtest engine provides the dataset loader.

To reproduce the frozen reference offline if all original archives are available (not required on staging):
    
    python3 prepare_reference.py --c1 /path/to/phase19c_C1_C2_research.zip --d1 /path/to/phase19d1_C1_results.zip --annual /path/to/tradetower_backtest_run_91_complete.zip --out macro_reference.recreated.json
    cmp macro_reference.json macro_reference.recreated.json

Local checks performed: original archive reconciliation, Python compilation, shell syntax check, synthetic full 2025 study (incl optional BTC warmup prefix, 18 symbols, timeline, reference join, bad grids, result manifest). No synthetic test files are included. Actual staging dataset result is pending.

## Roadmap checkpoint

- Phase 19A/B research analytics, 19C diagnostics, dashboard DP0-DP3 and engine HF1/HF2 operational improvements completed in previous work.
- 19D.1 completed: insufficient evidence of reliable net entry edge under the primary fixed-horizon study.
- 19D.2 research implementation delivered; staging results pending review. Retain or reject the candidate only based on evidence. Keep the experiment and result for reproducibility. No runtime adoption now.
- 19D.3 redesign local market regime (clean up/down trends versus confirmed range versus transition/chop/uncertain); compare simple hypotheses with objective diagnostics, independent of macro directional classification.
- 19D.4 reconstruct trend-long, trend-short, and range behaviors as separate hypotheses. Measure net increment over simple controls with common cost/execution assumptions and compare to no macro. Avoid adding complexity merely to suppress losses on the development sample.
- Freeze chronological development, walk-forward and untouched holdout selections before tuning; Phase 20 forward validation only after robust net OOS evidence. Shadow, exchange private API/account linkage, Blofin, and live capital remain deferred.
