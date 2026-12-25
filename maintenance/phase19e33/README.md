# TradeTower Phase 19E.3.3 — trend TP1 management and 2025 baseline

Research only. Based on the current GitHub source (all six E3.2 file hashes matched the preceding package). No changes to the production evaluator, strategy engine, guardian, paper execution, DB schema, historical data, cache, classifier fit, or registry identifiers.

## Research record

Run 110, Q1 2025, is the frozen reference: 18 symbols, dataset 1, $2,000 starting simulation equity, all sleeves, BTC alignment, compression disabled, hourly entries, sweep/reclaim range sleeve, fixed original stops, 5m cycle/decision/execution-data cadence, logical 1m order lifecycle. Classifier artifact SHA:
`4acc23d07dcba09072840defdbacf7bf3d8a915e0424482c6778cc43c5d9447d`.
Net $31.2375, 149 closed positions, position PF 1.0201, expectancy +0.02184R, DD 17.5482%. It is not a validated edge. Q1 is a repeatedly explored development period.

Trend long: 34 positions, -$97.60, PF 0.754; 18 reached TP1 and 7 of those lost net. Trend short: 51 positions, +$143.16, PF 1.381; 35 reached TP1 and 17 of those lost net. This supports a hypothesis about management, not proof that tightening improves expectancy. The new policy may cut off eventual TP2/TP3 winners.

## One new parameter

- `v21_trend_management=fixed` (default): identical exit behavior to Run 110; no scoped amendment.
- `v21_trend_management=tp1_half_risk`: only V2.1 positions with entry sleeve trend_long / trend_short and an actual TP1 fill. Tighten the existing primary stop to halfway between actual fill price and original repriced stop, covering the remaining size. TP1 closes 50%, TP2 30%, TP3 20%, unchanged. No change after TP2. Never loosen, add exposure, or create a new SL2. Reuse the existing stop-limit repricing and fallback. No same-cycle new-stop evaluation; pre-existing stop precedence and bar-level execution ambiguity remain. This requires hourly entry; no additional 5m signal confirmation. Range/breakout and all global adaptive/SL2 settings remain as in Run 110. Decisions in those sleeves are unchanged, but realized fills/sizing/results can differ through equity, risk and position availability.
- Example long 100 / original SL 90 / TP1 110: after fill at TP1, move stop to 95 for remaining half. Gross position P&L if that stop executes at its stated level is +0.25R, not guaranteed net profit; gap/reprice/fees remain.
- Short 100 / SL 110 / TP1 90: move stop to 105.
- Audit original-risk denominator in exit legs (scoped positions only); record explicit lifecycle event after TP1_FILLED, order amendment metadata and log; no database migration.

## Install (repository root, no active backtest)

```bash
python3 ~/phase19e33_bundle/maintenance/phase19e33/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e33_bundle/maintenance/phase19e33/verify.sh
```

If the guarded installer reports STOP, provide the output; do not bypass it. It verifies every fetched dependency and changed source before writing. No automatic commit/push or server changes.

## Run sequence

1. **E3.3-C1**: compare Q1 management candidate directly against existing Run 110. No need to rerun Q1 baseline if exact configuration/model match. Start asynchronously from staging:
   ```bash
   bash ~/phase19e33_bundle/maintenance/phase19e33/start_comparison.sh q1-experiment
   ```
2. **E3.3-B2025**: full-year Run 110 fixed-stop baseline. Keep it frozen even if the Q1 candidate wins. Run after C1 is completed; alternatively run it first if desired. 2025-01-01 00:00 UTC to 2025-12-31 23:55 UTC **inclusive candle-open boundary**, last candle closes January 1 2026 00:00 UTC, 105,120 five-minute cycles. Max cycles 110,000, not the old 30,000. No 2026 open candle consumed. Only dates and max_cycles differ from Run 110 apart from the explicit default field. 
   ```bash
   bash ~/phase19e33_bundle/maintenance/phase19e33/start_comparison.sh 2025-baseline
   ```
3. **E3.3-C2025**: exact same full 2025 window with experimental trend management, only if C1 and integrity checks justify it (or explicitly desired).
   ```bash
   bash ~/phase19e33_bundle/maintenance/phase19e33/start_comparison.sh 2025-experiment
   ```
4. Optional reproduction of Run 110 Q1, not required under normal conditions: argument `q1-baseline`.

Run jobs one at a time. Confirm available staging disk capacity before annual runs (including PostgreSQL volume and historical data); annual cycles are ~4x Run 110, logs and database writes scale with activity. Do not delete cache or completed history. Full-year export may take longer and use more disk. Validate completion/coverage, not UI progress alone. The end-of-backtest forced settlement remains enabled as in Run 110.

## Compact results

Export each complete run in dashboard, retain original ZIP locally, name the downloads E33-C1.zip and E33-B2025.zip, etc. Run the included standard-library compactor on your computer. For each run, separately:

```bash
python3 tradetower_compact_phase19e33.py E33-C1.zip --out phase19e33_C1_research.zip
python3 tradetower_compact_phase19e33.py E33-B2025.zip --out phase19e33_B2025_research.zip
# Only if annual candidate run:
python3 tradetower_compact_phase19e33.py E33-C2025.zip --out phase19e33_C2025_research.zip
```

Send compact ZIPs as each is ready. Source archive all-member checksums, position/exit-leg ledger, model and range audit retained. New trend audit checks each expected position after TP1: same fill timestamp and later lifecycle sequence, existing stop ID, TP1 order link, remaining quantity, correct half-risk geometry and original risk denominator, and agreement with completion/log/order data; the fixed baseline must have zero updates. Unexercised experimental policy is REVIEW. Coverage audit expects complete 5m close clock, hourly symbol coverage, final settlement equity row. This checks the requested window and recorded artifacts, not actual underlying candle integrity.

## Evaluation

- Isolate the impact of one change: unchanged entry proposals and classifier distribution, actual positions may differ because of portfolio interactions.
- Compare position PF, net expectancy in original R, drawdown, TP1-hit-but-net-loss, TP2/TP3 completion, execution costs, stop-limit market fallback, holding time and monthly/quarterly stability by direction. A higher win rate alone is insufficient.
- Do not select on net P&L alone. Preserve the fixed reference and measure if tightening sacrifices large winners. No auto-promotion.
- Full 2025 baseline is a development reference, not OOS (2025 has been repeatedly investigated); 2026 remains a reserved validation segment, subject to data coverage and prior exposure. Do not tune based on it.

## Roadmap

19E.3.2: completed, Run 110 fixed reference, positive nearly breakeven; 19E.3.3: pending staging results. Then trend entry refinement if management is insufficient; 19E.3.4 breakout/reversal; 19E.4 individual sleeve validity, portfolio conflict and allocation; 19E.5 frozen multi-window robustness and genuinely held-out validation with costs. Separate live/shadow/Blofin track remains deferred. Annual baseline is now required before further portfolio validation; annual candidate comparison uses identical dates/constraints.

## Verification performed during packaging

Local Python compile; 60 combinations of side, sleeve, fill state and TP role, legacy equivalence for V1/V2, no-op fixed mode and never-loosen guard; payload configuration diff and settings/persistence checks; actual partial-leg persistence function exercised against a fake DB cursor; positive and corrupted long/short lifecycle audit fixtures; old run 110 fixed audit; guarded apply refusal and repeat application. Bash syntax. No staging DB, historical data replay, real annual run, or dashboard build/visual verification performed locally; user performs the deployment and real validation.
