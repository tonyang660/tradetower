#!/usr/bin/env bash
# From infra/staging. Export only, not a backtest run.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$PWD/phase19d441d_data.zip}"
[[ ! -e "$OUT" && ! -L "$OUT" && -d "$(dirname "$OUT")" ]] || { echo "STOP: output must be new and parent must exist"; exit 1; }
(cd "$DIR" && sha256sum -c SHA256SUMS)
HEAD="$(git rev-parse HEAD)"
curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime |
 python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(0 if r.get("ok") is True and r.get("db_error") is None and "active_job" in r and r["active_job"] is None else "Engine unavailable or active job; wait for it to finish")'
tmp="$(mktemp "$(dirname "$OUT")/.phase19d441d.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
docker compose exec -T -e PYTHONPATH=/app/app -e PYTHONDONTWRITEBYTECODE=1 \
 -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' \
 backtest-engine python -c "$(cat "$DIR/capture.py")" < "$DIR/protocol.json" > "$tmp"
python3 "$DIR/validate.py" pack "$tmp" "$OUT" --git-head "$HEAD"
