#!/usr/bin/env bash
# Run from infra/staging while backtest engine is idle. Read-only.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$PWD/phase19d3_results.zip}"
if [[ -e "$OUT" || ! -d "$(dirname "$OUT")" ]]; then
  echo "STOP: output must not exist and its directory must exist" >&2
  exit 1
fi
HEAD="$(git rev-parse HEAD)"
(cd "$DIR" && sha256sum -c SHA256SUMS)
idle() {
  curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime |
    python3 -c 'import json,sys; r=json.load(sys.stdin); assert r.get("ok") is True and r.get("db_error") is None and r.get("active_job") is None, "Engine unavailable or active job; stop and inspect runtime"'
}
idle
tmp="$(mktemp -d "$(dirname "$OUT")/.phase19d3.XXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
run_readonly() {
  docker compose exec -T -e PYTHONPATH=/app/app \
    -e 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=10000' \
    backtest-engine python -c "$(cat "$DIR/$1")" < "$DIR/reference.json"
}
echo "D3.0 — read-only inventory"
run_readonly inventory.py > "$tmp/inventory.json"
echo "D3.1 — local structure"
if ! idle; then
  python3 "$DIR/pack_report.py" --inventory "$tmp/inventory.json" --git-head "$HEAD" --out "$OUT" --failure "Engine did not pass idle check after inventory."
  exit 2
fi
if run_readonly structure_study.py > "$tmp/study.json"; then
  python3 "$DIR/pack_report.py" --inventory "$tmp/inventory.json" --study "$tmp/study.json" --git-head "$HEAD" --out "$OUT"
else
  python3 "$DIR/pack_report.py" --inventory "$tmp/inventory.json" --git-head "$HEAD" --out "$OUT" --failure "Structure benchmark failed; review first stderr error. No partial study accepted."
  exit 2
fi
