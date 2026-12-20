# TradeTower Phase 19D.4.1 — Trend Long reconstruction

Status: frozen development hypothesis, not a proven strategy. Predecessor: 19D.4.0 HF1 (common event accounting and canonical-candle audit). No changes to production strategy, database schema, order handling, dashboard, persistent feature cache or historical Parquet files. No new services, dependencies, rebuilds or container restarts. This is a standalone research experiment delivered under maintenance/phase19d41.

## Why this hypothesis

D4.0 showed all six timing controls lost after costs. Long even lost before friction, and the roughly 0.31R cost of the standard ATR bracket dwarfed the small gross movements. A later breakout reduced losses mainly by not entering some setups. D3's overly rigid classifier did not generalize in the previously reviewed 2026 Q2 study. Neither filter is proven; no "uncertain = sideways" fallback.

External research is useful as motivation, not as evidence of an intraday crypto edge:

- Moskowitz, Ooi & Pedersen, Time Series Momentum (2012), Journal of Financial Economics, DOI 10.1016/j.jfineco.2011.11.003: evidence across futures, mostly far longer horizons than ours.
- Wen et al., Intraday return predictability in the cryptocurrency markets: Momentum, reversal, or both? (2022), DOI 10.1016/j.najef.2022.101733: heterogeneous intraday effects.
- Svogun & Bazan-Palomino, Technical analysis in cryptocurrency markets: Do transaction costs and bubbles matter? (2022), DOI 10.1016/j.intfin.2022.101601.
- Deprez & Frömmel, Bitcoin technical-rule selection study (2024), DOI 10.1016/j.iref.2024.05.003: motivation for avoiding post-hoc selection.

No outside data required by this implementation. Crypto-only context, independent trend definition, entry and exit rules, portfolio risk are separate layers. Phase D4 studies strategy behavior first, rather than conditioning every entry on previously unvalidated D2/D3 labels.

## Locked protocol

- Dataset #1, all 18 previously inventoried assets, 2025-01-01 to 2026-01-01 UTC (exclusive end). Full 2025 is **development**, not holdout, including Jan–Mar and previously examined 2025 periods. 2026 not used. Existing adapter version and RO Postgres connection verified.
- 12h canonical 5m warmup. Validate complete 5m and native 15m grids/positive OHLC; derive canonical 15m from triples, 1h from four derived 15m. Compare O/H/L/C with native 15m and 4h closes, using unchanged HF1 tolerance. 4h context requires 30d BTC and 7d all-symbol warmup. Native 4h is read independently and verified at closing boundaries.
- Missing or invalid 5m/15m, or a native close discrepancy, blocks all event outputs and produces audit-only ZIP. Invalid/missing 4h context or unexpected failure aborts without a result ZIP; preserve stderr and investigate. Any O/H/L-only disagreement is reported as provisional, not silently accepted; do not edit data or loosen matching. If replay input changes after the audit, abort.
- At each closed 15m candle, detect a close above the previous eight 15m highs, on the rising edge of the condition. Count suppressed formations inside a 3h per-symbol cooldown; cooldown starts at formation, independent of subsequent entry or exit. Same opportunity universe for every arm.
- Before impulse candle opens, classify last eight fully closed UTC 1h bars. Compare first four to last four: rising maxima, rising minima, positive close-to-close movement, efficiency ratio at least 0.35. All must hold for uptrend. Symmetric downtrend; ER below 0.35 = chop; otherwise transition. No claim that chop is a tradeable range. Efficiency = absolute net close movement divided by sum of absolute successive movements. Freeze label at formation. Old D3 and D2 macro label for attribution only. No macro filter now.
- Freeze impulse high H, lowest low L of eight preceding 15m bars, and 14-period simple true-range average on 15m (same D3 ATR arithmetic). Next 24 completed 5m bars (2h): wait for first close in retracement band [H-2/3(H-L), H-1/3(H-L)]. Invalidate if price touches L, closes below the band, or extends beyond H; invalidation precedes acceptance. Preserve all observed lows from formation through pullback. Stop = lowest such low - 0.1 setup ATR; target = H. The strategy tests return to the former impulse high, not forecast of a new extension.
- For resume/confirmation arm, within next 12 completed 5m bars (1h), first close above preceding three completed 5m highs AND above pullback close. Before decision, invalidate if a bar touches frozen stop or target. Random control uses deterministic hash of seed, symbol, formation timestamp for delay 1–12 bars from pullback close; same invalidation. Decisions that already occurred are never revoked by later bars. No re-entry, no moving brackets, no future-defined swing/pivot.
- Structural arms require positive finite stop < reference < target, at least 1.5 gross planned R, and approximate unchanged-price roundtrip base friction <=0.25R. Check at closed decision and next 5m open; no entry if rejected, without retrospectively looking at next bar extremes. Same-price friction estimate = 2*(fee+slip)*reference/(reference-stop); base fee 6 bps and slip 3 bps per side imply minimum risk distance 0.72% at reference. Actual executed cost uses observed exit/mark. This is a hypothesis with an explicit structural cost budget, not arbitrary wider stops.
- Fill at following candle open with adverse slippage. Nominal R is entry reference minus frozen stop (baseline uses fixed distance). Structural target and stop remain unchanged. Conservative same-bar stop-first, adverse opening stop gaps, no favorable target-gap improvement. All exits taker-style. Base 6+3 bps, stress 6+6 bps, frictionless 0+0 each side. Report fees and slippage separately.
- At 24h from formation (not entry), unresolved positions are **right-censored** with a hypothetical liquidation mark, not an implemented timeout/stale exit. Last study day is reserved as observation tail; no actual exits invented. Entry expiry is only a pre-entry cancellation.
- Arms:
  - impulse_immediate — simple reference: next open after formation, 1 ATR stop distance, 1.5R target, no gate, no pullback. Different exit geometry, not pure timing ablation.
  - pullback_immediate — next open after pullback, frozen structure and geometry.
  - pullback_random — deterministic delay after pullback, same bracket/geometry.
  - reclaim_all — continuation trigger without prior-uptrend requirement.
  - trend_reclaim — **primary**; exactly reclaim_all in pre-qualified uptrend, no fill otherwise. Tests incremental regime filter.
