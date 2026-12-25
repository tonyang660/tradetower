# TradeTower Phase 19E.3.5 — isolated Range Short reconstruction
25 December 2026. Research-only patch. No live deployment, production evaluator changes, schema migration, artifact refit, data/cache cleanup, or order simulator change. Based on current GitHub default-branch files checked against the previous package; the guarded installer checks source hashes before writing.

## Research handoff

Phase 19E.3.4 inspected 157,680 hourly symbol observations from 2025. Range Short sweep/reclaim (Run 111) executed 109 positions: gross +$35.41, fees $93.11, net -$57.70, PF 0.949, -0.006R expectancy. Gross directional returns after all 156 original proposals averaged +0.155% at 6h, +0.845% at 24h and +1.854% at 72h. Many stopped positions recovered later, but median worst observed post-exit close across stopped positions was -4.58 initial R: not justification to widen stops or extend holding blindly. Matched no-sweep upper-range observations also produced favorable returns; the incremental sweep edge was not established.

### Proposal replay results (before staging reruns)

The supplied preflight.json and replay_preflight.py record the actual proposal-only replay on the existing run111_sweepreclaim.zip compact archive (19 verified manifest members, 8,760 hourly closes, 18 symbols). Independent audit functions recomputed candidate geometry. No cost, fill, equity or actual trade result is predicted.

| Variant | Original proposals retained | Additional proposals | Total expected |
| --- | ---: | ---: | ---: |
| A — sweep_reclaim | 156 | 0 | 156 |
| B — sweep_retest_short (archive optional) | 0 immediate; 2 delayed | 0 | 2 |
| C — sweep_or_edge_short | 156 | 47 | 203 |

B's 156 seeds resolved as 58 context-invalid, 54 seed-high-invalidated, 34 without an appropriate retest rejection, 6 without room to TP1, 2 already through the midpoint and 2 eligible. Waiting exactly one hour is simply too sparse in this historical sample. Do not spend another full annual run on B unless researching a future independent question. Kept as optional opt-in with strict audit, not a candidate for promotion. This departure from the initially proposed A/B comparison is based on feasibility, not on selectively screening P&L.

C addresses the prior finding that no-sweep upper-range observations had comparable forward movement. It retains every original sweep entry and adds only a simple complementary entry at the same range edge. Of 894 no-sweep observations closing in the upper quartile, 659 did not have a bearish close, 188 lacked first-target room and 47 qualified (spread over ten months). This is proposal coverage, not a trading edge or a reliable sample for deployment.

## Rules, no hidden timing or execution changes

A: existing hourly failed-auction sweep/reclaim and midpoint-target rule, precisely unchanged. The isolated sleeve gate is `v2_sleeve=range_short`. Trend, Range Long and breakout positions cannot enter. Classifier still evaluates the entire symbol universe.

B (parked): every original eligible Range Short proposal creates a unique per-symbol setup at its completed hourly close; no order yet. At exactly the following completed hourly close, require valid routed sideways model context, a retest high at or above frozen resistance but strictly below the original sweep high, bearish close inside original outer quartile. Reject if seed high invalidated or frozen midpoint already touched. Freeze original planned stop, support/resistance, ATR and midpoint, recompute the 2/3, 5/6, 1.0 target fractions from the retest entry, require 0.75–3 frozen ATR risk and >=1R to TP1; otherwise reject. No fallback, no multi-hour search. Clock gap/context loss invalidates. Independent seed and resolution IDs handle coincident new seed, repeated evaluation, and end-of-window censoring. Absent data fails closed. Five-minute cycles never consume a setup between hourly closes.

C (recommended): use the *unchanged* A router. Only if the original router returned V21_RANGE_NO_BOUNDARY_SWEEP (its original valid geometry and two-sided balance tests already passed, neither boundary breached), add a Range Short proposal when the completed hourly candle closes bearish inside the upper 25% of the frozen pre-trigger range. No second candle confirmation. Stop = resistance + 0.25 prior ATR1h with the same minimum 0.75 ATR distance; reject above 3 prior ATR or if TP1 <1R. Same original midpoint and target fractions 2/3, 5/6, 1.0 of distance to midpoint, 50/30/20 position exits. Pure, causal use of completed bar and existing range geometry. It is an upper-range bearish rejection (not a boundary sweep, not necessarily a touch of exact resistance). Keep original subtype and additional subtype distinguished in logs/position records; never silently fall back to another family. No indicator/model changes, parameter grids, rule chosen on new hypothetical P&L, or risk-weight optimization.

All modes preserve model contract files `model.py`, `core.py`, original `range_reversion.py`, runtime version 0.2.0, feature and allocator clocks, 5m evaluation/data + logical 1m execution, limit entries, guardian, risk, costs, repricing and lifecycle. Existing default `legacy` and original experimental `sweep_reclaim` unchanged. Both new options only allowed with isolated Range Short, hourly entry and fixed trend management; client and server validate, settings persisted. B/C are research options only, not production or new default. No retraining or cache warmup due to this patch.

## Installation (repository root; no active run)

Unzip bundle outside repo to ~/phase19e35_bundle. From ~/apps/trading-platform:

