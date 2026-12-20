# TradeTower — Phase 19D.3.2 frozen pass-forward local structure validation
**2026-12-20 (Toronto); current main inspected f98e3a5c70358ff71ecd589c761efbc5cff7ac4b.**

## Decision and window
D3.0/D3.1 complete; 2025 local structure diagnostics accepted as research evidence, not strategy admission. D3.1 benchmark showed selective states, more promise for trend short and range short, but no reliable net trading edge. No threshold adjustments. The user reports December feature-cache namespace used only for 2025, Jan–April and Jan–October, and does not recall exploring 2026. Cache identity is not evidence of which historical market data was viewed. Older catalog had Jan–Mar 2026 requests, none intersecting:

**2026-04-01 00:00 UTC inclusive to 2026-07-01 00:00 UTC exclusive.**

This is the first proposed chronological pass-forward test, not final untouched holdout and not proof no deleted/external prior runs existed. Before reading prices, recheck current run catalog (IDs/status/requested start and end only, no performance); stop on any overlapping requested interval or invalid interval starting in window. Invalid earlier intervals explicitly reported, not assumed precise. The frozen 2025 evidence and file hashes are recorded in protocol.json. Preserve later data as separately reserved final validation; do not inspect later outcomes here. Extend history later only if needed.

## Operator procedure
Extract at repository root; only adds maintenance/phase19d32 (new directory). If already exists, review before extracting.

    cd ~/apps/trading-platform
    unzip /path/to/tradetower_phase19d32_frozen_pass_forward.zip
    cd maintenance/phase19d32
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    docker compose ps backtest-engine
    curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool

Wait for existing backtests to finish; no cancellation required. Process isolation does not isolate shared disk/CPU/RAM. Default script uses advisory idle check; do not submit a job until finished. No engine rebuild, migration, feature-cache read/write, full backtest, strategy changes, new cache namespace or dependency installation. Existing engine container and range-aware loader via separate Python process with PostgreSQL default_transaction_read_only=on and 10s statement timeout. Both classifier source files and the protocol are streamed over stdin, not installed in service source. Classifier source hash is checked in the container. No data beyond end of validation window is read.

    bash ../../maintenance/phase19d32/run_staging.sh "$PWD/phase19d32_results.zip"
    unzip -t phase19d32_results.zip
    unzip -p phase19d32_results.zip summary.md

Send **phase19d32_results.zip** unchanged (report.json, summary.md, manifest with checksums). If error, send first stderr message and do not weaken data/provenance checks. No accepted partial results. Output path must not exist. The study reads ~158k raw 15m candles and ~11k 4h candles; actual staging runtime not measured. No expensive feature rebuild. The package contains no test artifacts or synthetic result files.

## Frozen classifier and clock
Exact byte-identical D3.1 study module frozen_local.py (SHA256 recorded in results manifest; b3968c8a...); exact byte-identical D2 macro module frozen_macro.py (53826449...). The standalone original main functions are NOT called; only frozen classification/loader/outcome/group-stat functions imported. 32 fully completed 15m bars + predecessor; same 14-bar ATR, efficiency, displacement, half-window structure, fixed bounds, range widths/touches/edge classification, no extra gates. No production change. D2 classify at each completed 4h boundary from previous 7-day BTC/alt breadth, with BTC 30-day context comparator (complete BTC warmup mandatory in this window). Use latest completed 4h context as purely descriptive partition, not live macro gate. Same dataset #1 and same 18 symbols as D3.1, no TAO/HYPE added. Read only required prior warmup plus Q2 window.

Primary grid UTC 00/06/12/18 every day Apr 1 through Jun 30 00:00 inclusive, common 6/12/24h forward targets all inside window. 361 timestamps × 18 = 6,498 rows; full 15m state timeline 157,248 classifications; 546 four-hour contexts. Target entry reference is latest completed 15m close. D3.1 frozen OHLC validation and D2 frozen 4h grid verification fail on missing/duplicate/invalid data. For every asset, require 15m close == 4h close at 4h boundaries from Apr 1 through Jul 1 inclusive (547 per asset, 9,846 checks); same precision as prior archive anchors. Fingerprint raw bounded data consumed per asset. This is cross-timeframe consistency, not independent price confirmation from archived trades. No original archive run in this period and no legacy label reconstruction or entry attribution. Data validity counts and all rows/clock checks recorded.

