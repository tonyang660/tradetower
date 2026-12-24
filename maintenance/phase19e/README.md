# Phase 19E — TradeTower Portfolio V2 initial executable strategy portfolio
**Backtest research candidate v0.1.0, not production or proven trading edge.** Implements all six sleeves and a mutually exclusive one-hour entry router; uses the existing 5m execution/lifecycle engine and production risk/Guardian guardrails. No live services, schema migrations, persistent cache, or user-account changes. Preserves V1 source and behavior as control.

## Frozen initial design (hypotheses, not optimized)
At exact UTC hour close, use previously completed 1h bars ending one hour BEFORE trigger for setup, and last 72 contiguous native 4h bars closed by that prior hour for EMA20/50, slope over 3 bars, ATR14, close/EMA relationship and directional efficiency over 12 increments. Native hour trigger itself is evaluated only after it closes; native 1h closes must agree with the exact 5m close, overlapping prior local 4h closes must agree with 1h closes (relative 1e-9). Missing/stale/noncontiguous/invalid inputs -> no trade/unknown. No padding or synthetic candles. Off-clock decisions skip. At least 73 contiguous 1h bars incl trigger. 72-bar fixed EMA history (SMA seed, reproducible; not infinite-history EMA). BTC required in symbol list and uses same prior 4h EMA direction; optional alignment blocks non-BTC trend/breakout entries against/without BTC direction, ranges unaffected. Pearson 72 hourly log returns on matched closes is logged, not an extra gate or risk multiplier. Independent local volatility blend (24h and disjoint prior6d hourly RMS geometric blend) logged when 169 contiguous hours available; no volatility forecast-based sizing yet. No old score optimization. A valid signal carries constant score 75 solely for existing weekly-loss compatibility; confidence null decision, position confidence zero sentinel, not a win probability. Weekly risk/Guardian controls still apply.

| Priority | State | Rule | Eligible strategy |
|---|---|---|---|
| 1 | Transition/compression | Prior 12h mean true range <= .75 x prior disjoint 36h mean | Breakout either side |
| 2 | Transition/reversal | 6h prior opposing EMA direction impulse >=1 ATR and efficiency >=.40 | Breakout opposite prior EMA direction |
| 3 | Trending/up/down | EMA aligned, fast slope and close confirm, separation >= .25 ATR4h and 48h close efficiency >=.30 | Trend corresponding side |
| 4 | Sideways, confirmed | Prior 24h true range bounds, close ER <=.30, width 2–10 ATR1h, at least two separate visits to each outer 15%, midpoint rearm | Range long/short at corresponding edge |
| 5 | Chop/unresolved | No positive qualification (including flat) | None |

Triggers: trend: prior hourly close on opposite side of EMA20 and trigger recrosses EMA20 with directional body, matched 4h trend. Range: trigger touches prior outer 15%, closes inside next 15–35% of range with directional body. Breakout: trigger close beyond prior 12h high/low by .10 ATR and directional body; reversal direction restricted. No fallback strategies. One proposal per asset per hour, existing pending order/open position exclusion and account/portfolio guard. No opposite sleeve closes/reverses an open position. No cross-timeframe portfolio yet.

Stops: trend beyond 2 prior + trigger candle swing plus .25 ATR; range beyond bound/trigger extremum plus .25 ATR; breakout behind broken prior 12h channel by .50 ATR. Floor .75 ATR, reject >3 ATR, reject invalid price order or first target less than 1R. Trend/breakout TP1/2/3=1/2/3R; range midpoint / halfway from midpoint to far boundary / 90% range from opposite edge. Every sleeve uses fixed 50/30/20 exits. V2 normalized config forces research reference policy: protective orders+partial TP on, limit entry at trigger close, expiration after 15 logical 1m attempts (~3 source 5m bars), no late market fallback; SL2, adaptive stop, regime/volatility-spike exits, near-TP reversal disabled. These are V1-specific policies, not proved V2 improvements. No position timeout/stale exits. Existing stop-loss missed-stop/reprice logic, next-candle fill ordering, fees, risk/portfolio constraints retained; actual fill-distance reprice shifts levels (including range targets); limit-touch full maker fill, no actual funding/book queue, virtual 1m slots on 5m, stop modeling and end-of-backtest liquidation limitations remain. Profit factor for exit legs differs from position-level PF.

