# TradeTower — Phase 19D.3.0 / 19D.3.1
**2026-12-19 (Toronto). Inspected main 17818bf6106e050ca78c4e61cea62d4d86b3868a ("macro benchmark").**

## Objective
D1 did not establish reliable entry edge; D2 staging integrity passed but macro direction/breadth did not establish predictive value. This package tests local market structure independently of entries and portfolio risk. It does not alter production classifications, candidate filters, strategy engine, paper trading, Guardian, database schemas, order execution, or any backtest feature cache. No rebuild, migrations, live activity or full backtest needed. 19D.2 remains a completed diagnostic, not an adopted gate.

## Install and run both studies
Copy the ZIP to staging, extract from repository root (adds only maintenance/phase19d3). Inspect before extracting if that directory already exists.

    cd ~/apps/trading-platform
    unzip /path/to/tradetower_phase19d3_inventory_local_structure.zip
    cd maintenance/phase19d3
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    git rev-parse HEAD
    docker compose ps backtest-engine
    curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool

Run only when engine is idle. Do not launch a backtest during the study. Runtime checks are advisory, not locks. The runner reads data through a separate process in the existing engine container with PostgreSQL default_transaction_read_only=on, 10s statement timeout, bounded raw OHLC reads and timestamp-only serial parquet batches. Host Python packs results. Do not clear the December cache or restart services.

    bash ../../maintenance/phase19d3/run_staging.sh "$PWD/phase19d3_results.zip"

    unzip -t phase19d3_results.zip
    unzip -p phase19d3_results.zip summary.md

Send **phase19d3_results.zip** unchanged. No additional full run exports. Output includes inventory.json, report.json, summary.md, manifest.json with byte counts/checksums and package source hashes. Detailed market observations are columnar JSON within report.json (columns and rows, floats rounded to eight significant digits for compactness; aggregate calculations use full precision); timestamp is epoch seconds UTC. If the inventory completes but the structure study fails, runner emits explicitly inventory_only ZIP without report.json and exits nonzero; send that plus first stderr error. A failed inventory stops with no accepted ZIP. Never relax checks to make a result pass. Output must not already exist. No dedicated test package included.

Actual staging runtime not measured. Timestamp-only scans across all historical dataset #1 5m/15m/4h parquet files can still take time. Study reads roughly 632k 15m bars (one asset at a time), evaluates 630,720 symbol-time states and computes compact sampled outcomes. This is far cheaper computationally than a production indicator-by-indicator cold backtest, but do not assume a fixed ETA.

## D3.0 — data and experiment inventory
Read all backtest_runs catalog rows, including incomplete or failed runs. Report run ID/date/strategy/version/status, key risk/fee/research configuration, stored metrics and full canonical config fingerprint (not full configs). Legacy total_trades/win_rate remain recorded catalog semantics, not asserted position-based metrics. Read historical_dataset_assets metadata for all datasets; choose latest row per dataset/symbol/timeframe using the same ordering as local_dataset.

For dataset #1 all parquet assets with 5m/15m/4h timeframes, scan actual open_time column only in serial 65,536-row Arrow batches; no price or indicator computation. For every observed year and timeframe, report rows, actual first and last open times, expected complete-year grid, missing rows within observed extent and days/bars missing at the boundaries, and complete-year eligibility. Validate aligned epoch-ms timestamps, ordered uniqueness, metadata row count, fingerprint of timestamps, file unchanged during scan. Invalid grids do not count as complete. For unsupported formats, inaccessible/malformed files or other timeframes/datasets, explicitly report unscanned/error/metadata only (do not read entire alternative formats). Audit warnings are not proof of eligibility; benchmark independently requires complete bounded 15m grid. Metadata-only records are not verified coverage.

Coverage is not historical contract listing evidence: first observation may be later than listing; absence may be data collection failure rather than absence of market. Full-year eligibility is strict (all UTC candle opens in year); partial eligible intervals are visible in scan. 2025 is known development. An earlier/later year intersecting any run's requested interval is conservatively marked prior_runs_present_review_before_assignment (even incomplete runs). A year without catalog records is unassigned, not assumed unseen. Deleted runs and external research cannot be inferred from catalog; operator must confirm provenance before fixing validation/holdout windows. 2022/2023 prior roles were discussed; 2024/2026 and actual prior use remain unknown. Do not examine prices or performance of potential untouched windows as part of this inventory; catalog metrics are from already existing runs.

