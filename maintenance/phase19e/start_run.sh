#!/usr/bin/env bash
# Explicitly starts an isolated research backtest, NOT production.
# Run from infra/staging. Usage: bash .../start_run.sh all false smoke|q1
set -euo pipefail
mode="${1:-all}"; align="${2:-false}"; period="${3:-smoke}"
payload="$(python3 - "$mode" "$align" "$period" <<'PY'
import json,sys
mode,align,period=sys.argv[1:]
if mode not in ('all','none','trend_long','trend_short','range_long','range_short','breakout_long','breakout_short') or align not in ('true','false') or period not in ('smoke','q1'):raise SystemExit('Usage: <sleeve|all|none> <true|false> <smoke|q1>')
symbols=['BTCUSDT','ETHUSDT'] if period=='smoke' else ['BTCUSDT','ETHUSDT','LINKUSDT','ADAUSDT','BNBUSDT','XMRUSDT','DOGEUSDT','DOTUSDT']
p=dict(strategy_name='tradetower_portfolio_v2',strategy_version='0.1.0',v2_sleeve=mode,v2_btc_alignment=align=='true',
       data_mode='local_historical_dataset',dataset_id=1,symbols=symbols,timeframes=['5m','15m','1h','4h'],
       start_time='2025-01-01T00:00:00+00:00',end_time='2025-01-14T23:55:00+00:00' if period=='smoke' else '2025-03-31T23:55:00+00:00',
       max_cycles=14*288 if period=='smoke' else 90*288,starting_capital=2000,risk_per_trade_pct=.5,risk_max_risk_pct=.5,
       risk_max_leverage=3,risk_leverage_sequence=[3,2,1],guardian_max_position_leverage=3,guardian_max_concurrent_positions=3,
       risk_max_open_positions=3,risk_max_pending_entries=3,risk_max_total_active_entries=3,risk_max_directional_entries=2,
       risk_max_correlated_entries=2,risk_max_portfolio_notional_multiple=2,guardian_account_max_notional_multiplier=2,
       maker_fee_bps=2,taker_fee_bps=6,slippage_bps=3,entry_slippage_bps=3,exit_slippage_bps=3,
       preflight_strict=True,strategy_validation_strict_timeframes=True,backtest_persistent_feature_cache_enabled=False,
       cycle_decision_log_interval=72)
print(json.dumps(p))
PY
)"
curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime | python3 -c 'import sys,json;r=json.load(sys.stdin);sys.exit(0 if r.get("ok") is True and r.get("db_error") is None and "active_job" in r and r["active_job"] is None else "Engine unavailable or active job; wait.")'
echo "Validating: $mode alignment=$align period=$period"
curl -fsS --max-time 30 -H 'Content-Type: application/json' --data "$payload" http://127.0.0.1:8114/strategies/validate-run | python3 -c 'import sys,json;r=json.load(sys.stdin);sys.exit(0 if r.get("ok") else str(r))'
curl -fsS --max-time 30 -H 'Content-Type: application/json' --data "$payload" http://127.0.0.1:8114/backtests/start | python3 -m json.tool
