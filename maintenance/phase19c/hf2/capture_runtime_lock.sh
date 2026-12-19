#!/usr/bin/env bash
# Generate a reproducible lock from the currently running HF1 (or verified HF2)
# image, not from arbitrary package versions on the development host.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
target="$root/services/backtest-engine/requirements.lock"
tmp=$(mktemp "$target.XXXXXX")
trap 'rm -f "$tmp"' EXIT
cd "$root/infra/staging"
docker compose exec -T backtest-engine python -m pip check
docker compose exec -T backtest-engine python -m pip freeze > "$tmp"
python3 - "$tmp" <<'PY'
import re, sys
lines=open(sys.argv[1]).read().splitlines()
pins={}
for line in lines:
    if not line or line.startswith("#"):
        continue
    m=re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s;]+)",line)
    if not m:
        raise SystemExit("Unexpected non-exact pip freeze entry; inspect before building: " + line)
    name=re.sub(r"[-_.]+","-",m.group(1)).lower()
    if name in pins:
        raise SystemExit("Duplicate lock entry: "+name)
    pins[name]=m.group(2)
missing={"pandas","numpy","pyarrow","psycopg","psycopg-binary","requests"}-pins.keys()
if missing:
    raise SystemExit("Missing required runtime packages: "+repr(sorted(missing)))
print("Verified exact runtime pins:",len(pins))
PY
if [[ -e "$target" ]]; then
  if ! cmp -s "$tmp" "$target"; then
    echo "Existing requirements.lock differs; inspect it and explicitly reconcile, not overwritten." >&2
    diff -u "$target" "$tmp" || true
    exit 1
  fi
else
  mv "$tmp" "$target"
fi
docker inspect trading-backtest-engine --format 'Captured existing image={{.Image}}'
docker compose exec -T backtest-engine python --version
echo "Locked dependencies: $target"
