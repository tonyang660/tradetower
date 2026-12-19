#!/usr/bin/env bash
# Invoke from infra/staging, with the existing HF2 backtest engine running.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$PWD/phase19d2_macro_results.zip}"
if [[ -e "$OUT" ]]; then
  echo "STOP: output already exists: $OUT" >&2
  exit 1
fi
if [[ ! -d "$(dirname "$OUT")" ]]; then
  echo "STOP: output directory does not exist" >&2
  exit 1
fi
# This is an advisory check; do not launch a backtest until this study finishes.
curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime |
  python3 -c 'import json,sys; r=json.load(sys.stdin); assert r.get("ok") is True and r.get("db_error") is None and r.get("active_job") is None, "Engine unavailable or active job; stop and inspect runtime"; print("Engine idle, research may proceed")'
tmp="$(mktemp "$(dirname "$OUT")/.phase19d2-report.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
docker compose exec -T \
  -e PYTHONPATH=/app/app \
  -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' \
  backtest-engine python -c "$(cat "$DIR/macro_study.py")" \
  < "$DIR/macro_reference.json" > "$tmp"
python3 "$DIR/pack_report.py" "$tmp" "$OUT"
