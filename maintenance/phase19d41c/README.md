# TradeTower Phase 19D.4.1C — Directional opportunity and relative strength

**Research only.** D4.1B's structural primary arm had 457 closed events, gross +0.02417R, base net -0.15579R, PF 0.8178 and stress net -0.2158R. Its 12h prior-uptrend reclaim diagnostic averaged +0.13125% hypothetically after costs, but the median was negative, the weekly interval spanned zero, and removing the largest 1% of outcomes reversed the mean. This motivates a new independent directional test, not another bracket adjustment. No proven edge yet.

## Dataset and frozen predecessor

Dataset 1, the same 18 Binance perpetual assets, calendar 2025 UTC. All of this is reused development data, never an independent holdout. No 2026 data is needed or evaluated beyond the exclusive end boundary. Existing Phase 19D.4.1(B) sources, costs and rules are frozen. The protocol fingerprints the exact accepted D4.1B result: 22,502 formation IDs and stabilization/reclaim/random signal clocks, and 66,639 overlapping 3/6/12h diagnostic rows whose timestamps permit a full 24h window. Any changed underlying OHLC source or referenced replay fails closed, returning an audit-only report where possible. Do not bypass the check to force a result; if legitimate corrections occurred, review and re-freeze.

Unchanged whole-universe data audit: continuous grid, valid OHLC, canonical 5m-derived 15m, native 15m close and native 4h close consistency. Grid/invalid series/close discrepancies block the study. O/H/L-only mismatches remain explicitly provisional. Previously the 2025 dataset had 27 such comparisons with disagreements across two timestamp incidents; this does not certify historical exchange truth.

## Three distinct questions, no optimization

1. **Does a trend actually persist?** At every fixed 4h UTC decision clock, use the existing D4.1 8-completed-hour local structure qualifier (efficiency >=0.35, rising highs and lows, positive direction for uptrend). Unlike the pre-formation qualifier, this is current as of the decision. The frozen classifier can also say downtrend, chop or transition. Do not force uncertain states to sideways.
2. **Is it mature or emerging?** At the last completed 4h clock, compute two consecutive 12h close-to-close returns (24h total), from native audited 4h data. Both positive = persistent; earlier nonpositive/recent positive = emerging; earlier positive/recent nonpositive = weakening; both nonpositive = nonpositive. These are simple sign-based hypotheses, not proof of trend duration or maturity.
3. **Is it an asset-specific opportunity instead of market drift?** Rank all 18 assets by trailing 24h return, tie-break lexical symbol. A leader has top-six rank, positive trailing 24h return and positive trailing excess over the equal-weight mean of the other 17 assets. All data is synchronized and closed as of the last 4h clock. No lookahead, no outcome-based symbol exclusion. This is cross-sectional price strength, not risk-adjusted alpha.

**Primary predeclared contrast:** current hourly uptrend + persistent + leader, evaluated at a fixed 12h diagnostic horizon. Compare all observations, current uptrend alone, uptrend+persistent, uptrend+leader, full conjunction. The 12h horizon comes from the preceding development clue and is not independent validation. Thresholds are intentionally simple fixed research choices, not optimized. 3h, 6h and 24h are descriptive secondary horizons; do not pick a winner after seeing the report.

Two populations remain separate:
- Fixed clocks every 4h from 2025-01-01 00:00 through 2025-12-31 00:00 inclusive: 2,185 clocks ×18 = 39,330 observations. No setup trigger, no gate on whether a trade would have occurred. Every asset and clock included.
- Frozen D4.1B stabilization/reclaim/seeded-random decision clocks, including geometry-rejected events. Evaluate current features as of that clock; keep the **original** pre-formation regime separately. Full 24h future observations required for all horizons. Expected 22,213 signals (one late signal excluded) with exact shared 3/6/12h diagnostic fingerprints. These signal populations condition on prior path; not causal treatment assignments or independent samples. Their 24h marks from signal can extend beyond the original 24h-from-formation diagnostic boundary, never beyond the dataset window.

## Synchronized controls and outcome measurements

Reference price = next 5m bar open at signal clock. Terminal price = last fully closed 5m close of the 3/6/12/24h window. Gross percent = 100 × (terminal/reference − 1); base/stress hypothetical net marks use unchanged ledger (6bps fee + 3bps/6bps adverse slippage per side). A net mark is not an executed position or an exit instruction. Include maximum favorable/adverse percentage excursions from reference over the full window and symmetric ±1% path test: first up/down barrier, both touched in same bar with ambiguous ordering, or neither. A bar open crossing a threshold precedes that bar's extremes. First-barrier state cannot retroactively change. ±1% is a descriptive common yardstick, **not** a stop or target.