## D3.1 — frozen local-structure experiment (2025 development only)
Use dataset #1 frozen 18-asset cohort (same C1/#91/D2 universe). Complete 15m bars only, latest close at candle open+15m <= decision time. Study starts 2025-01-01 00:00 UTC, ends 2026-01-01 00:00 UTC exclusive for state classification. Required warmup = 33 completed bars at first classification (including predecessor), and last 2025 open is Dec 31 23:45. Validate actual timestamps (strict complete sorted grid, no missing/duplicate/off-grid rows), finite positive internally valid OHLC, raw per-asset OHLC digest. Invalid candle data aborts rather than filling gaps or treating missing as neutral; valid zero ATR produces unavailable state.

### Classification hypotheses (locked before staging output)
At each 15m boundary use previous 32 closed bars (8h) plus predecessor close. ATR is simple mean of last 14 true ranges, using prior closes. Efficiency ratio ER = absolute displacement of the 32 closes including predecessor, divided by total absolute successive close changes (zero if flat). Displacement = signed change over 32 bars / ATR.

Simple reference:
- Uptrend when ER >= .45 and displacement >= +2 ATR.
- Downtrend when ER >= .45 and displacement <= -2 ATR.
- Otherwise nondirectional (separate unavailable if ATR zero).

Candidate:
1. Clean uptrend/downtrend refine reference: max high and min low of most recent 16 bars both progressed in reference direction by at least .25 ATR versus preceding 16 bars. No future swing confirmation or pivot lookahead. Test added structure versus simple reference on same opportunities.
2. Frozen range bounds are high/low extremes of first 24 of 32 past bars (6h). Remaining 8 past bars test containment: closes within bounds plus/minus .1 ATR, most recent close strictly within or at bounds. Width >=3 ATR and >=0.72% of current close (4 times illustrative D1 18bps round-trip friction, a geometry floor not a tradable return or cost model). ER <= .25. Require at least TWO distinct touches per boundary within outer 15% band across past 32 bars; a touch close must be on proper side of midpoint; same-side rearm requires close at/beyond midpoint toward interior and >=4 bars between counted touches. This is a testable range hypothesis, not perfect ground truth.
3. If not trend/range, inefficient ER <= .25 with recent containment becomes chop (no confirmed repeated tradeable range). Otherwise transition/uncertain (including unconfirmed recent break). Data unavailable kept separate. Candidate prioritizes trend, then range, then chop, then transition.
4. Volatility width/ATR are structural measurements, not risk sizing, and no macro gating. D2 macro tags are historical diagnostics only.

Parameters intentionally not tuned. Other lookbacks, adaptive bands, EMA/ADX/BOS indicators may be separate later hypotheses, not added now. Explicitly record state/reason, signed displacement, efficiency, bounds, width, recent containment and touches. Compute state at every 15m boundary for per-asset episodes, transitions and monthly coverage, but market-outcome samples use fixed common clocks.

### Outcome study
Primary common sample: all 18 symbols at 00/06/12/18 UTC, Jan 1 through Dec 31 00:00 inclusive, so all 6h primary, 12h and 24h sensitivity outcomes stay inside 2025. 1,457 decision times, 26,226 symbol-time rows. Six-hour target intervals non-overlap on that regular grid; other horizons overlap and crypto assets are correlated. Every outcome starts from the last fully closed 15m close, path uses only subsequent OHLC. Compute:
- Return in percent and ATR units (not trade R), next-path efficiency, directional signed return/hit rate, favorable/adverse excursions for directional labels. Compare candidate and simple reference directly on common grid, then confirmed/unconfirmed reference-direction subsets by sign.
- Frozen range bounds, future close and high/low containment, final close outside. For a current close in outer 20% of the frozen range with width floor satisfied, evaluate first future midpoint touch versus strict violation of the boundary on that side (lower edge = price rises to mid before breaking low, upper edge converse). If both occur inside one 15m bar mark ambiguous; unresolved kept distinct. Success denominator includes both ambiguous and unresolved. Candidate range vs other width-qualified edge cohorts by lower/upper edge, never assumed trade fills. 15m high/low cannot establish intrabar order; using ambiguous as non-success is deliberate.
- Compare quarterly, by asset and D2 macro context under frozen classifier. Time-clustered weekly resampling (2000 seeded draws, seed 190301) for trend confirmation differences in signed ATR, paired neutral-zero score vs reference and range edge midpoint-first deltas. Common reference direction cannot be reversed by candidate; neutral-zero is a descriptive abstention score, not equal exposure. Correlations and overlapping observations remain; resampling ranges are descriptive. There are no fees, funding, order fills or strategy PnL in market outcome paths.

