# TradeTower Phase 19D.4.1B — Structural Trend Long reconstruction

Read-only development study. D4.1 has one executable primary trade from 22,502 formations; that is insufficient evidence, not proof against Trend Long. D4.1B changes the setup lifecycle and target hypothesis, not the cost or reward gates. No production or exchange logic, DB migrations, cache or dashboard changes.

## Fixed cohort and exact predecessor comparison

Dataset #1, all 18 assets, 2025-01-01 through 2026-01-01 UTC exclusive. All 2025 is development (including months already examined). The new study uses exactly the D4.1 formation algorithm, 3h formation cooldown, 12h warmup, the pre-impulse 8h hourly trend qualifier, D3/D2 descriptive labels, and 24h observation boundary. D4.1's 22,502 formation IDs and entire primary event ledger are fingerprinted from the accepted operator ZIP; hashes of every canonical 5m, derived 15m, native 15m and 4h macro series are embedded in protocol.json. The report fails closed if any input or replay digest differs. This is strict comparability, not a claim historical exchange truth is certified.

Before evaluation the unchanged HF1 audit validates the entire universe. Grid/invalid OHLC/close disagreement blocks results; O/H/L-only disagreement remains provisional. Previously there were 27 disagreements across two timestamps (Jan 29 and Aug 29 2025). If data was legitimately corrected, return the blocked report for review and re-freezing; do not disable the check. If 4h source is missing/invalid, the inherited loader may instead abort, with stderr.

## New lifecycle (causal, closed-candle decisions)

1. Same 15m rising-edge close above the previous eight completed 15m highs. Freeze prior low L of those eight bars and ATR; same previous hourly classification. Record all prior completed 1h highs for target resistance. No change to D3/D2 or qualifier thresholds, and no assumption the qualifier is proven.
2. Develop the impulse. For up to the original 24 subsequent completed 5m bars, update H to any observed higher high. Higher highs do not invalidate the pattern. At the first close retracing 1/3 to 2/3 of H-L, freeze H; close deeper than 2/3 or a touch of L cancels. A bar can extend H and close in the band: both are known at close. No assumptions about intrabar ordering of its low.
3. Stabilization: within the following 12 completed 5m bars (one hour), track lows including the first pullback bar. Allow further lows until actual origin touch, the pullback close retraces deeper than 2/3, or a retest of H. Require two successive higher closes after the first band-touch close and latest low >= preceding low. Freeze observed minimum low through the stabilization candle. Stop = that trough minus 0.1 * formation ATR; this is a tested structural hypothesis, not an asserted optimal stop. Compared with V1, it no longer freezes the first pullback wick. No arbitrary stop widening.
4. At stabilization, fix retest target H and a separate measured-leg continuation target trough+(H-L). Cap the latter at the nearest known high strictly between H and projected target among the eight **pre-formation** hourly highs. No other order-book/range resistance modeled; no proof of the projection's attainability. All targets/stops fixed from observed structure, not dollars or optimized R. The projection is an independent hypothesis, not automatically considered superior.
5. Earliest entry decision is stabilization close; later reclaim is the first subsequent close above previous three completed 5m highs AND first pullback close within 12 bars after stabilization. Random delay is fixed using hash(seed,symbol,setup) uniformly 1–12 subsequent bars. Before each later decision, cancel if price touches frozen stop or retest H (even for projection). This keeps timing contrasts consistent. Same-bar stop/retest invalidation wins over a new decision. An already decided signal is never modified by later candles. No re-entry.
6. Same original bracket gate at signal close and next 5m open: gross reward >=1.5R, estimated unchanged-price base roundtrip friction <=0.25R, stop<reference<target. Reject if the open fails. Same 6+3bps base fee/slip each side, 6+6bps stress, zero friction diagnostic. No entry rules tuned to outcome. Realized modeled costs use actual prices; gap and ambiguity handling unchanged.
7. Same 24h-from-formation observation boundary. Right-censor open events with hypothetical marks, don't implement timeouts or stale exits. After last full observed formation day, no new formations. Neither pending expiry nor diagnostic horizons are real exits.

## Controlled comparisons

Every arm yields one row per original opportunity; no-fill=0 in all-opportunity marked R. Separate net closed expectancy and PF; no-fill results cannot masquerade as trade expectancy.