Every distinct sample timestamp has a synchronized panel of all 18 asset forward returns for every horizon:
- **Same-clock leave-one-out market comparison:** subject gross return minus average gross return of other 17 assets; report peer beat fraction. Not a tradable hedge and not market-beta-adjusted alpha.
- **Same-clock primary vs nonprimary:** fixed 12h clocks with both populations, selected observations vs average other assets at same clock (weighted by selected observation count). Report weekly cluster interval.
- **Same-symbol/week fixed-clock control:** mean of that symbol's other fixed-clock outcomes in the same ISO UTC week/horizon; excludes identical decision clock. This retrospective comparator may include later and overlapping outcomes; useful descriptive time/asset context, **never** a deployable signal.
- **No-trade baseline:** zero; for each cohort net mark per original observation = sum of selected hypothetical net returns divided by all original observations, not by selected count. This helps distinguish conditional improvement from the cost of restricted opportunities. Not a capitalized portfolio return.

Summary reports gross and base/stress mean, median net, positive fraction, peer excess and own-week excess, path order/excursions, number of weeks, cohort coverage, quarterly/symbol/macro dispersion, uptrend maturity and rank-tercile breakdown, top-1%-winner removal sensitivity. D2 macro label is a descriptive split only, not a filter. Fixed-seed 2,000 ISO-week cluster resamples for 12h net, relative comparisons and per-original-opportunity policy differences. These are descriptive intervals, not independent confidence in deployable edge; common shocks and overlap are substantial. No real trade counts, PF, portfolio DD, position risk, funding or leverage in this research. Phase 18L timeouts remain removed.

## Run on staging

No database migrations, engine rebuild, restarts, namespace/cache writes, dashboard, live or paper strategy changes. Reads historical parquet via the existing range-aware adapter and metadata in a verified read-only session. Isolated Python process, but shares container/host memory, CPU and disk; wait until no active backtest, and do not launch one concurrently. Idle check is a snapshot, not a lock.

From repo root:

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d41c_directional_opportunity.zip
    cd maintenance/phase19d41c
    sha256sum -c SHA256SUMS
    cd ../../infra/staging

Run:

    bash ../../maintenance/phase19d41c/run_staging.sh "$PWD/phase19d41c_results.zip"

Expected if unchanged source/replay: 61,543 observations, 246,172 path records. Actual selected cohorts/outcomes unknown until staging. Runtime and file size not guaranteed. Raw OHLC is processed one symbol at a time; compact open/close arrays retained to build synchronized market controls. Report uses compressed columnar data, no full backtest logs or equity exports. New output filename required; script does not overwrite.

Then:

    unzip -t phase19d41c_results.zip
    unzip -p phase19d41c_results.zip summary.md

Send phase19d41c_results.zip compressed as-is; including blocked audit/reference report if returned. If uncaught error, send stderr. No full backtest or cache warm-up required. Container progress appears on stderr; stdout is captured and reconciled on host.

Result members: manifest.json (hashes, integrity, runtime, reference parity), protocol.json, audit.json, summary.md; on successful replay summary.json, samples.json, paths.json, market_panel.json, signal_reference.json. Host verifies source and protocol fingerprints, expected complete clock/symbol coverage, pre-entry feature timing and rank arithmetic, reference signal and path hashes, price and barrier invariants, panel subject parity and all summary arithmetic. It does not independently derive each raw feature or market return from parquet on host; container replay performs those reads. Atomic ZIP/no overwrite.

## Decision criteria and roadmap

A candidate must show meaningful positive directional gross and base net, persistence under stress, incremental evidence beyond market drift and simpler uptrend, adequate samples across weeks/assets/quarters, limited tail dependence, and sensible path behavior. A low win fraction alone is not failure, and higher selectivity is not inherently an edge. Reject unsupported hypotheses, not arbitrarily optimize gates. Weak or contradictory development evidence does not justify a new executable bracket. If strong and coherent evidence appears, freeze a structural entry/invalidation/target hypothesis, then assess closed net expectancy, PF, and realistic path/execution. Even promising evidence remains development; genuinely unseen validation later is mandatory.

Current D4.1C directional prerequisite. D4.2 independent Trend Short; D4.3 Range Long/Short (clear ranges distinct from chop); D5 macro interactions for viable sleeves; D6 portfolio allocation/shared chronological equity, correlation/exposure, realistic execution, drawdown; D7 true holdout; Phase 20 paper and production parity/forward testing; Blofin API, account linkage, shadow and live deferred until strategy and portfolio evidence warrants them. No strategy admitted to portfolio here.
