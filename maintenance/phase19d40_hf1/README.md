# TradeTower — 19D.4.0 HF1: canonical candle series and complete data audit
**2026-12-20 Toronto.** Research-only foundation; no change to trading/production algorithms, account state, backtest engine endpoints, caches, Docker services, dashboard or schema. User authorized rebuilding the algorithm/design, but this phase deliberately establishes a validated measurement contract before implementing and selecting strategies. Q2 2026 classification failed to generalize; no compulsory D3.1 regime gate, no blanket D2 macro gate, no automatic unclear=sideways, no inverse signal adopted. Phase 18L timeout/stale exits remain absent.

## HF1 finding and change
The original run stopped on BTCUSDT at 2025-01-29 01:30 UTC (15m candle open): derived (101770.1,101770.1,101422.2,101675.0); native (101627.4,101700.0,101422.2,101675.0). O/H disagreement, L/C agree. This is not a rounding difference. Prior D3 used native 15m, so derived 15m features/ATR are a changed data contract; do not claim exact D3 feature parity. Source hash of prior protocol recorded in new protocol; all frozen costs, cohort, random seeds, clocks, time ranges, triggers and bracket rules unchanged. No benchmark outcomes had been reported before revision. Preserve the original package for reproducibility.

The audit runs before any entry replay, across every symbol even after one invalid local series. Per symbol: native 15m/5m/derived 15m SHA256, candle/field counts, max absolute price and bps differences, mismatch month counts (warmup included), first ten and worst ten 15m mismatches (only examples; counts complete), 4h close mismatch counts/examples. An invalid native 4h series still fails the existing frozen macro validator before local audit; provide stderr. When local audit status is blocked, the ZIP contains no outcome metrics. If only O/H/L differs, use derived setup features and raw 5m execution for all assets (not selective substitution on divergent bars); results tagged provisional pending review. Do not interpret provisional result as algorithm admission. If audit is matched, benchmark is complete, still development only. No edits to parquet files or actual storage; no proof of 5m truth, further data repair may be needed if discrepancies are extensive. Native close mismatches remain a hard gate even if a consistent 5m-only replay would be technically possible.

## What is delivered
- event_engine.py: standalone causal bar/clock validation, cross-timeframe checks, generic next-open event evaluator with absolute stop/target bracket, relative bracket helper, gap and same-bar rules, R ledger, explicit observation censoring. Later strategy generators can reuse this without importing production.
- study.py: fixed development-window timing-control benchmark; both sides on every common setup-clock opportunity, simple immediate/random-delay/closed breakout arms. D3.1 structure and D2 context kept only as descriptive columns.
- Two byte-identical prior classifiers, frozen protocol, read-only container runner, compact ZIP packaging and reconciliation.
- No strategy portfolio, classifier retuning, feature-cache namespace, full production-parity backtest, installation or migration. This package adds only maintenance/phase19d40_hf1, preserving the original phase19d40 directory. It is not a new trade signal, trading recommendation or live activation.

## Deployment and run

Extract at repository root (if directory already exists, inspect it before replacing files):
```bash
cd ~/apps/trading-platform
unzip -n /path/to/tradetower_phase19d40_hf1_canonical_candle_audit.zip
cd maintenance/phase19d40_hf1
sha256sum -c SHA256SUMS
cd ../../infra/staging
docker compose ps backtest-engine
curl -fsS http://localhost:8114/backtests/runtime | python3 -m json.tool
```

Wait for backtest engine to be idle; the process is isolated but shares CPU/disk/memory. Do not start another run during this study. Then:
```bash
bash ../../maintenance/phase19d40_hf1/run_staging.sh "$PWD/phase19d40_hf1_results.zip"
unzip -t phase19d40_hf1_results.zip
unzip -p phase19d40_hf1_results.zip summary.md
```

Send **phase19d40_hf1_results.zip** unchanged. It includes report.json (complete disaggregated event ledger and counts, per-side/arm/partition aggregate results, no raw historical candles), summary.md and manifest.json with result/protocol/source checksums. If an error occurs, send first stderr message (do not weaken integrity checks). The script refuses existing output and publishes a reconciled complete or provisional benchmark report, or an explicit audit-only blocked report (no events). No new container needed. It streams source into an ephemeral Python process using the existing container's range-aware local dataset adapter, read-only PGOPTIONS (10s statement timeout), checks transaction_read_only and adapter version, prevents bytecode writes. The engine idle check is advisory, not a lock. Runtime and RSS recorded; staging runtime unknown. Uses serial, bounded data reads by symbol, not production feature generation. Audits 468,342 5m rows and 156,114 native 15m candles plus 4h context. When eligible, re-reads canonical 5m only and verifies its hash, for bounded serial processing. Existing 2024 warmup required. Current Git adapter inspected on main, blob c978b35f6809d5f50bcf8e7a65f309c0ff1fdebd, version phase18_range_aware_local_historical_dataset_adapter_v2.

