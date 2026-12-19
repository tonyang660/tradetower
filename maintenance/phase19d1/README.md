# TradeTower Phase 19D.1 — objective entry and direction benchmarks
**2026-12-19 (Toronto) · source inspected at main 80348997d2206ff440113db367693d1003a983f7 (HF2).**

## Objective
Determine whether the baseline's complicated signal process improves on chance, simple directional momentum, or market bias. This first deliverable deliberately isolates signal/entry quality before testing management. It is an offline matched event study, **not another portfolio simulation**, not a new strategy, and not a change to paper trading. The existing raw candles are loaded through the backtest-engine's range-aware local dataset adapter. No service rebuild, dependency change, DB migration, backtest creation, feature-cache write, or production configuration change.

## Preregistered reference
Run #96 (C1): Jan 1 through April 1 2025 UTC, dataset #1, 18 assets, $2,000 starting capital, 1% target risk per trade. This period has already been examined and is development data only. The supplied reference extracts all 240 approved/filled position-entry decisions, matches them exactly to the archived ENTRY_ORDER_SUBMITTED logs (symbol, side, cycle index, signal timestamp), and reconciles closed-position net P&L to $202.81746553. All 30 compact archive checksums passed. The archive records no unfilled submissions for C1. The reference also contains all 1,039 sampled close maps (18 symbols × 1,039 = 18,702 price checks) and every signal-time close; these must match the local candles before a report is emitted. The report records SHA-256 of the actual OHLC range used per asset, not proof that unarchived original raw candle bytes are identical.

Do not pool C2/C3/C4 as independent observations; the paths overlap. C1 is the primary reference. One C1 entry is expected to fall outside the shared 12-hour horizon. No future dates are used to extend the sample. Do not alter horizons, cost assumptions, matching tolerance, seed or reference after observing results. Any later variant is a new logged experiment.

## Run from staging
Copy this ZIP to the staging server. Extract into the repository root (the package only adds maintenance/phase19d1; no existing service files are overwritten). If a directory already exists, inspect it before extracting.

    cd ~/apps/trading-platform
    unzip /path/to/tradetower_phase19d1_objective_benchmarks.zip
    cd maintenance/phase19d1
    sha256sum -c SHA256SUMS
    cd ../../infra/staging
    git rev-parse HEAD
    docker compose ps backtest-engine
    curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool

Wait until no backtest is running. Do not submit a new run while the benchmark reads the dataset. The script checks runtime availability and uses a separate read-only Postgres connection to look up existing asset paths; the main engine is not restarted. It processes one symbol at a time, reading only the quarter plus 12 hours of warmup; no feature calculation cache or full replay is needed. Actual duration depends on storage and hardware and is not measured here.

    bash ../../maintenance/phase19d1/run_staging.sh "$PWD/phase19d1_C1_results.zip"

Progress goes to stderr, the printed Markdown summary to stdout, and the returned ZIP contains report.json, summary.md, and a checksum manifest. If the benchmark fails, inspect the first error (no partial report is accepted). Do not relax price or gap checks. Existing output is not overwritten; supply a new name if rerunning.

    unzip -t phase19d1_C1_results.zip
    unzip -p phase19d1_C1_results.zip summary.md

Send us **phase19d1_C1_results.zip** as-is. No separate compression script is needed.

## Fixed experiment design
Entry reference is the open of the 5m bar beginning at the decision timestamp, immediately after the previous candle closes. Exit is the open of the exact bar at t+6h (primary) or t+12h (sensitivity). Use the same events for both horizons. Prices used for direction and volatility come solely from candles completed by the entry timestamp. The entire OHLC grid must be present, finite, positive and internally valid, including warmup. No data interpolation.

All arms at a signal share the same notional, derived from a standardized $20 risk unit (= 1% of initial capital) / (3 × trailing 15m ATR proxy / signal close); cap at $30k (= 15 × starting capital). ATR proxy is the mean true range of 14 fully closed UTC 15m bars aggregated from the 5m data, not the exact production ATR algorithm or actual stop. Use actual notional in each control, not compounding. Each paired matched random time keeps that **same notional** and holding period and has trailing 3-ATR percent within 0.8–1.25× the signal. Report estimated signal and matched risk on every event. The quantity is sized from reference entry open, not the executed fill. Event R = net dollar outcome / $20, not actual ledger R. Returns can exceed ±1R. This controls reference-price notional, cost assumptions and event duration; it does not match aggregate overlapping portfolio exposure, guard rejections, or production risk sizing.

| Control | Question |
|---|---|
| signal | How does the archived C1 side perform with common fixed holding time? |
| same_time_coin | At the same times/symbols, does the actual side beat a fair coin? |
| same_time_long / short | Does the selected side add value beyond unconditional directional exposure, at the selected times? |
| same_time_momentum | Does the classifier beat a simple sign of trailing 4h price return? |
| matched_time_same_side | With the same symbol/side/exposure, does C1 improve on random timing? |
| matched_time_coin | Does the full chosen time+side beat a matched random-time coin? |
| matched_time_momentum | Does C1 improve on a simple past-only trend comparator with matched random timing? |
| matched_time_long / short | What is the directional bias of comparable random-time opportunities? |

