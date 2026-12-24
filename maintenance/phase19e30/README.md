# Phase 19E.3.0 — Compression-entry ablation
December 24, 2026. Research only; no production execution changes.

## Hypothesis and control
Run 106 (V2.1 E2-C1, Q1 2025) lost $630.11 net, with 200 closed positions, position-level PF 0.70 and maximum drawdown 41.88%. Compression contributed $500.99 of net loss across 72 positions; 234 eligible compression proposals were observed. This is a development-set failure mode, not proof that all compression breakouts fail. Its removal is a causal portfolio experiment: the remaining trades can differ through changes in exposure, available capital and risk gates. Do not infer the portfolio result by subtracting compression losses from the control.

## Single experimental variable
- Model, fit, source contract, probabilities, allocator and active state transition rules unchanged.
- V2.1 only: `v2_compression_enabled` (strict bool, default true). When false, new entries that would otherwise be eligible while the allocated state is compression receive `V21_COMPRESSION_DISABLED`.
- Classifier still observes compression; no relabel, no fallback sleeve, no forced exit or pending-order cancellation. Both reversal directions retain their breakout sleeves. Existing no-trigger, sleeve and BTC alignment rejection reasons are preserved.
- V2.0, V1, stop/TP, risk, guardian, execution, fees, BTC alignment and model SHA unchanged. No retraining or feature-cache operation.
- Five-minute production target preserved: decision cycle 5m, current V2.1 classifier and entry trigger at completed hourly bars. Logical execution 1m on 5m historical data as before. Phase 19E.3.1 will explore a separately controlled five-minute entry trigger with slower classifier updates, no future-bar access and no duplicate setup entry.

## Install while engine idle
Extract this bundle outside the repo, e.g. ~/phase19e30_bundle. From repository root:
```bash
python3 ~/phase19e30_bundle/maintenance/phase19e30/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine dashboard-web
bash ~/phase19e30_bundle/maintenance/phase19e30/verify.sh
```
The installer checks every target SHA and required unchanged dependency before writing, and is idempotent. If STOP, send the full message rather than overriding the guard. No database migration.

## Run E3.0-C1 once
Still in infra/staging:
```bash
bash ~/phase19e30_bundle/maintenance/phase19e30/start_ablation.sh
```
This validates and submits the exact persisted run-106 config (only new field false), model SHA 4acc23d07dcba09072840defdbacf7bf3d8a915e0424482c6778cc43c5d9447d, dataset 1, 18 symbols, 2025-01-01 to 2025-04-01, $2,000 simulated capital, BTC alignment on, all sleeves, identical risk/cost settings and cycle configuration. No additional control rerun needed. Alternative: UI V2.1, identical run 106 setup, toggle Compression entries enabled off. Prefer the CLI for exact reproducibility. Run only one of these methods. Monitor UI as usual; if submission response is interrupted, check active-job status before resubmitting. 

## Acceptance and reporting
Export complete result ZIP as E3.0-C1.zip, then use the existing V2.1 compactor locally:
```bash
python3 tradetower_compact_v21.py E3.0-C1.zip --out phase19e30_C1_research.zip
```
Send compact archive only. Compare config, SHA, valid hourly observation count and state occupancy with run 106; inspect the active-state funnel for eligible compression suppressions (expect 234 if identical valid decisions). Zero new compression entries expected; no relabeling or reversal suppression. Compare closed-position PF, expectancy in R and dollars, drawdown, costs, turnover, exposure, position counts, and per-family outcomes. Less loss alone does not establish a trading edge. If eligible opportunities differ, examine timestamps and market data before interpreting outcome.

## Roadmap
- 19E.0–19E.2: deterministic portfolio, diagnostics, trained classifier and E2-C1 completed.
- 19E.3.0: isolate compression failure; one paired simulation.
- 19E.3.1: test multi-horizon timing (5m entry evaluation, causal slower state/structure), then targeted sleeve refinement. Do not combine timing and ablation in one test.
- 19E.4: portfolio allocation; risk normalization and any blending only after sleeve evidence.
- 19E.5: freeze model/config; walk-forward, pass-forward, unseen historical/prospective windows, execution realism, cost sensitivity, and robustness. Do not deploy a research-only portfolio.
- Existing backtest and lifecycle infrastructure remain; Blofin linkage, shadow mode, and live work remain deferred.

## Verification
Local checks passed: source hashes, installer idempotence and preflight refusal without writes, exact run-106 config parity, strict boolean validation/persistence, and 56 synthetic routing cases comparing default/explicit true with original code and checking ablation isolation. Tests used mocked classifier inputs and entry triggers, not historical candles or a staging database. Staging build, dashboard visual check, real model SHA validation and paired run are still required. No staging data modified by this package.