## Evaluation (preregistered before Q2 candle outcomes)
Primary 6h and fixed 12h,24h sensitivity, no picking horizon after viewing. Side-specific distributions, signed percent and ATR mean, median, hit fraction, favorable/adverse excursions, range close/extreme containment, outcome efficiency, edge events, state reasons, coverage, episode durations, transitions, month/asset and descriptive macro partitions. Compare same simple reference and new classifier using frozen D3.1 summaries and weekly-resampled confirmation increments. 2025 development summaries included in protocol; not an independent comparison or evidence of causality. Keep 6h primary negative/failure even when sensitivity positive. No stop, target fill, trading fees, funding, spread, orders, live action or PnL. ATR units are not trade R; midpoint hit is not trade win rate.

### Same-time peers
At each sampled symbol-time, compare its own signed price return to mean return of all 17 OTHER reference assets at identical timestamp and horizon, same sign (positive for uptrend, negative for downtrend). For both candidate and simple reference compute absolute directional mean ATR units, percent, mean same-time peer percent and paired difference in percentage points. Report unconditional same-side average separately (not exposure-matched). Compare whether short result is mainly correlated market timing versus incremental asset selection. No assumed alpha: simple market peer basket not a simulated strategy.

### Prespecified range geometry comparison
Keep original D3.1 frozen boundaries and events: starting close in outer 20% of width, midpoint first vs strict bound break on same edge; same-bar hit and break ambiguous; ambiguous/unresolved are non-successes. Compare lower and upper separately. Retain frozen width floor (>=3 ATR, >=0.72% price) for both groups; range candidate versus all other eligible nonrange samples except unavailable. Compute exact distance from relevant bound divided by width (not inferred from rounded values). Stratify:
- Location: [0,.05), [.05,.10), [.10,.15), [.15,.20] of width.
- Width: [3,4.5), [4.5,6), [6,infinity) ATR.

For each edge and each geometry cell report sample n, successes, rate, weeks, median width ATR, width percent and location. Cell supports comparison if >=1 confirmed range and >=5 other observations; unweighted cell-level difference success fraction range minus other, standardized to range-candidate distribution using range n weights across supported cells. Report exact coverage (= supported range count / all range edge count), number of matched range weeks and controls; unsupported cells never assigned zero or imputed. Coverage review thresholds: at least 30 range-edge observations, >=80% supported range coverage and >=8 matched weeks. These are **minimum descriptive review criteria**, not trade or production gates. Matching controls just these geometry dimensions (not exchange costs, matching ticker/month/volatility/width percent), and does not prove causal effect. No tuning bins after viewing. 12/24h same cohorts.

### Weekly descriptive uncertainty
Keep original D3.1 weekly_intervals (seed 190301). Additionally sample 2000 UTC ISO week clusters (seed 190320); all symbols/times within a cluster included together. Estimate absolute candidate/reference signed ATR, percent, paired peer increment, and standardized range difference. Fixed original supported cells; if a replicate lacks either group, omit that cell and recompute supported coverage. Include replicate only when >=80% coverage; report valid count/fraction and require >=90% valid draws for interval review. Report median replicate coverage. No confidence guarantee/p-values; cross-week dependence, 13–14 week clusters, 12/24h overlap, sparse counts. Report insufficient evidence, not forced positive/negative decision.

## Review after result
- Reconcile protocol hashes, sample counts and provenance; check state coverage and durations.
- Trend: assess primary sign-specific direction score, intervals, simple reference increment, peer increment and dispersion. Do not require all signs to pass. A positive mean dominated by correlated peer moves is not demonstrated asset-selection edge.
- Range: assess upper/lower distinction, midpoint/containment, raw and geometry-adjusted increment, coverage and sparse support. Positive unadjusted differences alone not evidence of after-cost profitability.
- If 91 days sparse, keep unvalidated and reserve later as-of data; no threshold tweaks on pass-forward. After viewing, this window becomes reviewed for subsequent development. No universal local classifier activation. Use results to plan D4 entry benchmark; keep trend long/short and range long/short independent and avoid adding unvalidated countertrend rules. D4.0 common entry harness, D4.1–3 independent strategy hypotheses, D5 macro interaction only for viable strategies, D6 shared portfolio, D7 untouched holdout, Phase20 forward paper/replay, live/Blofin delayed. Phase18L timeout/stale exits remain removed.

Local verification: actual 2025 archive checksums and module identity, compilation, shell syntax, synthetic complete quarter execution and ZIP/hash export, date-overlap guard, missing geometry support, supported weekly resampling and source tamper rejection. Actual Q2 data/market outcomes still pending; no staging or repository writes were performed.
