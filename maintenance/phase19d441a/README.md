# TradeTower Phase 19D.4.4.1A — Macro context reconstruction

Decision record (2026-12-20 Toronto): user confirmed research top-to-bottom: broad macro -> asset regime/market classifier -> strategy mix -> execution/portfolio. D4.4.0 technically accepted, no transition family admitted. Trend Long indefinite hold, Trend Short temporary hold, both Range directions on hold; recovery and resumption clues remain exploratory; breakout directions deferred rather than canceled. No production strategy, risk, execution, UI, DB, cache or service deployment changes.

## Why this milestone is different

D2 examined whether 7d BTC and 7d breadth predict subsequent direction. That failed as a robust directional gate. Macro can be informative about market-wide stress, volatility or participation without predicting simple price sign. D4.4.1A therefore investigates three predeclared independent questions. Macro in this package means **crypto-wide context** using existing Binance futures history, not economic indicators, yields, central bank announcements, equities, USD, funding, liquidations, order book or sentiment. Those would require separate trustworthy point-in-time sources, not inferred from candles.

### A. Direction and participation

Equal-weight fixed ex-BTC 17-asset cohort; BTC measured separately, not included in alt benchmark. At each completed 4h as-of:
- Existing BTC7, BTC30, BTC7+breadth7 labels are frozen comparators from D2 (neutral renamed mixed only).
- Broad 7d context: mean of 17 individual simple 7d returns >=+1% and >=2/3 up for bullish; <=-1% and >=2/3 down for bearish; mixed otherwise.
- Recent 24h state: same construction using +/-0.5% and same breadth.
- Keep continuous mean and median, breadth, dispersion, BTC7 and BTC30. No automatic veto or side choice. All states known from data; mixed does not mean sideways or missing.
- Future broad direction target at fixed 12/24/72h: mean of individual returns >=+0.5% / <=-0.5%, same-direction participation >=2/3, else mixed. This strict operational target is not ordinary terminal-sign accuracy or a claim of true regime. The horizon thresholds deliberately held constant for sensitivities, not tuned. Gross signed return scores and direction hit also reported to reproduce legacy D2 behavior.

### B. Volatility compression / expansion

For each completed 4h increment compute mean of 17 alt log returns (percentage units; equal-weight broad-market path proxy, not investable basket NAV). Measure root mean square (RMS, not mean-centered variance):
- Recent RMS across 6 increments (last 24h).
- Prior RMS across 36 increments (the six days before the last 24h, disjoint).
- Recent/prior ratio <=2/3 compression, >=1.5 expansion, otherwise normal. Positive numeric floor of 1e-8 percent only to handle exact flatness.
- Future independent RMS of increments over each horizon, classified relative to the same *frozen* prior six-day scale. Common denominator can introduce mechanical association; do not equate conditionally predicted ratios with genuine skill. Separately compare actual future log RMS prediction MAE using recent 24h level versus prior six-day level (no refit). Asset-level volatility and relative dispersion remain separate later local classifier questions.

### C. Synchronized shocks

Past 24h and future horizon labels: down shock when equal-weight mean <=-2% and >=2/3 assets fall; up shock mirror; other otherwise. Broad movement proxy, not actual liquidation detection. Test previous shock state, recent vol state and broad7 separately for predictive information, no joint grids. Report event counts, probabilities and calibration; small rare-event cells not conclusive. No crash identified from future outcome may become an entry trigger.

## Chronology and comparisons

Dataset 1, all 18 frozen symbols; 2025 UTC inclusive start/exclusive end; same 2,190 native 4h state clocks and 363 daily midnight UTC anchors (Jan 1-Dec 29 inclusive, all full 72h horizons). 24h primary; 12/72h sensitivities. 30d BTC and 7d alt warmup plus previous native bar identical to D2/D4.4.0. All 2025 already examined development. Count each market date once, not 18 independent replicates. Native 4h grid, per-source OHLC fingerprints from D2/D4.4.0 exactly; previous 5m/native and cross-4h close audit inherited, not fresh 5m replay; 27 known native 15m OHL discrepancies remain provisional. Raw native OHLC embedded in compact report; host reconstructs grid, original native hashes and all features/outcomes independently. Exact D2 projection parity locked from 2,190 legacy timeline states and 363 daily forward rows (BTC signs, breadth counts/mean/median, forward alt return/breadth and BTC return), fail closed on mismatch. Raw OHLC mismatch or bad grid blocks; never interpolate or relax checks.