- Report all-opportunity net marked R with no-fill zero, closed-only net R and PF/win, actual risk, MFE/MAE, gaps, stops, targets, censor counts, ambiguity, cost. Group by month, quarter, symbol, previous hourly state, older D3 local label and macro. Compare the primary arm against three controls within the same **pre-qualified** cohort as well as matched differences across all formations. Weekly UTC cluster resampling, 2,000 fixed-seed draws, descriptive only. No cross-year optimization or claims of significance; inspect concentration and cumulative selection bias.
- No shared capital, trading-risk sizing, fees beyond assumption, funding, margin, liquidity, exchange fills, portfolio correlation or drawdown analysis. Overlapping independent events are not a portfolio. D4.0 fixed-clock controls are contextual, not same universe.

## Run on staging

Wait until the current full backtest finishes. The separate read-only process has its own Python interpreter, but shares VM CPU, memory and disk I/O. The idle check is a snapshot, not a service lock; do not start a backtest during this benchmark. No feature-cache reads/writes, no historical rebuild; the December namespace is unaffected. A cold production feature-cache run is NOT required.

From the repo root, extract only the new directory (no existing files overwritten):

    cd ~/apps/trading-platform
    unzip -n /path/to/tradetower_phase19d41_trend_long_reconstruction.zip
    cd maintenance/phase19d41
    sha256sum -c SHA256SUMS
    cd ../../infra/staging

Check idle state and disk space if desired:

    curl -fsS http://127.0.0.1:8114/backtests/runtime | python3 -m json.tool
    df -h .

Run:

    bash ../../maintenance/phase19d41/run_staging.sh "$PWD/phase19d41_results.zip"

Progress for each symbol goes to stderr; JSON is captured in a temporary file on staging host, then reconciled before an atomic ZIP is published. No clobber of an existing result. If error, send stderr and do not change the protocol. Audit-only blocked results are expected if source validation fails; send the same ZIP. Runtime depends on hardware and year-long historical reads. Expect longer than the Q1 D4.0 benchmark, but this does not compute the expensive full production feature stack.

Verify:

    unzip -t phase19d41_results.zip
    unzip -p phase19d41_results.zip summary.md

Send phase19d41_results.zip compressed. No full backtest export needed. It has:
- manifest.json (read-only confirmation, source fingerprints, coverage and integrity, counts, result member hashes);
- protocol.json, audit.json, summary.md;
- on successful or provisional replay: summary.json with grouped and paired metrics; opportunities.json and events.json columnar ledgers (column names above rows).
- pack_report independently reconciles all detail identities, clocks, structural gates, ledger costs, status counts, aggregate/paired means; this catches accounting/package mismatches, not proof of strategy or historical exchange truth.

## Research decision after results

Prefer a positive net marked and closed expectancy; test stress friction, adequate independent weeks, broad asset/month/quarter support, censoring, and whether the qualifier/reclaim actually contribute against matched references, rather than only making losses smaller through skipping. A sparse strategy with insufficient evidence is not admitted. Even positive development results only warrant frozen pass-forward evaluation; reject or diagnose weak results, do not optimize on the future validation data. Preserve truly unseen data after freezing. No live or paper execution changes here.

Next: D4.2 independent Trend Short (not merely an inverted long), D4.3 Range Long/Short, D5 macro interactions for viable sleeves, D6 shared portfolio risk and realistic execution, D7 genuinely unseen holdout, Phase20 production/backtest parity and forward paper. Blofin/shadow/live/account linkage deferred until the research gates pass.
