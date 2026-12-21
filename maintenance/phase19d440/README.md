# TradeTower Phase 19D.4.4.0 — Transition opportunity and classifier diagnostics

Decision record, 2026-12-20: user confirmed Range Long/Short on hold after D4.3.0. Trend Long indefinite hold, Trend Short temporary hold. No existing strategy admitted. User raised market-classifier-first approach; agreed we should separately validate the state model before moving from conditional opportunity evidence to execution or portfolio construction. D4.4.0 is the planned transition experiment plus a predictive classifier diagnostic, not the final classifier or production rewrite. No trading, position, cache, schema, dashboard or deployment changes.

## Frozen hypotheses
D4.1C observed 472 current hourly uptrend observations with both preceding 12h context returns nonpositive (+.61386% 12h base, +.03961 pp same-clock market excess). D4.2.0 observed 338 current hourly downtrend observations with earlier 12h negative and recent 12h nonnegative (+.35550% 12h base, -.02805 pp peer excess). Both were exploratory splits on reused 2025, not validated signals. Reproduce exactly as legacy_clue (plus symmetric descriptive mirrors). A new nonoverlapping context/impulse rule tests whether general transition behavior survives costs. No parameter fitting.

Dataset 1, all 18 Binance perpetual assets, 2025 UTC, end exclusive, same 4h UTC fixed clocks; 24h full future path eligibility. Exactly 39,330 samples, 157,320 paths, 8,740 synchronized market panel rows, all fixed hashes identical to D4.1C, D4.2.0, D4.3.0. Retain early insufficient-history clocks in reference and legacy evidence; omit only from new models/comparisons (90 early observations given 12h warmup). No 2026 reads. Same audited raw 5m canonical with native 15m reference and native 4h close checks; retain 27 OHL disagreements as provisional, block invalid/close disagreement or any changed reference fingerprint.

At decision time t, all inputs already closed:

    t-28h              t-16h             t-4h      t
     |------12h----------|------12h---------|---4h---|
     context first         context second    impulse

Two context returns independently signed (strict positive/negative, zero = flat/unclassified). A directional impulse requires >=0.5% absolute displacement across four completed hourly increments and price efficiency ER >=0.35 (absolute net movement divided by sum of absolute hourly moves). Otherwise impulse unresolved. No threshold learned from future outcomes, no arbitrary trend-duration filter, no macro trade gate. Existing eight-hour OHLC structure classifier kept as descriptive comparator; it overlaps current impulse window by design, but is not an extra gate.

| Family | First 12h | Second 12h | Qualified 4h impulse |
|---|---|---|---|
| Recovery Long | Negative | Negative | Up |
| Bearish resumption | Negative | Positive | Down |
| Reversal Short | Positive | Positive | Down |
| Bullish resumption | Positive | Negative | Up |

Every eligible fixed observation retained. Compare selected vs context only, same context without confirming impulse, same direction impulse only, same impulse in other contexts, all eligible, and exact legacy clue on full reference. No repeated symbol/time inside a family. Overlapping paths and market shocks are not independent trades. Same-time equal-weight other-asset gross returns and retrospective same-symbol/week controls; match selected vs both same-context nonconfirming and other-context impulse at same clock / symbol-week where present. Descriptive, not causal or hedged trading PnL. No learned ranking or thresholds.
Contemporaneous breadth: proportion of other 17 assets with same sign of previous 4h return. Broad = >=2/3, descriptive stratification only; macro labels from unchanged BTC/breadth policy. Distinguishes broad rebound/shock from local behavior but not an exact statistical factor hedge.

