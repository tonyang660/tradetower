# TradeTower Phase 19D.4.3.0 — Range identification and boundary opportunity research

## Decision record (2026-12-20)

Trend Long continuation remains on indefinite hold by user instruction. Trend Short persistent downside and failed relief-rally hypotheses are now also on temporary hold: D4.2.0 primary 12h fixed persistent short net -0.21605%, failed relief -0.12386%, both negative after stress, no single-symbol removal rescues either. Preserve the smaller recovery / bearish resumption observations for independent D4.4 transition research, not a validated edge. User also proposed Breakout Short and Breakout Long; add separate D4.5 research after range and transition. Past user-observed short crash performance is motivation, NOT evidence of prospective capture: a crash identified with hindsight is not an entry signal, and gaps, whipsaws, fees, slippage, and common-market shocks matter. Test breakdowns and upside breakouts independently; distinguish pre-existing consolidation break from sudden market-wide stress; causal trigger, next-open feasibility, false-break/reentry controls, raw market-relative marks and cost stress. This range study records out-of-range classifications but does NOT trade or test breakout entries. Current project remains research-first; no paper/production algorithm or exchange/account/shadow/live changes.

## Scope and fingerprint contract

Dataset #1, all 18 existing Binance perpetual assets, 2025 UTC inclusive start and exclusive 2026-01-01 end. All reused development; not unseen validation. Same full 5m canonical audit, native/derived 15m comparison and 4h close comparison. Canonical source fingerprints and previous D4.1C/D4.2.0 fixed 39,330 samples, 157,320 paths and 8,740 synchronized panel rows must all match exactly. Prior 27 OHL disagreements remain provisional (no close discrepancy); audit fails closed on invalid grid or close mismatch. Read-only historical adapter; no feature-cache warming or writes; user reported 2025 December namespace already warmed but this does not use it. Frozen old trend-oriented columns retained as reference data provenance, not range gates.

## Positive evidence of a structured range: frozen rules, no fitting

At each hourly UTC decision t, **freeze at t−1h** a prior 24h window of completed canonical 15m closing prices. (Warmup remains 12h for prior parity, so initial clocks with insufficient 24h+lag history explicitly marked unavailable, not guessed.) The first 12h (48 closes) define lower=min, upper=max and midpoint=(lower+upper)/2. The following 12h (48 closes) validate the same fixed boundaries; no adaptive widening. The most recently completed hour is excluded from range construction; its last completed 15m close locates the decision within that previously defined range.

A structured-range hypothesis must pass **all** these simple, predeclared criteria:
- Width >=1.5% of midpoint (not an optimized value; aim for room beyond modeled friction). The bands use closing prices, not extreme isolated wicks.
- Absolute difference between first and second half median closes <=25% of frozen width (reject large directional shift).
- At least 44 of the 48 validation closes within original boundaries (~91.7% containment).
- At least two alternating visits to each outer zone over the full 24h window, and at least one visit to each zone in the second half. Outer zones are inside bottom/top 20% of width. Consecutive observations of the same edge count once until visiting the other edge; middle/beyond-edge points do not reset the visit. Not a count of candles touching a zone.
- Current price location: lower, upper, middle, below or above. Midpoint and boundaries are fixed; a close outside is explicitly outside, NOT automatically a range entry or breakout decision.

Classification funnel: insufficient_history, flat, too_narrow, drift, uncontained, unstructured (inadequate two-sided visits), structured. Reasons evaluated in this order; they need not be mutually exclusive as physical market phenomena. Unstructured/uncertain does NOT mean verified chop. Current frozen local 8-completed-hour structure classifier is descriptive; existing low-efficiency chop in wide edge candidates is a parallel baseline, not mandatory. Macro label is descriptive only.

## Two distinct directional experiments

Fixed reference: every 4h UTC clock across all assets (39,330), no filters. For any additional hourly decision not already on fixed grid, retain only near-edge candidates on both sides, whether or not their history qualifies as structured. Full hourly scan counts retained; every eligible sample replayed on host from compact canonical close grid. Boundary population = all lower/upper observations from fixed+extra grid, one observation per symbol/clock (no duplicate counting). No actual orders, positions or exits.

- **Range Long primary:** structured range, decision close inside lower 20% of original width.
- **Range Short primary:** structured range, decision close inside upper 20% of original width.

No confirmation-candle or rejection filter, no direction optimization. Compare separately:
- all respective-side boundary opportunities, including invalid/narrow range geometry;
- width-eligible boundary opportunities (>=1.5%), including unstructured;
- width-eligible near-edge existing hourly chop classifier (may overlap structured; descriptive baseline for low efficiency);
- width-eligible **nonstructured** near-edge opportunities, with same-side symbol/week and exact-clock multi-asset matches where available;
- fixed grid structured range middle, all structured, boundary subset and all observations.
These controls are not matched causal interventions; even similar widths can have different volatility, regime and geometry. Range identity is a hypothesis, not certified market truth. No price pattern selection after future outcomes. All near-edge candidates retained even if next open is no longer in the edge zone; the opening location is reported, not retroactively used to improve selection.

