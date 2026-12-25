#!/usr/bin/env bash
set -euo pipefail
curl -fsS --max-time 10 http://localhost:8114/strategies | python3 -c '
import json,sys
p=json.load(sys.stdin);s={x["name"]:x for x in p["strategies"]}
assert s["tradetower_portfolio_v2"]["runtime_version"]=="0.1.0"
v=s["tradetower_portfolio_v21"]
assert v["runtime_version"]=="0.2.0"
d=v["default_parameters"]
assert d["v2_compression_enabled"] is True
assert d["v21_entry_timeframe"]=="1h"
assert d["v21_range_mode"]=="legacy"
assert d["v21_trend_management"]=="fixed"
assert "v21_trend_management" not in s["tradetower_portfolio_v2"]["default_parameters"]
print("V2.1 registered; fixed trend reference, hourly entries and sweep/reclaim mode available.")
'
# Check the actual deployed Python helper; no model constructor or DB mutation.
docker compose exec -T backtest-engine python - <<'PY'
import sys
sys.path.insert(0,"/app/app")
from adaptive_stop_simulator import build_adaptive_stop_update,V21_TREND_STOP_VERSION
from datetime import datetime,timezone
base={"strategy_name":"tradetower_portfolio_v21","adaptive_stop_enabled":False}
now=datetime.now(timezone.utc)
for side,stop,target in (("long",90.,95.),("short",110.,105.)):
    p={"side":side,"entry":100.,"stop":stop,"original_stop":stop,"qty":1.,"partial_tp_filled":["tp1"],"debug":{"v2":{"sleeve":"trend_"+side}}}
    assert build_adaptive_stop_update(position=p,trigger_role="tp1",timestamp=now,config=base) is None
    cfg={**base,"v21_trend_management":"tp1_half_risk"}
    u=build_adaptive_stop_update(position=p,trigger_role="tp1",timestamp=now,config=cfg)
    assert u["version"]==V21_TREND_STOP_VERSION and u["new_stop"]==target
    assert build_adaptive_stop_update(position=p,trigger_role="tp2",timestamp=now,config=cfg) is None
    for family in ("range_","breakout_"):
        p["debug"]["v2"]["sleeve"]=family+side
        assert build_adaptive_stop_update(position=p,trigger_role="tp1",timestamp=now,config=cfg) is None
print("Deployed trend-only half-risk policy: long/short, fixed reference and other sleeves verified.")
PY