| Arm | Test |
|---|---|
| v1_trend_reclaim | Exact V1 primary reconstructed; must fingerprint-match previous result |
| stabilize_retest | Earlier stabilization; H target |
| reclaim_retest | Later confirmation; same H target/stop |
| stabilize_projection | Earlier stabilization; measured-leg capped target |
| reclaim_projection | Later confirmation; same measured-leg target/stop |
| random_projection | Preassigned delayed control; identical setup and bracket |
| trend_stabilize_projection | Primary new hypothesis: identical stabilize_projection, only prior hourly uptrend |

The 2x2 target/timing comparisons hold the stabilized structural stop fixed. Timing policies can generate different fills; paired results include all formations, not just joint fills. Gate contribution compares primary to ungated stabilize_projection; qualified-only comparisons compare controls on the same pre-formation uptrend cohort. Seven arms are predeclared, not a search for best result. Do not promote an exploratory winner as validated edge.

Additional forward path diagnostics at 1h, 3h, 6h and 12h after each observed stabilization/reclaim/random decision, including geometry-rejected decisions. Reference next bar open, terminal completed close and full-window excursions. Base net return is a hypothetical costed close mark (not actual trade). MFE/MAE are relative to reference price, not restricted to stop/target, can't prove threshold order. These diagnose directional movement/room vs friction separately from bracket-dependent realized expectancy. Conditional signal subsets are selected by preceding price path, so comparisons are descriptive, not causal estimates.

Report: all-opportunity and filled/closed metrics, net PF, win rate, costs, ambiguity, censor counts, quarters/months/symbols/hourly regime/D2 macro/D3 state, separate both-gate counts (including overlapping failures), prior-uptrend subset, paired weekly cluster resampling (2000 fixed seed draws descriptive only), forward path metrics, exact event records. Max drawdown is intentionally not represented as portfolio equity: overlapping independent per-unit events have no capital sizing, funding, leverage, exposure, portfolio order or live-execution model. Later D6 must establish coherent chronological equity and max DD.

## On staging

Wait for active backtest to finish. Read-only process uses same server CPU/disk/memory; no cache usage/rebuild or restart. Idle endpoint is snapshot only; don't start another backtest concurrently.

From repo root, extract only new directory, no prior files overwritten:

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d41b_structural_trend_long.zip
    cd maintenance/phase19d41b
    sha256sum -c SHA256SUMS
    cd ../../infra/staging

Run:

    bash ../../maintenance/phase19d41b/run_staging.sh "$PWD/phase19d41b_results.zip"

Expected 22,502 opportunities x 7 = 157,514 event records if source and predecessor match. Actual new fills unknown until staging. Additional forward diagnostics and verification may take longer and use more RAM than D4.1; memory/disk use bounded by one symbol's raw history and annual event/diagnostic records. Separate Python process; stderr progress, output captured then independently reconciled and atomically packaged. New output path required.

Verify:

    unzip -t phase19d41b_results.zip
    unzip -p phase19d41b_results.zip summary.md

Send phase19d41b_results.zip as-is, including blocked audit/reference reports, if any. For an uncaught failure send stderr. No extra compression script or UI full run export.

Members: manifest.json (source hashes, runtime, reference parity, audit/replay integrity), protocol.json, audit.json, summary.md; if replay succeeds summary.json, opportunities.json, events.json, diagnostics.json (compact columnar tables). Verifier checks data/source/old event parity, exact opportunity/arm identities, causal clock bounds, structural bracket anchors, geometry gates, execution ledgers, counts, closed expectancy/PF/win rate, paired differences and forward diagnostic arithmetic. Does not independently infer signal events from raw OHLC on host; staging replay needs audited input.

## Research decision

We seek conditional evidence, not profitable backfill by optimization or frequency quotas. Positive net expectancy/PF after base costs, stress robustness, adequate closed observations over independent UTC weeks and diversified assets/periods, meaningful differences vs timing/random/no-trade controls, limited concentration and censoring. A single trade or sparse result stays inconclusive. A merely less negative strategy does not demonstrate positive edge. Even positive development results warrant fresh freeze and pass-forward, not admission. Avoid using 2026 previously inspected periods as a virgin holdout. Record failed hypotheses; cap future iterations by genuinely new economic/structural explanations and preserve unseen data. Portfolio maximum drawdown, cross-strategy interaction and realistic costs in D6; later D7 holdout, Phase20 paper parity/forward testing, Blofin/shadow/live deferred.