### Archive reference and exact legacy comparison
Reference derived from verified D2 frozen reference and D2 result archive (source hashes and manifest verified, exact archived entry records reconciled); original annual #91 and C1 compact ZIP match verified D2 source hashes. Extract 873 annual, 240 C1 entry-decision latest 15m closes and verify their closed timestamp alignment; 238 matched C1 D1 events reused. Also extract actual legacy strategy_signal regime from annual #91's archived CYCLE_DECISIONS at exact 15m-aligned times only, with price closes for all 18 assets from the same sampled snapshots. These are recorded selected/reported legacy signals, not full market classification of all assets/times. No fabricated old labels or approximate production factory replay. Frozen totals: 26,078 distinct 15m price anchors, including 25,236 5m-snapshot-to-15m close checks (observations, deduplicated with position anchors); 21,773 available archive labels before common horizon boundary trims, 915 on primary grid before trims. Required warmup and anchors must agree on staging.

Compare legacy and candidate on archive-aligned symbol/time subset (all exact 15m archive timestamps whose 24h outcomes fit 2025; and its exact intersection with primary grid), separate from unrestricted sample. Comparisons are conditional on selected/logged legacy signals; no claim of unbiased full legacy comparison. Report confusion/cross-tab as descriptive label correspondence, NOT ground-truth classification accuracy. The mostly separate archive sample shares underlying markets and cannot be treated as independent evidence.

Attribute existing C1 fixed-horizon net event R and annual closed-position net/realized R to candidate state at latest fully completed 15m boundary <= original decision, grouped by old and new regime and side. No off-grid forward event approximations for entry tests: reuse original outcomes. C1 and #91 overlap; do not pool as evidence. This is observational, not a replay of filtered decisions. Late entry/exhaustion remains a hypothesis to investigate using D3/D4 path and timing, not proof of cause.

### Decision review (not a trading strategy approval)
- Validate inventory coverage and provenance, all reference anchors, sample counts, and causal logic before examining results. No new holdout claimed from inventory alone.
- Evaluate primary 6h first: useful trend-state coverage by sign, positive mean signed ATR, whether reference confirmation improves direction outcomes in both signs, favorable/adverse excursions and hit rate, consistency across quarters/assets. Inspect weeks and cohort sample sizes; sparse cells are inconclusive.
- For range require meaningful repeated edge cohorts, better containment than chop/transition, midpoint-first advantage versus other comparable-width edge observations on BOTH sides, inspect unresolved/ambiguous rates and volatility. A low-efficiency state is not sufficient.
- Inspect episodes/transitions, abstention and distribution, quarterly dispersion, 12/24h sensitivity, weekly uncertainty. All numerical checks are diagnostic, not evidence of after-cost tradable edge. If neither family distinguishes structure, document failure and use a separate preregistered variant only after review.
- 19D.3.2 will freeze/validate an interpretable candidate on chronological pass-forward data before connecting strategy hypotheses. Then 19D.4.0 benchmark harness, independently test trend long, trend short, range long, range short (19D.4.1–3), optional family only with evidence. 19D.5 macro incremental tests only after standalone merit; 19D.6 shared portfolio replay; 19D.7 frozen validation. Phase 20 forward paper/replay and live track deferred. No Phase 18L timeout/stale exits, no risk escalation, no trading parameter changes.

## Reference reproduction (optional, offline)
Original input ZIPs not required on staging; packaged reference is ready. To recreate it:

    python3 prepare_reference.py --d2-reference /path/to/macro_reference.json --d2-results /path/to/phase19d2_macro_results.zip --annual /path/to/tradetower_backtest_run_91_complete.zip --c1 /path/to/phase19c_C1_C2_research.zip --out reference.recreated.json
    cmp reference.json reference.recreated.json

Local verifications: actual archived source/reconciliation checks, syntax, synthetic structural examples, gap/duplicate rejection and ambiguous target/invalidations, synthetic 90-day and full-year execution/exports (see operator delivery notes). Timestamp audit tested with mock Arrow batches and real NumPy, not real parquet files in this workspace. Actual staged data quality, OHLC alignment, timing and outcomes remain pending. No repository commits or staging writes performed by this deliverable.
