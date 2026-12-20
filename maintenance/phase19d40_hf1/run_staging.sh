#!/usr/bin/env bash
# Run from infra/staging. Engine idle; independent, bounded read-only process.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$PWD/phase19d40_hf1_results.zip}"
if [[ -e "$OUT" || -L "$OUT" || ! -d "$(dirname "$OUT")" ]]; then
  echo "STOP: output must not exist, and output directory must exist" >&2; exit 1
fi
HEAD="$(git rev-parse HEAD)"
(cd "$DIR" && sha256sum -c SHA256SUMS)
curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime |
  python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(0 if r.get("ok") is True and r.get("db_error") is None and "active_job" in r and r["active_job"] is None else "Engine unavailable or active job; wait for it to finish")'
tmp="$(mktemp "$(dirname "$OUT")/.phase19d40_hf1.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
python3 "$DIR/build_payload.py" | docker compose exec -T -e PYTHONPATH=/app/app \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' \
  backtest-engine python -c "$(cat "$DIR/runner.py")" > "$tmp"
python3 "$DIR/pack_report.py" "$tmp" "$OUT" --git-head "$HEAD"