**Primary horizon 6h**, chosen beforehand as intraday range traversal diagnostic (different from D4.1/2 12h continuation scope). 3h, 12h and 24h descriptive; 12h includes secondary robustness. Full 24h observation required. 2025 ends exclusive; no 2026 observations.

## Outcome measurements

Reference open = first 5m open at decision t; terminal = last fully closed 5m close of each horizon. Gross long=100*(terminal/reference−1), gross short=−gross long, explicit adverse two-sided fee/slippage ledger. Base fee 6bps + slip 3bps per side; stress 6+6. Hypothetical extra adverse carry 5bps per started 8h at reference notional on both sides (not historical funding, which can be paid or received). No leverage, borrow, margin, funding series, fill probability, position sizing or equity; no PF, R, execution expectancy or DD.

Frozen price-path diagnostics (not orders): for lower edge, midpoint above and opposite upper boundary; strict breach below lower boundary adverse. For upper edge, midpoint below, opposite lower, strict breach above upper adverse. Touch midpoint/opposite inclusive; crossing adverse strictly beyond edge. First center vs breach, same-bar both ambiguous absent opening-gap precedence. Opposite touch and breach recorded independently even after the other event; not a real position with an exit. At each 5m open, a gap crossing starts the path event before within-bar extrema; observed-by timestamp is that bar close, not exact tick. Center already crossed or adverse gap at first opening may yield an opening touch, not an assumed profitable execution. Report next-open zone and signed distance from open to center/breach (negative if already crossed), event counts/order, full favorable/adverse excursions, raw ±1% price barriers from preceding benchmark. A center touch rate alone is not an edge: distances can be asymmetric and an adverse breach may happen first; requires price and cost evidence, then separate actual execution research.

Same-clock market peers exclude subject; directional equal-weight gross mark difference, not risk-adjusted alpha or actual hedged trade. Same-symbol/week fixed comparison excludes same decision clock; retrospective potentially future and overlap. Same-side weight-eligible nonstructured boundary matched controls at same clock or same symbol/week as available (gross / base net respectively). No causal claims. Per-original-opportunity policy comparison on common population counts nonselected as zero, not portfolio allocation. 2,000 fixed-seed ISO-week cluster resamples, descriptive intervals. 6h and 12h structured edges breakdown: quarter/symbol/macro, reason, every leave-one-symbol-out, top 1% net winner trimming; no asset blacklist, no post-hoc threshold tuning. Long and short kept separate, no pooled "range profitability" claim.

## Running on staging

No engine/database/dashboard changes, no rebuild/restart, no migration/cache operations. A distinct read-only Python process runs in backtest-engine container; same CPU/RAM/disk so wait until engine idle and do not start other runs while it works. Idle check is snapshot not lock. Progress on stderr, stdout captured, host verifies and atomically packages.

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d430_range_opportunity.zip
    cd maintenance/phase19d430
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    bash ../../maintenance/phase19d430/run_staging.sh "$PWD/phase19d430_results.zip"

Fixed sample count and fingerprints must match 39,330 / 157,320 paths; additional hourly boundary observations and selected structured cohorts unknown until replay. Total hourly symbol-clock scan 18×8737=157,266 clocks (all hours from 2025-01-01 00:00 to 2025-12-31 00:00 inclusive). Actual runtime, output size and peak RAM not guaranteed; more observations than prior short study possible. Raw OHLC held one symbol at a time; compact canonical 15m close grid retained for deterministic host replay of entire classification and eligibility; output zip includes compact price paths, not full backtest exports. New output path required. If a legitimate source/replay change blocks, send blocked report for review, don't disable integrity checks; if uncaught exception send stderr.

    unzip -t phase19d430_results.zip
    unzip -p phase19d430_results.zip summary.md

Return phase19d430_results.zip compressed directly. Manifest includes member hashes, runtime, scan counts, frozen reference parity; audit, summary.md, protocol always included when report packaged; successful summary.json, samples.json, paths.json, market_panel.json, close_grid.json. Host independently replays range construction, complete hourly sample set and location/scan counts given the canonical close grid; exact previous fixed samples/paths/panel hashes, terminal-close matches, cost/direction arithmetic, boundary-touch price and timing invariants, ordered/horizon consistency and all summary values. It does not independently retrieve raw parquet on host or reconstruct exact within-5m touches/order, which depend on audited container replay. No automatic activation.

## Research decisions and roadmap

Technical acceptance requires verification; economic evidence requires positive after-cost directional expectancy, adequate breadth/time, path geometry that could support a coherent later execution hypothesis, meaningful difference vs simpler/wide/chop controls and concentration robustness. Weak or small-cell directional outcomes remain exploratory; no "find the best threshold." Neither range side gets automatic admission. D4.3.1+ structural execution experiments conditional, no fixed-time exit added. Trend Long on indefinite hold; Trend Short on temporary hold. D4.4 separate transition/recovery and mean-reversion vs market-wide rebound; D4.5 breakout long/short (including distinct crash/downside impulses and false breaks). Then D5 macro interaction for viable sleeves; D6 coherent chronological portfolio, risk/exposure/execution/DD; D7 genuinely untouched holdout; Phase20 production parity/forward paper, Blofin/shadow/live deferred. Previous 2026 examined periods not virgin holdout.