## Frozen benchmark protocol
Dataset #1, same 18 D3 assets (protocol.json), 2025-01-01 00:00 to 2025-04-01 00:00 UTC exclusive. Q1 2025 is already thoroughly reviewed; **DEVELOPMENT/CONTRACT ONLY**. This is not validation or a new holdout. No Q2 2026 rerun and no later data read. Prior 8h15m (33 15m candles) and BTC 30d+4h, alt 7d+4h warmup read for as-of context. All 5m/native 15m OHLC grids verified complete, strictly positive and finite. Canonical 15m is formed from every UTC-aligned contiguous triple of 5m bars (first open, max high, min low, last close); the native 15m reference is audited at the original rel_tol=1e-9, abs_tol=1e-12. Every native 4h close is compared with both derived and native 15m closes. Invalid 5m/native 15m series, native 15m close disagreements or 4h close disagreements block benchmark and produce a complete audit-only report; O/H/L-only discrepancies are quantified and benchmark results flagged provisional for review. No dropped candles, no interpolation, tolerance relaxation, substitutions of individual fields, file modifications or repair claims. Raw bounded series and derived 15m fingerprints recorded per asset/timeframe. Cross-timeframe checks not independent external archive verification. Canonical source choice is for research coherence, not proof that 5m is objectively correct. Full 18-asset intersection, not proof of a tradable universe at arbitrary prior dates.

Common 6h anchor grid 00/06/12/18 UTC. Require full 24h diagnostic horizon after anchor. Last anchor 2025-03-31 00:00 UTC; no observed outcomes after April 1 boundary. Expected counts:
| Count | Expected |
|---|---:|
| Anchor times | 357 |
| Common symbol/time anchors | 6,426 |
| Long/short opportunities (both sides) | 12,852 |
| Arm rows (3 per side/opportunity) | 38,556 |
| 4h context states | 540 |
| 5m-to-15m OHLC reconciliations | 156,114 |
| 15m-to-4h close reconciliations | 9,738 |

At each anchor, compute D3.1 feature/classifier from exactly 33 fully completed derived 15m bars (32+predecessor); ATR mean true range 14 bars, frozen. D2 BTC7/breadth7 from most recent *completed* 4h boundary. Context and structure descriptors **do not admit/reject** any control. Both long and short are deliberately evaluated on every anchor. This allows simple side-specific references irrespective of classifier behavior.

### Three comparator arms (not strategy rules)
1. **Immediate:** use the 5m open at setup anchor. Last completed 15m/5m close known at anchor; no high/low/close from candle opening at anchor used for signal. Next-open price approximation rather than a guaranteed same-clock fill.
2. **Random delay:** deterministic hash of seed 190400, symbol and anchor chooses 1–12 future 5m intervals (5–60 minutes), same delay both sides. Predetermined delay independent of outcomes; same setup risk ATR, side, cost, clock neighborhood and censor deadline. Not matching exact realized exposure or volatility.
3. **Breakout control:** in next twelve completed 5m bars, first close strictly above previous three completed bars' high for long or below low for short. Current signal candle excluded from comparison extrema. Enter next bar open at trigger decision timestamp. No trigger = no entry, opportunity score zero. No triggers after 60 min. This is a deliberately simple **timing control**, not the future Trend Long/Short or Range Long/Short strategy. Pre-entry setup expiration is not an open-position timeout. Trigger windows not optimized.

Frozen setup ATR defines nominal stop distance 1 ATR; target 1.5x nominal risk. For these controls only, the synthetic bracket is relative to reference next open; the engine also accepts explicit absolute stop and target for future structural hypotheses. All arms have same initial nominal stop distance (1 setup ATR) for a given opportunity. Future strategy-specific level formation, stop invalidation and target geometry belong to D4.1–3. No state-dependent stop management, TP ladder, score, leverage, compounding or portfolio sizing in D4.0.

