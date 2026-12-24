#!/usr/bin/env bash
set -euo pipefail
for url in http://127.0.0.1:8114/strategies http://127.0.0.1:8112/backtest/strategies; do
  echo "Checking $url"
  curl -fsS --max-time 10 "$url" | python3 -c '
import json, sys
p=json.load(sys.stdin)
rows=p.get("strategies",[])
assert p.get("ok") is True and isinstance(rows,list), p
for row in rows:
    if isinstance(row,dict):
        print(row.get("name"), row.get("runtime_version",row.get("version")))
v=[r for r in rows if isinstance(r,dict) and r.get("name")=="tradetower_portfolio_v2"]
assert len(v)==1, "V2 was not returned exactly once"
assert v[0].get("runtime_version")=="0.1.0", v[0]
print("V2 registry OK")'
done
curl -fsS --max-time 10 'http://127.0.0.1:8114/strategies/detail?strategy_name=tradetower_portfolio_v2' | python3 -c '
import json,sys
p=json.load(sys.stdin); s=p.get("strategy",{})
assert p.get("ok") is True and s.get("runtime_version")=="0.1.0",p
assert {"v2_sleeve","v2_btc_alignment"}.issubset(s.get("default_parameters",{})),s
print("V2 detail OK:",s.get("default_parameters"))'
