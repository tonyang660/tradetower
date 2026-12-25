#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 1 ]]; then
  echo "Usage: bash $0 {q1-experiment|2025-baseline|2025-experiment|q1-baseline}" >&2
  exit 2
fi
case "$1" in
  q1-experiment) config="$HERE/run110_q1_tp1_half_risk.json";;
  2025-baseline) config="$HERE/run110_2025_baseline.json";;
  2025-experiment) config="$HERE/run110_2025_tp1_half_risk.json";;
  q1-baseline) config="$HERE/run110_q1_baseline.json";;
  *) echo "Unknown experiment: $1" >&2; exit 2;;
esac
bash "$HERE/verify.sh"
base=http://localhost:8114
echo "Validating $1 (Run 110 reference configuration)..." >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/strategies/validate-run" |
python3 -c 'import json,sys;p=json.load(sys.stdin); print(json.dumps(p,indent=2)); sys.exit(0 if p.get("ok") and p.get("validation",{}).get("valid") else 1)'
echo 'Submitting one asynchronous backtest; no retries. A concurrent active run is rejected by the engine.' >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/backtests/start" |
python3 -c 'import sys,json;p=json.load(sys.stdin);print(json.dumps(p,indent=2));sys.exit(0 if p.get("ok") else 1)'
