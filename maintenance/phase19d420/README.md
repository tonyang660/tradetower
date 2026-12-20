# TradeTower Phase 19D.4.2.0 — Independent Trend Short opportunity screen

## Decision record (2026-12-20)

D4.1C validated the engineering and the directional measurement harness, not a viable Trend Long continuation strategy. The predeclared primary 12h net was +0.00850%, stress -0.05156%; excluding ZEC left -0.09940%. The 24h secondary mark was +0.16778%, ex-ZEC -0.07218%; trim top 1% likewise negative. At user's instruction Trend Long continuation is **on indefinite research hold**; D4.1D execution reconstruction is not scheduled. Keep previous studies, no deletion or production changes. A post-hoc early recovery cohort had +0.61386% mean 12h net and +0.35261% median, but weak market-relative evidence. Preserve as independent transition/recovery hypothesis for later D4.4, not proven mean reversion to a moving average. No live/shadow/exchange linkage until a viable portfolio is tested. Operator reports 2025 December cache warming complete; no assertion of 2026 coverage.

## Scope / comparability

Read-only 2025 development, dataset #1, all same 18 assets, UTC exclusive end 2026-01-01. No selection based on prior symbol outcomes, no 2026 test. Same whole-universe 5m canonical, derived/native 15m and native 4h close audit and frozen 8h hourly structure + D2 macro context. Any grid/invalid series/close mismatch blocks; O/H/L-only discrepancy stays provisional (27 observed previously). For strict comparison, preserve and fingerprint **all 39,330 D4.1C fixed samples (excluding sample ID), 157,320 fixed path records (symbol, time, raw path), 8,740 fixed panel rows (2,185 clocks × 4 horizons)** from the accepted archive. Source hashes, audited OHLC fingerprints and actual replay of the above must match before results are emitted. Prior long formation/stabilize/reclaim/random signals are NOT used as short setup signals. Frozen old code is imported only for shared causal classifier, path, grid and resampling helpers. Long-oriented rank/maturity columns retained as provenance for exact fixed replay only.

## Experiment 1: persistent downside (predeclared fixed representative)

Fixed clock every 4h from Jan 1 00:00 to Dec 31 00:00 inclusive (2,185 × 18 = 39,330 raw observations). The current hourly state uses only the latest 8 completed 1h candles, lower highs/lower lows, negative direction, efficiency >=0.35, no forced sideways. Two completed consecutive 12h subperiods from native 4h closes. Downside persistent = both returns strictly negative; no required magnitude or fitting. Relative weakness = lowest six of the 18 trailing 24h returns (tie-break alphabetical), negative 24h return and negative excess vs equal-weight leave-one-out peer return. Relative weakness is optional evidence, **not mandatory** in the primary.

Predeclared nested cohorts:
- all (unrestricted short-price reference)
- current downtrend
- current downtrend + persistent downside (primary)
- current downtrend + relative weakness
- current downtrend + persistent downside + relative weakness

Compare each to no-trade zero, and descriptive fixed-clock same-time/nonselected assets and same-symbol/week controls. See whether additional persistence or weakness actually contributes. Also break current downtrend into persistent/emerging/weakening/nonnegative trailing context descriptively.

## Experiment 2: failed relief rally (independent structural hypothesis)

Each asset, scan every completed hour from Jan 1 02:00 to Dec 31 00:00.
At decision clock t:
1. Freeze PRIOR local downtrend classification at t−2h (completed 8h, causal) and negative trailing 24h price return at that prior time's last closed 4h.
2. Relief attempt = candle opening t−2h and closing t−1h closes above its own open and previous hour's close. Not a minimum bounce-size filter.
3. At t, the next completed hour has closed. Mark "failed_rebound" if its close is strictly below the relief candle's low. Otherwise mark "not_failed". Current hourly state and market weakness recorded for context; no additional filter needed.
4. Measure price paths from next 5m open at t. Never require future breaches or use a later wick to relabel this decision. Include ALL eligible rebound attempts, successful rejection or not. Each overlapping hour is a separate descriptive observation, no re-entry/trade rules.

Separate cohorts all attempts, failed_rebound (primary for this separate population), not_failed, failed_rebound+relative weakness. Compare failed vs nonfailed without selecting eventual profit; report own-symbol/week net contrast where nonfailed attempts exist (retrospective, not causal, not necessarily same clock). The fixed and rebound populations may share clocks, remain separate, no pooled inference. Complete scan funnel per symbol retains counts of evaluated hours, prior context failures, no relief, eligible, failed/not failed. Not a mirror of prior long breakout/reclaim or an actual short entry.

## Shared horizon, controls and costs

12h is predeclared primary horizon for both populations; 3/6/24h secondary. Require full 24h observation for every included sample; no forced-time position exit. Reference next open, terminal last fully closed 5m close. Short gross % = 100*(reference-terminal)/reference (linear quote-denominated per unit, **not** inverse price ratio). Explicit adverse slip both sides (sell below reference, cover above terminal), fees on actual modeled fill prices. Base 6bps fee+3bps slip per side; stress 6+6. Additionally stress+carry subtracts hypothetical adverse 5bps per started 8h on reference notional; this is a fixed sensitivity, **not actual funding rates/schedule or always-paid carry**. No borrow, margin, liquidation, leverage, capital sizing, exchange/API or funding data used. No real fills, trade expectancy in R, PF or portfolio drawdown. Do not interpret as profitability of position exits.

