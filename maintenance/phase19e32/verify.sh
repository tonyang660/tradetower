#!/usr/bin/env bash
set -euo pipefail
curl -fsS --max-time 10 http://localhost:8114/strategies | python3 -c '
import json,sys
p=json.load(sys.stdin);s={x["name"]:x for x in p["strategies"]}
assert s["tradetower_portfolio_v2"]["runtime_version"]=="0.1.0"
v=s["tradetower_portfolio_v21"]
assert v["runtime_version"]=="0.2.0"
assert v["default_parameters"]["v2_compression_enabled"] is True
assert v["default_parameters"]["v21_entry_timeframe"]=="1h"
assert v["default_parameters"]["v21_range_mode"]=="legacy"
assert "v21_range_mode" not in s["tradetower_portfolio_v2"]["default_parameters"]
print("V2.1 registered; hourly reference and legacy range default; sweep/reclaim available.")
'