### Execution / accounting
- A setup and trigger use fully completed candles only. Decision clock and reference open distinct concepts; next candle open model has zero extra delay and is a simplifying proxy, not live fill certainty. Open price used only for reference execution and control bracket construction, never signal generation.
- Quote outside structural bracket or adverse-slip entry fill beyond bracket rejects modeled entry. Idealized prefill guard (not proof an exchange could avoid the fill). Invalid stop/target and zero ATR reported. No fills for absent triggers.
- Nominal R per unit = absolute reference open minus stop, before costs. No USD position sizing. Entry slip increases price for long/decreases for short; inverse adverse exit slip. Fees charged on executed notionals both sides. Gross R = side*(raw exit-reference)/risk; fee R = fee*(entry fill+exit fill)/risk; slip R from price deltas; net R = gross - fee - slip. Conservative baseline 6 bps taker fees and 3 bps adverse slippage per side (from D1). Frictionless diagnostic and 6 bps fee + 6 bps adverse slip stress. No favorable maker assumptions, funding, tick rounding, spreads separate from slip, size limits, depth, partial fills, latency, exchange liquidation. Real venue costs must later be validated.
- 5m OHLC walk after entry: if opens beyond stop, adverse gap-open price exit; if opens beyond target, target price (no favorable improvement). Otherwise stop/target touch triggers level price; if both within the same bar, primary stop-first and ambiguous flag. Report optimistic target-first net R only as sensitivity. No invented intrabar sequencing. Apply adverse slippage both exits. This deliberately models taker-style even at target.
- A position still open at anchor+24h is **right-censored**, NOT closed by strategy. Report gross/net hypothetical liquidation mark at last full close, using both entry and exit frictions, solely for comparable diagnostic outcomes. No forced timeout/stale exit or horizon chosen after results. No pretend realized profits. Closed-only win rate/PF/mean separate and may be biased by censoring. Shared deadline means triggered arms have shorter observation after entry; accounted as exposure/timing difference.
- MFE/MAE are lower-bound observable excursions (full pre-exit bars, exit bar open and modeled threshold or exit/open price; exclude unknown remaining exit bar extremes), expressed in nominal R. Duration is elapsed to exit-bar close/observation bound, an upper bound for unknown intrabar exit clock, not exact fill time. Gap opens still reported with exit bar and timing flag. Censored rows have no exit bar, dedicated status.
- All-opportunity comparison includes no fill as zero. Filled-only and closed-only metrics are separate. **Marked R is diagnostic, not realized equity or a net trading expectancy claim.** Overlapping opportunities/positions allowed; no shared account, capital constraints, position sizing or portfolio metrics, no summing R into equity.

### Analysis design
Primary engineering check: verify full event reconciliation, exact counts, causal clocks, source identities, and per-unit R accounting. Primary descriptive comparison: baseline after-cost all-opportunity marked R of breakout minus immediate and random-delay, side-specific paired on exact setup opportunity. Include every no-trigger/invalid entry as zero; report trigger-selected paired subset separately with explicit post-selection limitation. 2,000 UTC calendar-week cluster resamples (seed 190401, all symbols within week), paired differences; dependence can span weeks, short period and correlated overlapping outcomes; not a statistical acceptance gate. Print frictionless/stressed/primary summaries, closed & censored counts, ambiguity, MFE/MAE, cost decomposition, win/PF/active days, months/symbols/classifier/macro groups. All reported outcomes in a compact event ledger with timestamps, source and protocol hash.

Same-time 6h price reference: at each modeled entry clock compute signed own next-open to 6h completed close return, against equal mean across 17 other assets (exclude subject), same side; no costs, no bracket exits for that diagnostic. Report peer increment in percentage points separately from bracket net R. It is a market-selection diagnostic, not a tradable matched strategy result. No threshold selection from this benchmark, and no strategy gets admitted based on measures here.

## Next stages
- D4.1 Trend Long: separate 15m formation and 5m path/trigger, structural invalidation, independent simple baseline; evaluate without mandatory D3 state (record D3 for attribution); pre-register one interpretable hypothesis before running.
- D4.2 Trend Short independent; no assumption shorts better.
- D4.3 Range Long/Short individually, boundary rejection rather than buying/selling anywhere in a range. No assumption range classifier valid.
- D5 macro interactions only for independently promising sleeves, D6 common capital/exposure portfolio replay and stress, D7 locked chronological unseen data/holdout. 2025 and Q2 2026 reviewed; reserve new unseen data before future validation. Phase 20 paper replay/forward; live, shadow and Blofin remain blocked.
- Actual engine/pipeline replacement only after benchmark hypotheses justify interfaces. Retain old algorithm as comparator until proven new system and production parity; authorization to overhaul does not imply live or paper deployment now.

Local verification recreates the exact reported mismatch and checks a full synthetic 18-asset Q1 with O/H-only discrepancy (provisional benchmark) and a second run with close disagreement (audit-only blocked); ledger/count reconciliation and ZIP integrity verified. No actual market benchmark run here. Results from operator staging still required to accept this phase. No synthetic fixtures or test packages included.