Downward excursion short MFE = 100*(1−low/reference); adverse excursion short MAE = 100*(high/reference−1). Symmetric ±1% path diagnostic: down first favorable; up first adverse; both touched in same 5m bar without open crossing = ambiguous; opening gap precedes extremes. No actual stop/target or timeout.

At every distinct sample timestamp, 18-asset synchronized forward market panel for each horizon. Subject short gross minus mean short gross of other 17 assets. Not risk-adjusted alpha, not a tradable hedge. Same-symbol same-ISO-week fixed-grid matched comparison excludes identical time (retrospective potentially future and overlapping, never deployable). Fixed 12h primary vs nonprimary cross-sectional match at same clock where both exist. All-opportunity policy comparisons: unselected = zero; sum selected hypothetical net divided by original opportunity count, not portfolio return. Rebound failed/nonfailed comparisons not causal because selection depends on already observed rejection and benchmark clocks differ. Do not claim an edge merely from a less negative outcome.

12h and secondary 24h 2000 seed-fixed week-cluster resamples (descriptive, not independent significance), primary absolute and relative results, per-opportunity policy contrasts; median, positive fraction, barrier ordering, range of quarterly, symbol and D2 macro labels; remove top 1% selected outcomes; **leave every symbol out in turn** to diagnose concentration, no post-hoc blacklist. Macro not a mandatory gate. Price paths and common shocks overlap heavily, so effective sample size not number of paths.

## Preliminary fixed-only cross-check (not a new staging run)

After freezing the protocol above, the accepted D4.1C fixed raw path archive itself permits independent sign-correct short marks (does not include the newly defined hourly relief-rally population). The 12h preview shows:
- unrestricted 39,330: -0.17796% base net
- downtrend 7,995: -0.04166%
- downtrend persistent 3,419: -0.21605%, peer +0.00811 pp; net weekly interval [-0.61352,+0.20009]%
- downtrend weak 2,994: -0.06022%
- downtrend persistent weak 1,852: -0.15175%
The primary 24h preview is -0.24514% base net; 12h top 1% removal -0.35950%. This is a previous-archive arithmetic check on reused data, not fresh validation; do not alter predeclared thresholds in response. Independent failed-rebound population requires staging and remains unknown.

## Run on staging

No service changes, rebuild, restart, migration, feature-cache access or old run deletion. Existing range-aware historical adapter; PostgreSQL read-only session verified. Separate process but shared CPU, RAM and storage; wait for active backtest to finish and do not launch another. Idle check is snapshot only. Keep existing cache as-is.

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d420_short_opportunity.zip
    cd maintenance/phase19d420
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    bash ../../maintenance/phase19d420/run_staging.sh "$PWD/phase19d420_results.zip"

Expected fixed count 39,330, fixed raw paths 157,320; relief-rally attempt counts and selected subset unknown until replay. One symbol raw history at a time; compact per-symbol open/close arrays for synchronized panels; compact columnar result, runtime/memory/file size not guaranteed. Stderr progress, stdout captured then host verifies and packages. New output filename required. If data changed, audit-only blocked report where possible; if uncaught error send stderr, don't disable checks.

    unzip -t phase19d420_results.zip
    unzip -p phase19d420_results.zip summary.md

Send compressed phase19d420_results.zip directly (including blocked report if returned). No extra compression script or full backtest export.

Members: manifest.json (runtime, full scan counts, member SHA/source/reference integrity), audit.json, protocol.json, summary.md; when successful summary.json, samples.json, paths.json, market_panel.json. Verifier reconciles all fixed sample/price/panel fingerprints, raw source audit, fixed coverage, scan funnel/sample consistency, rebound OHLC evidence and clock logic, short sign/cost/extra carry arithmetic, ranks and context, barrier invariants, panel subject parity and all aggregate/interval values. It does not independently read raw history on host to derive every eligible rebound attempt or verify each intrabar event; staging scan reads audited source. No automatic activation.

## Research disposition / next decision

Only promising and economically interpretable direction beyond simpler controls, positive base/stress expectancy, meaningful downside path opportunity, adequate independent time/asset breadth, robust concentration sensitivity and realistic costs justify structural bracket research. No PF/DD until actual event/portfolio modeling. If weak, do not tune thresholds; record and consider different market behavior. Trend Long continuation on indefinite hold. D4.2.0 current short screen; D4.2.1+ short execution research conditional; D4.3 true Range Long/Short distinct from chop; D4.4 independent transitions/recovery (mean reversion vs synchronized rebound/structural reversal, not necessarily returns to MA); D5 macro interactions for viable sleeves; D6 chronological portfolio allocation, exposure, execution/DD; D7 genuine unseen holdout; Phase20 production parity and forward paper; Blofin, shadow, account linkage and live deferred. No deployment or automated investment decision.
