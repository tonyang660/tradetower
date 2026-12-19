#!/usr/bin/env bash
# One-time HF2 archive retirement, from ~/apps/trading-platform/infra/staging.
# Usage: bash tradetower_retire_august_cache.sh dataset-1.sqlite3.pre-hf2-YYYYMMDD-HHMMSS
set -euo pipefail
AUGUST='1aefa76782641192f8dc89bdc51eff7924dbcebd39b9efcdb7656c63c7bccf6c'
DECEMBER='d01cb49603ff11d15f1989fcd30df08c34390a49b06374caeae81c6385da2ce3'
if [[ $# -ne 1 || "$1" != dataset-1.sqlite3.pre-hf2-* || "$1" == */* ]]; then
  echo "Supply the exact archived basename (dataset-1.sqlite3.pre-hf2-...), not a glob or active cache." >&2
  exit 2
fi
CACHE_DIR="$(cd ../../data/historical/binance/.backtest-feature-cache && pwd -P)"
LIVE="$CACHE_DIR/dataset-1.sqlite3"
ARCHIVE="$CACHE_DIR/$1"
sudo test -f "$LIVE"
sudo test -f "$ARCHIVE"
# Check actual running contract without opening either SQLite database.
computed="$(docker compose exec -T -e PYTHONPATH=/app/app backtest-engine python -c 'from production_runtime import load_production_module; from parity.production_feature_factory import _production_cache_namespace,default_persistent_feature_cache_path; assert str(default_persistent_feature_cache_path(1))=="/data/historical/binance/.backtest-feature-cache/dataset-1.sqlite3"; print(_production_cache_namespace(load_production_module("feature_factory","main")))')"
if [[ "$computed" != "$DECEMBER" ]]; then
  echo "STOP: running engine cache namespace differs from the verified December contract: $computed" >&2
  exit 2
fi
curl -fsS --max-time 10 http://127.0.0.1:8114/backtests/runtime |
  python3 -c 'import json,sys; r=json.load(sys.stdin); assert r.get("ok") is True and r.get("active_job") is None and r.get("db_error") is None, "Engine unavailable or active job. Stop and inspect."; print("Engine idle")'

docker compose stop backtest-engine
restart() {
  local status=$?
  trap - EXIT
  echo "Restarting backtest-engine..."
  if ! docker compose start backtest-engine; then
    echo "Restart failed: run docker compose start backtest-engine manually." >&2
    exit 1
  fi
  exit "$status"
}
trap restart EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if command -v fuser >/dev/null && sudo fuser "$LIVE" "$ARCHIVE"; then
  echo "STOP: a process still has a cache file open." >&2
  exit 2
fi

# Verify both SQLite files offline, with no write or checkpoint operations.
# Only after every check and explicit operator confirmation, unlink the exact archive.
sudo python3 - "$LIVE" "$ARCHIVE" "$AUGUST" "$DECEMBER" <<'PY'
import sqlite3
import sys
from pathlib import Path

live, archive = map(Path, sys.argv[1:3])
august, december = sys.argv[3:5]

def require(condition, message):
    if not condition:
        raise SystemExit("STOP: " + message)

def no_sidecars(path):
    for suffix in ("-wal", "-shm", "-journal"):
        candidate = Path(str(path) + suffix)
        require(not (candidate.exists() or candidate.is_symlink()), f"SQLite sidecar present: {candidate}; do not delete sidecars")

def file_identity(path):
    require(path.is_file() and not path.is_symlink(), f"not a regular, non-symlink cache: {path}")
    s = path.stat()
    require(s.st_nlink == 1, f"unexpected hard link: {path}")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)

def uri(path):
    # Safe because engine is stopped, no sidecars and no other cache user.
    return path.resolve().as_uri() + "?mode=ro&immutable=1"

def namespaces(conn, schema):
    # Indexed seeks, not a scan across the 23 GiB August payloads.
    results = []
    last = None
    for _ in range(4):
        if last is None:
            row = conn.execute(f"SELECT namespace FROM {schema}.feature_blocks ORDER BY namespace LIMIT 1").fetchone()
        else:
            row = conn.execute(f"SELECT namespace FROM {schema}.feature_blocks WHERE namespace>? ORDER BY namespace LIMIT 1", (last,)).fetchone()
        if row is None:
            return set(results)
        last = row[0]
        results.append(last)
    raise SystemExit("STOP: unexpected additional namespaces")

require(live.name == "dataset-1.sqlite3", "unexpected active cache path")
require(archive.parent == live.parent and archive.name.startswith("dataset-1.sqlite3.pre-hf2-"), "unexpected archived cache path")
live_id, archive_id = file_identity(live), file_identity(archive)
require(live_id[:2] != archive_id[:2], "archive and active cache are the same inode")
for path in (live, archive):
    no_sidecars(path)

with sqlite3.connect(uri(live), uri=True) as conn:
    conn.execute("ATTACH DATABASE ? AS retired", (uri(archive),))
    conn.execute("PRAGMA query_only=ON")
    require(namespaces(conn, "main") == {december}, "active cache is not December-only")
    old_namespaces = namespaces(conn, "retired")
    require(august in old_namespaces and old_namespaces <= {august, december}, "archive does not contain only the expected old namespaces")
    before = conn.execute("SELECT COUNT(*) FROM main.feature_blocks WHERE namespace=?", (december,)).fetchone()[0]
    older_dec = conn.execute("SELECT COUNT(*) FROM retired.feature_blocks WHERE namespace=?", (december,)).fetchone()[0]
    require(before > 0, "active December cache is empty")
    missing = conn.execute("""
        SELECT COUNT(*) FROM retired.feature_blocks AS a
        WHERE a.namespace=? AND NOT EXISTS (
            SELECT 1 FROM main.feature_blocks AS b
            WHERE b.namespace=a.namespace AND b.cache_key=a.cache_key AND b.payload=a.payload
        )
    """, (december,)).fetchone()[0]
    require(missing == 0, f"archive contains {missing} December blocks not identical in active cache")
    print(f"Verified {older_dec:,} archived December blocks against {before:,} live December blocks.", flush=True)
    print("Checking active December cache integrity (may take a while)...", flush=True)
    require(conn.execute("PRAGMA main.quick_check").fetchall() == [("ok",)], "active cache integrity check failed")
# sqlite connection context manager does not close; close explicitly before unlink.
conn.close()
print(f"Preserving: {live} ({live_id[2]/2**30:.2f} GiB)", flush=True)
print(f"Retiring:   {archive} ({archive_id[2]/2**30:.2f} GiB)", flush=True)
print("The archived file will be permanently removed. To confirm, type DELETE:", flush=True)
try:
    with open("/dev/tty", encoding="utf-8") as tty:
        confirmation = tty.readline().strip()
except OSError:
    raise SystemExit("STOP: interactive terminal required for confirmation")
require(confirmation == "DELETE", "operator declined deletion")
for path in (live, archive):
    no_sidecars(path)
require(file_identity(live) == live_id and file_identity(archive) == archive_id, "file changed since verification")
archive.unlink()
print(f"Removed exact verified archive; approximately {archive_id[2]/2**30:.2f} GiB logical size reclaimed.")
print(f"Active December cache retained with {before:,} blocks; raw candles and backtest records untouched.")
PY
df -h "$CACHE_DIR"
