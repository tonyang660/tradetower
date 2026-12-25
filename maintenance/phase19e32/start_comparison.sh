#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 0 ]]; then
  echo "Usage: bash $0 (no arguments; exact run-107 payload)" >&2; exit 2
fi
bash "$HERE/verify.sh"
base=http://localhost:8114
config="$HERE/run107_sweep_reclaim_config.json"
echo 'Validating exact run-107 configuration with sweep/reclaim range sleeve (hourly entries, compression disabled)...' >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/strategies/validate-run" |
python3 -c 'import json,sys;p=json.load(sys.stdin); print(json.dumps(p,indent=2)); sys.exit(0 if p.get("ok") and p.get("validation",{}).get("valid") else 1)'
echo 'Submitting one asynchronous backtest; no retries.' >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/backtests/start" |
python3 -c 'import sys,json;p=json.load(sys.stdin);print(json.dumps(p,indent=2));sys.exit(0 if p.get("ok") else 1)'
