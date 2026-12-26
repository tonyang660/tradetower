#!/usr/bin/env bash
set -euo pipefail
curl -fsS --max-time 10 http://localhost:8114/strategies | python3 -c '
import json,sys
p=json.load(sys.stdin);s={x["name"]:x for x in p["strategies"]}
assert s["tradetower_portfolio_v2"]["runtime_version"]=="0.1.0"
v=s["tradetower_portfolio_v21"];assert v["runtime_version"]=="0.2.0"
d=v["default_parameters"];assert d["v21_entry_timeframe"]=="1h" and d["v21_range_mode"]=="legacy" and d["v21_trend_management"]=="fixed" and d["v21_trend_long_mode"]=="ema_reclaim"
print("V2.0/V2.1 registered, original defaults retained.")'
docker compose exec -T backtest-engine python - <<'PY'
import sys
sys.path.insert(0,"/app/app")
from strategies.tradetower_portfolio_v21 import trend_long as T
from strategies.tradetower_portfolio_v2 import settings as S
assert T.VERSION=="phase19e35b_trend_long_channel_v1"
base=dict(strategy_name="tradetower_portfolio_v21",data_mode="local_historical_dataset",symbols=["BTCUSDT"],
          timeframes=["5m","15m","1h","4h"],v2_sleeve="trend_long",v21_entry_timeframe="1h",
          v21_trend_management="fixed",v2_btc_alignment=True)
for mode in T.MODES:
    p=S.normalize_v2_payload({**base,"v21_trend_long_mode":mode})
    assert not S.v2_errors(p) and S.persisted_v2_fields(p)["v21_trend_long_mode"]==mode
for mode in T.CHANNEL_MODES:
    for bad in (dict(v2_sleeve="all"),dict(v21_entry_timeframe="5m"),dict(v21_trend_management="tp1_half_risk"),dict(v2_btc_alignment=False)):
        assert S.v2_errors({**base,"v21_trend_long_mode":mode,**bad})
from datetime import datetime,timezone
t=datetime(2025,1,1,tzinfo=timezone.utc)
assert T.EXPANSION_MODE=="channel_break_24h_expansion"
for recent,slow,outcome in ((1,1,"passed"),(2,1,"passed"),(.9,1,"contracting"),(None,1,"unavailable"),(1,0,"unavailable")):
    reason,q=T.volatility_gate(dict(recent_hourly_rms_pct=recent,prior6d_hourly_rms_pct=slow),t)
    assert q["outcome"]==outcome and (reason is None)==(outcome=="passed")
assert T.volatility_gate(None,t)[1]["outcome"]=="unavailable"
print("Local completed-hour expansion gate boundary and missing-data behavior verified.")
print("Isolated Trend Long validation and persistence verified; model and DB unchanged.")
PY