Matched-time pool: same symbol, UTC calendar month and six-hour UTC session; 12-hour horizon stays in test period; distance from own C1 signal at least 12 hours; 0.8–1.25 trailing volatility ratio; minimum 50 slots. Random choices are uniform with replacement within each event's pool. All matched controls share each draw; 1000 seeded paths (seed 190401 plus position ID); same random-time draws for both horizons. Exact pool averages rather than Monte Carlo noise determine reported mean R. Coin arms use independent fair directions; ties in 4h return use long to keep event counts fixed. Fixed nominal exposure duration is exactly matched between arms, but random-time volatility is matched by tolerance rather than identical. Matching on the already observed month and C1 side count is retrospective, not a strategy suitable for prospective trading. No real exchange orders.

Costs: primary all arms 6 bps taker entry and exit, 3 bps adverse slippage per side, zero spread, from the C1 assumptions. Same fees and slippage in every control. Next-open pricing is not a hypothetical guaranteed maker fill. Also report frictionless, 2/6 bps maker/taker sensitivity (same 3 bps slippage), and doubled slippage (6 bps per side, same taker fees). Funding, actual bid/ask and liquidation are not modeled.

## How we will interpret the result (before seeing it)
- Require at least 90% shared matched event coverage for primary review; if not, check why, don't optimize matching to make the result look good. Check all 18,702 price anchors and 240 recorded decision closes before using the report. Expect at least one end-of-window exclusion.
- Inspect 6h first; 12h is sensitivity, not a second opportunity to choose a winner. Report monthly, regime, side and symbol dispersion and pair differences.
- Compare signal with same_time_coin, same_time_momentum, and matched_time_same_side separately. They test different hypotheses (direction, simple rule, and timing conditional on side). A profitable signal against the random-time coin might merely be macro exposure; compare directional controls.
- Inspect weekly paired block resampling (2.5%/97.5% descriptive range) and event-level Monte Carlo distributions. Shared asset moves, overlapping holding periods, and overlapping candidate pools violate independent observations. Do not treat the fraction of random paths >= signal as a formal p-value. 13 weeks cannot establish stable edge.
- Net positive R and better performance than simple controls across both horizons/market subperiods and cost stress are nonbinding research signals, not final portfolio acceptance. Failure to beat controls does not prove stop/target management has no contribution.
- No Sharpe, drawdown, or compounded portfolio return is computed from these overlapping event sums. Actual C1 metrics are reference context only. If needed after the diagnostic, perform a **separate** full-engine replay of prespecified benchmark strategies with identical execution, partial TP, adaptive stops, regime-change management, risk/Guardian policy and portfolio limits. That is not implemented by this no-runtime-change deliverable. Do not call 19D.1 evidence accepted until the raw-data benchmark completes and these limitations are reviewed.

## Future reference windows
A C1-style completed baseline compact ZIP with all submitted entries filled can be processed with:

    python3 prepare_reference.py /path/to/compact.zip --run-id 96 --out new_reference.json

It verifies compact hashes and joins unique submissions to positions. The wrapper pins today's C1; use the benchmark.py CLI with a separately approved reference for subsequent windows. Do not recycle a tuned period as unseen validation. The current script deliberately rejects a baseline with unfilled entries so a future experiment must explicitly extend the sampling contract rather than silently conditioning on winners/fills.

## Verification already performed locally
- Retrieved and inspected relevant strategy, registry, normalization, trade-level and dataset loader sources at HF2 revision above.
- Reconciled the actual archived 240 C1 submitted entries, positions, and net P&L; sample price anchors embedded from uploaded archive. The 12 entries coinciding with logged sampled cycles had exact close agreement.
- Python syntax/compilation and wrapper shell syntax passed.
- Deterministic synthetic 5m benchmark twice on the same data produced identical reports; paired coin identities, signal versus fixed-side identity, adverse fee sign, and fail-closed bad price/gap checks passed.
- Raw staging historical parquet files are not available in the working workspace; benchmark results and exact dataset parity are not yet exercised. No server actions were performed here.

## Roadmap checkpoint
DP0–DP3 accepted; HF1/HF2 operationally confirmed. Phase 19A/B complete. Phase 19C completed diagnostics C1–C4, with the following matched-quarter reference:

| Run | Net return | Max DD | Position PF | Mean R |
|---|---:|---:|---:|---:|
| C1 (#96) baseline | +10.14% | 14.41% | 1.079 | +0.048 |
| C2 (#97) no default sideways | -10.54% | 19.95% | 0.869 | -0.073 |
| C3 (#99) long only | -6.05% | 16.12% | 0.899 | -0.046 |
| C4 (#100) short only | +7.50% | 12.77% | 1.093 | +0.056 |

All 25,921 cycles match; C1 max_cycles 40k vs C2–C4 35k neither bound; 17/18 assets declined between first and last sampled timestamps. C4's gain concentrated in February. Long trend entries weak in all relevant runs; range longs positive in C1/C3. C1 default-sideways group was profitable; removing all ambiguous assignments is not automatically beneficial. Conflicting trend/range structure labels and roughly 50% directional agreement warrant an independent regime assessment. August full-year baseline #91 lost 52.78%; no validated strategy portfolio yet.

19D.1: implementation delivered, staging evidence pending. Next 19D.2 independent macro context; 19D.3 confirmed trend/range/chop/transition local regime; 19D.4 separate strategy reconstruction. Keep logic simple and freeze risk/position management during comparisons. Phase 20 forward validation only after credible held-out evidence; Phase 21 advanced quant optional; infrastructure/shadow Blofin account API and live stages remain deferred. Maintain chronology of development vs walk-forward vs truly unseen holdout. 2025 has already been examined.