```bash
python3 ~/phase19e35_bundle/maintenance/phase19e35/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e35_bundle/maintenance/phase19e35/verify.sh
```

If STOP, report exact message; do not bypass hash guards. Installer is idempotent, no automatic commit/push. New files are untracked until you commit them; use git status to inspect. Verify visually Range strategy selector has original entries plus sparse retest and sweep + upper-edge experimental options and invalid combination warnings. Old runs/history unaffected.

## Recommended annual comparison

Run A (isolated original Range Short) then C (same A + no-sweep upper-edge). No B annual run needed based on the above feasibility result. Run one job at a time.

```bash
# From infra/staging after install:
bash ~/phase19e35_bundle/maintenance/phase19e35/start_comparison.sh 2025-baseline
# Wait until completed, then:
bash ~/phase19e35_bundle/maintenance/phase19e35/start_comparison.sh 2025-edge
```

Exact payloads are based on actual Run 111 persisted configuration, with isolated sleeve, explicit fixed trend management, and strict 2025 candle-open window (2025-01-01 00:00 UTC to 2025-12-31 23:55 UTC inclusive); 105,120 five-minute cycles, the final 2025 candle closes at 2026-01-01 00:00 UTC. This corrects the inclusive extra 2026 candle in Run 111; both new runs have identical coverage. Model SHA 4acc23d07dcba09072840defdbacf7bf3d8a915e0424482c6778cc43c5d9447d; same 18 symbols, dataset 1, starting simulated $2k, same 1% risk ceiling, maker 2/taker 6 bps, entry/exit slippage 3 bps, original risk/guardian/order config. A and C differ exclusively in `v21_range_mode`. Do not run B unless explicitly desired (`2025-retest-optional`). No need to rerun Run 111 itself: a mixed portfolio is not interchangeable with an isolated sleeve because of exposure/availability/equity feedback.

## Exports

Export original completed ZIPs via the Backtest page. On your computer copy the new compactor from maintenance/phase19e35; keep original downloads. Name original downloads E35-A.zip and E35-C.zip. If uploading individually is preferred, the compactor also accepts one original export at a time.

```bash
python3 tradetower_compact_phase19e35.py E35-A.zip --out phase19e35_A_research.zip
python3 tradetower_compact_phase19e35.py E35-C.zip --out phase19e35_C_research.zip
```

Or both in one (A first, required for direct setup comparison):
```bash
python3 tradetower_compact_phase19e35.py E35-A.zip E35-C.zip --out phase19e35_AC_research.zip
```

New compactor retains prior ledger and whole-position R, fee, MFE/MAE, model and window audits. Independently verifies recorded no-sweep upper-edge trigger/geometry/outcome, exactly linked position plans, and B arm/resolve linkage/expiry. Joint export compares reference plan equality, fixed model and price digest across hourly logs, incremental candidate subtype and actual linked positions, no zero-return imputation for unfilled trades. Original archive hashes verified. For this specific experiment, prior replay suggests 156 A proposals and 203 C proposals (47 additional) — investigate differences, rather than assuming they will match. We expect no missing or modified A plans in C; risk gates and actual fills can change because of new position occupancy and equity paths. Empty or small candidate sample is evidence about coverage, not success. Send compact exports even if audit indicates REVIEW.

## Acceptance and roadmap

Development evaluation (not validation): correct whole-window counts, exact config except range mode, identical model/price/clock and common proposal plans; no non-Range Short fills; ledger and range geometry audits pass. Compare A/C net expectancy in initial R, gross P&L vs fees, position PF and max drawdown, closed count and quarter stability. Assess added subtype's expectancy and whether it removes profitable common opportunities via capital/exposure conflicts. Pair only genuinely shared setup IDs and report both-filled counts. Do not promote merely because P&L improves, trade count increases or drawdown falls. 2025 already explored; even a positive result must be independently validated. Model training years 2021–23, model validation 2024; hold 2026 untouched until hypotheses/config frozen.

- 19E.3.4 completed (annual diagnosis).
- 19E.3.5 Range Short reconstruction: code/preflight complete; A/C isolated annual execution pending. B archived as insufficient coverage.
- 19E.3.5 next: evaluate isolated short results; one separate Trend Long entry reconstruction using established 4h trend context and a new structural trigger, rather than changing portfolio parameters or abandoning all trend-following. Trend Short comparator; Range Long and breakout/reversal remain exploratory.
- 19E.4 independent sleeve acceptance and conflict-free portfolio; 19E.5 frozen multi-window cost/robustness and held-out validation. No live/shadow/Blofin/account linkage until edge and robustness verified.

## Local verification scope

Current GitHub source checked; compiled all changed Python; real archived hourly replay checked all 19 manifest members and independently audited all 47 new edge plans and both retest plans; synthetic completed-bar scenarios checked retest invalidation, expiry, per-hour adapter idempotency, non-hour skip, original plan unchanged, invalid cross-mode configurations, positive and corrupted geometry, compactor synthetic complete A/B/C archives with reconciled no-fill ledgers, model/price parity, comparison, guarded install/idempotency/dependency refusal, shell syntax. Test fixtures not packaged. No staging run, dashboard build, actual order replay, or real fill of C performed locally. No positive P&L claim.