## Install (separate bundle; do NOT directly unzip over repository)
Copy zip to staging. Extract into a fresh folder e.g. ~/phase19e_bundle. Ensure no active backtest FIRST (`curl -sS http://localhost:8114/backtests/runtime | python3 -m json.tool` from infra/staging). From repo root:
    cd ~/apps/trading-platform
    bash ~/phase19e_bundle/maintenance/phase19e/apply.sh
    git diff --stat
    git status --short
    cd infra/staging
    docker compose up -d --build --no-deps backtest-engine
    curl -fsS http://localhost:8114/strategies/detail?strategy_name=tradetower_portfolio_v2 | python3 -m json.tool
Installer checks exact source hashes from staging HEAD 8517037c67a53b3191ad336e98931f5d1bbd2dcb (not simply overwriting runner), verifies new files and git apply --check. If existing files differ, STOP and send SHA mismatch; do not force. Three small integration patches: registry, validation, strategy-scoped normalized run fields and hourly diagnostics. V1 unchanged for all other paths. No commit/push. No frontend rebuild: registry dropdown can select V2, version 0.1.0. UI may not expose new sleeve/alignment settings, hence start script. Fixed V2 exit settings override legacy UI flags intentionally; normalized run config records actual policy.

## One short smoke, then actual backtest
From infra/staging:
    bash ~/phase19e_bundle/maintenance/phase19e/start_run.sh none false smoke
This is a 14-day Jan 2025 BTC+ETH no-order smoke. Confirm completion, zero positions/equity movement, router observations incl proposed sleeves. Then run (can perform real q1 immediately after smoke; no separate per-sleeve run necessary until requested):
    bash ~/phase19e_bundle/maintenance/phase19e/start_run.sh all false q1
    # Once completed:
    bash ~/phase19e_bundle/maintenance/phase19e/start_run.sh all true q1
Wait for each job to finish. These are same development 2025 Q1, 8 assets, 2000 simulated capital, .5% risk ceiling, up to 3x simulated leverage and 3 active entries, explicit maker/taker 2/6 bps, 3 bps market slippage; not live recommendations. Existing dynamic risk may lower sizing or reject, notional/Guardian policy retained. Two runs differ only by BTC alignment; compare number and position-level expectancy/PF/DD as well as exposure. No cache required by V2, but shared runner storage and historical feed still run. Each family/side can be tested independently using `trend_long`, `trend_short`, `range_long`, `range_short`, `breakout_long`, `breakout_short` instead of `all`. No automatic optimizer. Inspect fill/risk rejection and sparse participation first. Existing registry/runner logs preserve V2 signal/sleeve metadata; dashboard analytics may group by regime rather than sleeve. Read-only compact export after each completed run:
    RUN_ID=123  # replace with actual ID
    docker compose exec -T -e PYTHONPATH=/app/app -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=30000' backtest-engine python - "$RUN_ID" < ~/phase19e_bundle/maintenance/phase19e/report.py > "phase19e_run_${RUN_ID}.json"
Send the JSONs. Position PF uses closed position net rather than exit-leg wins. No full ZIP export needed for first look. If needed use existing complete export for deeper execution analysis. No user asset capital or actual orders involved.
 
## Acceptance/status
Reviewed exact runner and registry from staging commit, patched in temporary workspace; compile, six synthetic trigger fixtures, no trade in chop, lookahead/coverage/close mismatch rejection, V1 normalization unchanged, real MarketSnapshot class + V2 adapter and plan tests passed. No actual full engine integration run done here (requires staging data/database/Docker). Native 1h coverage metadata was previously known, continuity and comparisons now fail closed per input window. Results from these runs determine next revisions, not new open-ended regime research. No proof of strategy profitability. Do not adopt live, shadow or exchange API until robust net economics, realistic risk, cross-year validation and untouched final holdout.
