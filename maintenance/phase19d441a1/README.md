# TradeTower — Phase 19D.4.4.1A.1: macro follow-up and horizon comparison

Research decision, 2026-12-21 Toronto: user approved targeted macro follow-up and raised intraday versus swing horizon. Preserve the original A artifact and all negative results. No switch to swing trading; no hard holding time, no Phase18L timeout, no trading configuration changes. Compare 24h and 168h as primary contrasts; 12h, 72h and 336h as sensitivities, not an optimized horizon search.

## Frozen protocol

- Dataset 1, exact same 18-symbol cohort and native 4h raw OHLC as A; 17 equal-weight ex-BTC assets supply broad context. 2025 UTC reused development; 2190 native states. Full old 363-anchor A/D2 fingerprints recomputed; overlapping 12/24/72h outcomes checked exactly on common sample. No 2026 accessed.
- Common 352 daily midnight anchors Jan1–Dec18 inclusive, all five horizons have complete paths through 2026-01-01 00 UTC (last 2025 candle close). Q1 warmup; Q2–Q4 through Dec18 same 262 evaluation dates. Only matured historical targets with end <= as-of enter estimates. All 4h bars timestamped at close; no future data used in features. No new 5m audit; inherit 27 native 15m OHL discrepancies, zero close discrepancies. No automatic missing-data fallback.
- Direction: all five baseline A predictors retained; normalized 7d/24h displacement = sum of broad log returns / sqrt(sum of squared increments), not statistical z-score. Require |strength| >= 1 and >=2/3 same-direction asset breadth. Persistence alternative uses 7d strength, entry 1.5 with breadth, hold while same signed strength >=0.5 even if breadth weakens; otherwise mixed. Initialized mixed January 1; reports number/duration of state episodes. Separate continuous expanding 2-variable ridge (7d strength and net breadth fraction; fixed penalty 0.1; unstandardized variables, intercept), compare to expanding unconditional return mean and zero. Fixed A direction target +/-0.5% and 2/3 breadth sensitivity; main scaled direction target +/-0.5% * sqrt(h/24) with 2/3 breadth so longer horizons don't automatically make thresholds trivial. No claim this is optimal scaling.
- Volatility: original prior 6d and recent 24h log-RMS levels; fixed geometric blend 50/50 (mean logs), expanding intercept-only historical log-RMS and causal fixed-penalty ridge on same two log levels. Actual future log-RMS MAE, RMSE, paired gains versus prior 6d and expanding mean. Relative categorical outcome as A; separate independent outcome uses fixed lower and upper RMS tertiles from Q1 observations matured by Apr1, frozen by horizon, evaluated Apr1–Dec18; labels of Q1 training data retrospectively computed with thresholds then known, no pre-Apr1 forecasts. This tests whether shared normalization accounts for previous apparent signal.
- Stress: prior A ±2% breadth shock and standardized 24h displacement / (prior 6d RMS * sqrt(6)), absolute threshold 2 and same-direction breadth >=2/3. Report conditional future return distribution, continuation proportion, volatility and shock counts. Shock probability evaluated only 12/24/72h; a long-horizon terminal ±2% move is not a flash crash. No inference of funding, liquidations, order flow, external macro, or true crash mechanics.
- Probability forecasts: same expanding unconditional and fixed shrinkage 20 as A (pseudocount 1, >=60 matured labels); Brier/log loss, calibration, quarter gains, actual underlying rows. Paired ISO-week intervals plus fixed 28-day block resampling (2,000 draws; roughly 10 blocks in evaluation). Both descriptive; long overlapping horizons particularly dependent. Not a significance test or selection of best candidate.
- Hypothetical directional price marks: fixed equal-weight initial notional basket marked on 4h closes; no execution model, entry timing assumptions, sizing, overlapping exposure/capital, stops or funding. Report gross all-date/selected, generic base friction 0.18%, stress 0.24% plus illustrative adverse 0.05% per begun 8h, both sides (not historical funding), selected-date tail, 4h close adverse/favorable excursion, quarter means. Report all development and common Q2–Q4 subset. These marks deliberately omit portfolio drawdown/PF/annualization; adverse excursion is not drawdown or intrabar liquidation risk. No claims of net strategy expectancy. No tuning or selecting horizons from output. Keep cost sensitivity separate from true historical funding/execution in later full engine.
- Practical interpretation: compare data quality/coverage, conditional probability and price distribution, volatility forecasting and adverse tails. No positive gross mark alone justifies switching to swing trading. Need time-separated validated local regime + strategy variants in engine; separate intraday and swing contracts if appropriate; compare cost-adjusted expectancy/PF/DD, capital exposure, duration, financing, funding, tail risks under comparable risk and multiple periods. Prior configurations remain failed evidence; entire strategy families not rejected.

## Run on staging (recommended for fresh source-read provenance)

No migration, service restart, rebuild or change to cache. Idle check is a snapshot not a lock; do not start a concurrent backtest while staging run active. From repository:

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d441a1_macro_horizons.zip
    cd maintenance/phase19d441a1
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    bash ../../maintenance/phase19d441a1/run_staging.sh "$PWD/phase19d441a1_results.zip"
    unzip -t phase19d441a1_results.zip
    unzip -p phase19d441a1_results.zip summary.md

New output path required. Staging reads only native 4h from existing local dataset adapter with read-only DB session. Host independently replays from exported raw bars, confirms result, packages atomically. Send compact ZIP; if blocked send diagnostic, don't bypass fingerprint.

## Optional offline replay (no backtest engine required)

Exact A archive contains necessary raw inputs; no fresh staging read. Can run even while active backtest if on another computer, not contending for staging CPU/storage. From extracted maintenance/phase19d441a1 directory, use a new path:

    python3 replay_archive.py /path/to/phase19d441a_results.zip /tmp/d441a1_offline.json
    python3 pack_report.py /tmp/d441a1_offline.json /tmp/phase19d441a1_offline_results.zip --git-head offline_archive
    unzip -p /tmp/phase19d441a1_offline_results.zip summary.md

This independently validates predecessor archive member hashes and protocol and checks exact frozen native fingerprints. Manifest explicitly labels offline provenance and read_only_session_verified=false because no database session exists. Staging actual runtime/read-only verification not claimed. Both paths should yield identical research statistics for identical raw dataset. Python3 standard library only for offline/host. No test packages or backups included.

## Roadmap
D4.4.1A.1 after A; next D4.4.1B local structure, directional efficiency, positively evidenced bounded range vs chop, persistence, volatility, transitions and uncertainty; include horizon compatibility, not forced resolution. C joint context and incremental comparison, D freeze and independent chronological validation with actual unused data inventory. Then D4.5 strategy research (including revisiting trend/range/transition when new mechanisms warrant), standalone engine, D5 macro ablation, D6 portfolio, D7 genuinely independent pass-forward/holdout. Existing full execution, lifecycle, dashboard and risk infrastructure retained. Shadow, Blofin linkage and live deferred. No 2025 candidate promoted from this stage alone.
