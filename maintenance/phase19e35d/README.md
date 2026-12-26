# TradeTower — Phase 19E.3.5C-HF1 and 19E.3.5D
2026-12-25. Isolated Trend Long. No deployment/live decisions.

## Purpose and scope

Run 119 (2025 expansion variant): 201 closed positions, +$174.31 net (+8.7156%), whole-position PF 1.07831, mean net R 0.05239, full-resolution max DD 18.1562%. Run 118 channel reference: 299 positions, +$15.24, PF 1.0045, DD 17.2438%. Run 119 passed proposal and market/model parity. However the 2025 sample has been repeatedly examined, so no further entry tuning before cross-period comparisons. User's research targets: at least ~1.25 standalone position PF in intended regime, stronger 1.6–2.2, 1.5+ portfolio PF, positive after-cost expectancy and acceptable drawdown. Targets, not guaranteed/industry-standard or live admission criteria.

33 original candidates had unavailable RMS on Jan 3–4, 2025. Current local feed preloads and seeds only 72 candles per timeframe. V2.1 requires 169 valid completed native hourly closes for its 24h vs preceding 144h RMS comparison; snapshot cap 250 is sufficient. This patch changes only local_feed.py: V2.1 native 1h warmup from 72 to 169 in BOTH range read and bootstrap slice, UTC-align the hourly read for non-hour starts. Unaffected: V1, V2.0, other timeframe prehistory, 5m warmup readiness, simulation dates/cycles, frozen core/model artifact, allocator, trigger, threshold 1.0, exits, fees, risk, production services and dashboard. No schema changes, no new cache namespace/retraining. True missing/gapped/invalid hourly bars still fail closed. Loading historic context is not executing pre-start cycles, nor warming classifier state prior to the chosen test start.

## Install once (staging1)

Extract outside repository, e.g. ~/phase19e35d_bundle. Stop if active job exists; do not rebuild a running backtest.

```bash
cd ~/apps/trading-platform/infra/staging
curl -fsS http://localhost:8114/backtests/runtime | python3 -c 'import json,sys;p=json.load(sys.stdin);assert p.get("ok") and not p.get("db_error") and not p.get("active_job"),p;print("Engine idle")'
cd ~/apps/trading-platform
python3 ~/phase19e35d_bundle/maintenance/phase19e35d/apply.py
git diff --stat
cd infra/staging
docker compose up -d --build --no-deps backtest-engine
```

If STOP, send error and do not bypass the guard. Only backtest-engine needs rebuild; no DB migration or dashboard build. Guarded against verified current GitHub files/dependencies.

One quick native read-only probe (no backtest, no export):

```bash
docker compose exec -T backtest-engine python - \
  < ~/phase19e35d_bundle/maintenance/phase19e35d/verify_warmup.py
```

Checks actual BTC seed (169 hourly/72 other timeframe, fully closed before first cycle), confirms V1 stays 72 hourly, reads bounded hourly native data for exactly 33 previously unknown timestamp/symbol pairs. Returns passing/contracting/unavailable counts and remaining gap keys. Conditional expected new 2025 proposal count = 661 + newly passing; not a prediction of resulting fills or P&L. If actual gaps remain, keep fail-closed behavior. Paste the final JSON lines, not parquet debug output.

## Four frozen comparison runs

Run one case at a time. The helper uses exact persisted Run119 config from verified research archive, modifies only UTC start/end and entry mode; validates and checks dataset metadata boundaries including prehistory and max_cycles. All 18 symbols, dataset 1, $2,000 simulated capital, 1% risk, 2/6 bps maker/taker fees, 3 bps slippage, hourly entries over 5m decision cycles, fixed 50/30/20 targets, frozen model SHA. Previously inspected 2024 model-validation and 2026 H1 broader research are cross-period transfer checks, not pristine holdouts. Preserve an actually untouched period for later. Do not change parameters after seeing one pair.

| Case | Start UTC | Inclusive last 5m open UTC | Expected cycles | Entry |
|---|---|---|---:|---|
| 2024-channel | 2024-01-01 00:00 | 2024-12-31 23:55 | 105408 | channel |
| 2024-expansion | same | same | 105408 | expansion |
| 2026-channel | 2026-01-01 00:00 | 2026-06-30 23:55 | 52128 | channel |
| 2026-expansion | same | same | 52128 | expansion |

Archive coverage BTC/ETH through 2026-06-30 23:55 5m / 23:45 15m / 23:00 1h / 20:00 4h, so stop before July. The helper checks live metadata before start; cannot prove all internal candle gaps absent. Run from staging shell; no full exports. Without --start, validate/print only.

```bash
cd ~/apps/trading-platform/infra/staging
P=~/phase19e35d_bundle/maintenance/phase19e35d

python3 "$P/start_run.py" 2024-channel
python3 "$P/start_run.py" 2024-channel --start

# WAIT for completion before each next submission; note run IDs.
python3 "$P/start_run.py" 2024-expansion --start
python3 "$P/start_run.py" 2026-channel --start
python3 "$P/start_run.py" 2026-expansion --start
```

Do not run all commands as one uninterrupted batch; the script refuses busy engine and does not queue or retry. No retry after uncertain response; inspect /backtests/runtime. The two optional 2025 presets keep exact prior inclusive Jan1 2026 00:00 open (105121 cycles). If desired, rerun 2025-expansion after the history probe to establish corrected annual reference (changed early allocation may change later trades). To minimize work, do the four transfer runs first and only rerun 2025 if needed for continued development. 2025-channel is available if exact corrected pair is wanted. Old Run 119 remains the historical reference, not a post-hotfix result.

## Report essentials only

No need for download ZIP, compactor, or Monte Carlo recalculation. From staging after completion use actual integer run IDs, e.g.:
```bash
python3 "$P/collect_metrics.py" 120 121 122 123
```
The IDs are examples; replace with actual completed run IDs. Extractor prints one small JSON line/run using read-only summary, paged positions (100 each), and two bounded equity endpoint requests. It checks exact persisted frozen case, closed position sleeve/state/entry mode, expansion passed gate, ledger/equity reconciliation and expected count/endpoints. It computes after-cost PF from whole positions, net/gross/fees, position win rate, R expectancy, full 5m max DD, quarterly PnL grouped by decision dates. Leg-level PF from dashboard is NOT the criterion. Null PF means no losing positions, not a claim of infinity; no closed trades is not evidence of edge. Output includes r_samples and position count to assess evidence. Does not examine every bar, reconstruct allocation, compute model digests or rerun Monte Carlo. It does not infer hotfix deployment from a run's config (old 118/119 match the 2025 presets too). Send JSON lines or provide the same metrics manually along with windows/modes and run IDs.

Review both pairs together: net P&L, whole-position PF (1.25+ aspirational floor, 1.6+ strong), mean net R, DD and activity; relative advantage and absolute viability. No retune after viewing first pair; no shadow/live before independent evidence. Note simulation's recorded net P&L does not include a new historical funding adjustment. No recommendation to invest.

Local checks: fetched current relevant repository; verified source guard apply/idempotency/refusal, compiled Python, exercised synthetic native loader at hour-aligned and unaligned starts, verified 169 seed and identical older V1/non-hourly rows, tested metadata last-candle boundaries and truncated coverage rejection, mocked paged API with archived 119 position facts (reproduced 1.07831 PF and .05239 R). Actual native data inspection, container rebuild and comparison runs not yet performed on staging. No test package, no backup, no git commit/push.