Primary 12h horizon; 3h, 6h, 24h secondary. Next 5m open to fully closed horizon price; gross linear quote-percent long/short, 6bps fee + 3bps slippage per side base, 6+6 stress; hypothetical adverse carry 5bps per started 8h, both directions (not historical funding). MFE/MAE, first symmetric +/-1% price barriers with same-bar ambiguity and opening-gap precedence shared with earlier benchmark. Pre-existing reference at t-16h (middle context close, NOT an optimized moving average): signed distance from next open and whether it is touched while ahead of reference open; not an assumed exit or target, no ordering versus adverse barrier. If reference behind/or at open report separately. No actual orders, timeout, leverage, trade PF or portfolio DD. 2,000 fixed-seed ISO-week clustered resamples of selected 12h net, stress+carry and peer excess and matched differences; splits quarter/symbol/macro/breadth/current hourly state, top 1% highest-return trim and every leave-one-symbol-out (no blacklisting).
Economic gate: positive after cost and stress, directional robustness over time/symbols and improvement over relevant controls; no automatic admission or parameter retuning.

## Classifier-first diagnostic
A correct descriptive classifier (past trend/range/uncertainty) does not necessarily forecast future movement. Assess prospective directional information on same fixed population rather than selecting successful trades then explaining regime. Independent future realized path label for 6h, 12h (primary), 24h: from decision close, sum absolute hourly close increments; require >=1% absolute end displacement AND ER>=0.35 for realized up/down, else unresolved. Operational measuring rule, NOT true regime at decision and not verified range/chop; unresolved fraction depends on horizon and thresholds. Models:
- existing 8h hourly OHLC structure direction (up/down, otherwise unresolved);
- raw prior 4h return sign (simple baseline);
- qualified 4h impulse direction;
- direction only if one of four transition rules matches.
Report common-population realized label distribution, full confusion matrices, directional coverage/precision (unresolved outcomes count as misses), recall, opposite-direction fraction, previous-to-current hourly state transition counts, forward mean return/ER/realized class breakdown for existing state. In-sample descriptions; forecast direction and tradeability separate. No claim of categorical accuracy for all regimes. No threshold tuning even if weak. Later classifier research must distinguish direction/structure, compression/expansion and volatility, macro/breadth context, uncertainty/transition without forcing sideways; calibration and proper future targets with abstention + baselines + pass-forward. A useful description is not enough, and prediction alone is not an executable edge.

## Run on staging
No engine, database, UI or service image changes. Read-only separate Python process, no feature-cache use/warming. Shared CPU/RAM/disk; wait until engine idle and don't start another run during study; idle check is a snapshot, not lock.

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d440_transition_classifier.zip
    cd maintenance/phase19d440
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    bash ../../maintenance/phase19d440/run_staging.sh "$PWD/phase19d440_results.zip"
    unzip -t phase19d440_results.zip
    unzip -p phase19d440_results.zip summary.md

Output must not exist. Python progress on stderr, locally verified atomic ZIP. Send compact phase19d440_results.zip compressed; on block/error send blocked package or stderr, don't bypass gates. Runtime/RAM not guaranteed; fixed samples only, no extra clocks or persistent cache. Host validates complete fixed coverage and reference hashes, canonical close grid, replay of every transition label/feature and future path classification, price/cost arithmetic, panel consistency, path/barrier invariants, summary recomputation. It does not independently re-read raw parquet or reconstruct ordering within a 5m candle.

## Research gate and roadmap
D4.4.0 transition evidence plus classifier diagnosis. User's classifier-first recommendation: if evidence remains weak (or classifiers lack useful discrimination versus simple baselines), propose dedicated classifier reconstruction/validation checkpoint before additional strategy development (working label D4.4.1; not execution patch). Do not proceed blindly into more entry rule combinations. Start from market-path characterization and measurable labels, explicit uncertain/no-trade, macro as context, compare simple interpretable alternatives and evaluate time-separated pass-forward; avoid claiming reused 2025 or already examined 2026 periods as virgin holdout. Use classifiers that demonstrate incremental conditional information, then return to independent sleeves. D4.5 Breakout Long/Short remains separate research family (causal breakdown vs sudden broad stress, upside breaks, false break, entry feasibility/cost; no hindsight crash labels). D5 macro interactions for viable sleeves; D6 chronological portfolio with sizing/risk/exposure/execution/DD; D7 genuinely untouched validation; Phase20 production parity and forward paper; shadow/Blofin/API/account linkage/live deferred. No promotion from development to production.

