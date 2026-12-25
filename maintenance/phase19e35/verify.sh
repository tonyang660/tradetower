#!/usr/bin/env bash
set -euo pipefail
curl -fsS --max-time 10 http://localhost:8114/strategies | python3 -c '
import json,sys
p=json.load(sys.stdin);s={x["name"]:x for x in p["strategies"]}
assert s["tradetower_portfolio_v2"]["runtime_version"]=="0.1.0"
v=s["tradetower_portfolio_v21"]
assert v["runtime_version"]=="0.2.0"
d=v["default_parameters"]
assert d["v21_entry_timeframe"]=="1h" and d["v21_range_mode"]=="legacy" and d["v21_trend_management"]=="fixed"
print("V2.0 and V2.1 registered; previous defaults retained.")
'
docker compose exec -T backtest-engine python - <<'PY'
import sys
sys.path.insert(0,"/app/app")
from strategies.tradetower_portfolio_v21 import range_retest as R,range_edge as E
from strategies.tradetower_portfolio_v2 import settings as S
assert R.VERSION=="phase19e35_range_short_retest_v1"
assert E.VERSION=="phase19e35_range_short_edge_v1"
base=dict(strategy_name="tradetower_portfolio_v21",data_mode="local_historical_dataset",symbols=["BTCUSDT"],
          timeframes=["5m","15m","1h","4h"],v2_sleeve="range_short",v21_entry_timeframe="1h",v21_trend_management="fixed")
for mode in ("sweep_reclaim",R.MODE,E.MODE):
    p=S.normalize_v2_payload({**base,"v21_range_mode":mode})
    assert not S.v2_errors(p) and S.persisted_v2_fields(p)["v21_range_mode"]==mode
for mode in (R.MODE,E.MODE):
    for bad in (dict(v2_sleeve="all"),dict(v21_entry_timeframe="5m"),dict(v21_trend_management="tp1_half_risk")):
        assert S.v2_errors({**base,"v21_range_mode":mode,**bad})
print("Deployed isolated range modules, validation and persistence verified; no model fit or DB writes.")
PY