### Causal probability benchmark, separate from gross directional diagnostics

Use January-March warmup (minimum 60 matured labels). Sequential evaluation April 1-Dec 29, 273 common daily dates on full coverage. At time t and horizon H, only include historical outcome if its end timestamp <= t, never partial or future labels. Expanding unconditional empirical probabilities with one pseudocount per class are the baseline. For each separate categorical model, condition on its current state and historical outcomes by that state, with fixed shrinkage weight 20 to the current unconditional prior. No training or tuning of thresholds, no search or selecting winner by 2025 PnL. Evaluate three-way multiclass Brier score (sum squared probability errors, lower better) and log loss. Paired gain = baseline loss minus model loss, positive better. Report fixed 2,000-draw ISO-week cluster intervals, per-quarter gains, minimum state history, calibration by fixed 20-percentage-point bins, and underlying probabilities/training counts. Overlapping 72h paths and common market shocks extend dependence beyond weeks. All intervals descriptive. Chronological updates on reused data are NOT holdout validation; no 2026 reads or claims of virgin data.

Directional model comparators: BTC7, BTC30, D2 BTC7+breadth7, broad7, broad24. Volatility: recent relative-vol state vs expanding unconditional probabilities and additional continuous level baseline. Shock: previous shock state, recent volatility state, broad7. No combined/high-dimensional policies. No fee model or actual trading in macro forecast research; gross signed price diagnostics are not strategy returns. If direction is unreliable, retain descriptive context or uncertainty rather than mandatory side alignment; volatility/stress could still offer incremental information for regime routing. Require stable positive primary Brier gain vs baseline, evidence across time and calibration/coverage, no post-hoc threshold selection; then separate incremental test conditioned on local state and independent subsequent period. Failure of all macro candidates means allow no-macro baseline; do not invent useful regimes.

## Run on staging

Separate read-only Python process in backtest-engine image. No engine restart, rebuild, migration, strategy mutation or cache warming. Only native 4h candles, no 5m/15m reread. Idle check is a snapshot, not a lock; wait for backtest to finish, prevent concurrent runs during replay.

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d441a_macro_context.zip
    cd maintenance/phase19d441a
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    bash ../../maintenance/phase19d441a/run_staging.sh "$PWD/phase19d441a_results.zip"
    unzip -t phase19d441a_results.zip
    unzip -p phase19d441a_results.zip summary.md

New output path required. Read progress stderr; report validated and atomically packaged by host; result includes compact native 4h OHLC, full state timeline, daily outcomes, forecasts, summary, manifest/protocol. Send ZIP compressed; blocked report or stderr for errors, don't bypass parity. Actual staging historical results and runtime not yet verified.

## Roadmap — top-down research gate

19D.4.4.1A (this): macro context direction, volatility, shock/participation evidence, simple baselines.
19D.4.4.1B (next): local regime foundation independent of macro. Characterize direction, progress vs chop, positively evidenced bounded range, compression/expansion and transitions; use causal multi-timeframe features and explicit uncertain state; labels and probability targets not fit to trade PnL. Assess past descriptive consistency, episode persistence, prospectively measurable path properties, cost-relevant location and uncertainty. No single scalar score demanded. Use simple baselines and no forced trade.
19D.4.4.1C: test incremental macro information relative to local-only model on common date/symbol outcomes, not impose hard macro gate. Compare classifier dimensions independently and sparse state groups without mining arbitrary combinations. Retain only supported contextual features.
19D.4.4.1D: freeze candidate contracts and transfer to time-separated data, with purging/matured labels, preferably independently reserved unseen history. 2025 and inspected 2026 Jan-Jun portions not pristine; earlier historical dates can be robustness development, not chronological forward. Update data provenance/inventory and reserve truly untouched periods before any final acceptance.
19D.4.5 independent breakout Long/Short, revisit hold strategies only when new causal evidence warrants; strategy eligibility and selection conditioned on tested state. 19D.5 incremental macro/strategy interaction, D6 full backtest engine chronological portfolio under capital/exposure/risk constraints, D7 pass-forward and untouched holdout. Phase20 parity and forward paper; 21 optional optimization; 22-24 hardening/readiness; shadow, Blofin API, account links, live execution deferred. Existing Phases14-18 engine, ledger, risk, partial fill/TP/SL management retained. No revival of Phase18L timeout/stale exit. No guaranteed trading edge.

