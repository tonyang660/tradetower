#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ne 1 ]]; then
  echo "Usage: bash $0 {2025-baseline|2025-edge|2025-retest-optional}" >&2
  exit 2
fi
case "$1" in
  2025-baseline) config="$HERE/run_2025_A.json";;
  2025-edge) config="$HERE/run_2025_C.json";;
  2025-retest-optional) config="$HERE/run_2025_B_optional.json"; echo "WARNING: 2025 proposal replay found only two eligible retests. Not recommended for an annual benchmark." >&2;;
  *) echo "Unknown experiment: $1" >&2; exit 2;;
esac
bash "$HERE/verify.sh"
base=http://localhost:8114
echo "Validating $1 (isolated Range Short, exact 2025 inclusive-open window)..." >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/strategies/validate-run" |
python3 -c 'import json,sys;p=json.load(sys.stdin); print(json.dumps(p,indent=2)); sys.exit(0 if p.get("ok") and p.get("validation",{}).get("valid") else 1)'
echo 'Submitting one asynchronous backtest, no retries. Wait until it completes before starting another.' >&2
curl --fail-with-body -sS --max-time 30 -H 'Content-Type: application/json' --data-binary @"$config" "$base/backtests/start" |
python3 -c 'import sys,json;p=json.load(sys.stdin);print(json.dumps(p,indent=2));sys.exit(0 if p.get("ok") else 1)'
