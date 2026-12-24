#!/usr/bin/env bash
set -euo pipefail
for id in "${@:-104 105}"; do
  # With no arguments run both defaults; arguments normally are separate IDs.
  for rid in $id; do
    [[ "$rid" =~ ^[0-9]+$ ]] || { echo "Expected numeric run ID"; exit 1; }
    curl -fsS --max-time 120 "http://localhost:8112/backtest/research-analytics?run_id=$rid" | python3 -c '
import json,sys
p=json.load(sys.stdin)
assert p.get("ok") is True and p.get("diagnostic_model")=="portfolio_v2",p
s=p["position_summary"]; a=p["availability"]; d=p["entry_diagnostics"]
assert a["v2_metadata_positions"]==s["positions"],a
for k in ("v2_subregime","v2_htf_alignment","v2_btc_context","v2_btc_relation","v2_btc_correlation_band","v2_planned_stop_atr_band"):
    assert sum(x["positions"] for x in d[k])==s["positions"],k
assert not d["bos_status"] and not p["breakdowns"]["score_regime_side"]
print("Run",p["run_id"],"model",p["diagnostic_model"],"positions",s["positions"],"net",s["net_pnl"],"PF",s["profit_factor"])
print("Sub-regimes:",[(r["key"],r["positions"]) for r in d["v2_subregime"]])'
  done
done
