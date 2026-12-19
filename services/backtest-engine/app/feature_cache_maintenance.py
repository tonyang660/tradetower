"""Offline feature cache inspection/compaction. Never rewrites original DB.

Use in a one-off engine container AFTER stopping the main engine. A copy is
published only after validation; the operator decides whether to replace or
archive the original. Never run VACUUM on the 24 GiB source.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from backtest_storage import cache_budget_status, filesystem_state, storage_policy
from parity.production_feature_factory import (
    _production_cache_namespace, production_cache_contract,
    default_persistent_feature_cache_path,
)
from production_runtime import load_production_module


def read_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def namespaces(conn, limit=1000):
    values = []
    last = None
    for _ in range(limit + 1):
        if last is None:
            row = conn.execute("SELECT namespace FROM feature_blocks ORDER BY namespace LIMIT 1").fetchone()
        else:
            row = conn.execute(
                "SELECT namespace FROM feature_blocks WHERE namespace > ? ORDER BY namespace LIMIT 1",
                (last,),
            ).fetchone()
        if row is None:
            break
        last = row[0]
        values.append(last)
    return values[:limit], len(values) > limit


def inspect(path: Path, namespace: str, contract: dict) -> dict:
    result = {"source": str(path), "namespace": namespace, "namespace_contract": contract,
              "budget": cache_budget_status(path), "filesystem": filesystem_state(path.parent)}
    if not path.is_file():
        return {**result, "source_exists": False, "namespaces": [], "current_namespace_present": False}
    with closing(sqlite3.connect(read_uri(path), uri=True, timeout=2.0)) as conn:
        values, truncated = namespaces(conn)
        present = conn.execute("SELECT 1 FROM feature_blocks WHERE namespace=? LIMIT 1", (namespace,)).fetchone()
        result.update({"source_exists": True, "namespaces": values,
                       "namespaces_truncated": truncated, "current_namespace_present": bool(present)})
    return result


def compact_copy(source: Path, output: Path, namespace: str) -> dict:
    if not source.is_file() or source.resolve() == output.resolve():
        raise ValueError("source_missing_or_destination_equals_source")
    if output.exists():
        raise FileExistsError(output)
    if not output.parent.is_dir():
        raise ValueError("destination_directory_must_exist")
    if Path(str(source) + "-wal").exists() and Path(str(source) + "-wal").stat().st_size:
        raise RuntimeError("source_has_nonempty_wal_stop_engine_and_recheck")
    for suffix in ("-wal", "-shm", "-journal"):
        if Path(str(output) + suffix).exists():
            raise FileExistsError(str(output) + suffix)
    # Worst-case conservative reserve; no temporary database is created if
    # the destination cannot fit the source plus configured free-space floor.
    available = filesystem_state(output.parent)["available_bytes"]
    if available < source.stat().st_size + storage_policy()["min_free_bytes"]:
        raise RuntimeError("insufficient_destination_headroom_for_safe_copy")
    # Build a new exclusive file, never overwrite source or another backup.
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    conn = None
    try:
        conn = sqlite3.connect(str(output), uri=True, timeout=2.0)
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("ATTACH DATABASE ? AS source", (read_uri(source),))
        conn.execute("BEGIN")
        expected = conn.execute("SELECT COUNT(*) FROM source.feature_blocks WHERE namespace=?", (namespace,)).fetchone()[0]
        if expected == 0:
            raise RuntimeError("current_namespace_not_present_no_copy_created")
        conn.execute("""
            CREATE TABLE main.feature_blocks (
                namespace TEXT NOT NULL, cache_key TEXT NOT NULL, payload BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(namespace, cache_key)
            ) WITHOUT ROWID
        """)
        conn.execute("""
            INSERT INTO main.feature_blocks(namespace,cache_key,payload,created_at)
            SELECT namespace,cache_key,payload,created_at FROM source.feature_blocks WHERE namespace=?
        """, (namespace,))
        copied = conn.execute("SELECT COUNT(*) FROM main.feature_blocks").fetchone()[0]
        if copied != expected:
            raise RuntimeError("copy_count_mismatch")
        conn.commit()
        conn.execute("DETACH DATABASE source")
        if conn.execute("PRAGMA main.quick_check").fetchall() != [("ok",)]:
            raise RuntimeError("copy_integrity_check_failed")
        conn.close()
        conn = None
        return {"source": str(source), "destination": str(output), "namespace": namespace,
                "rows_copied": copied, "source_bytes": source.stat().st_size,
                "destination_bytes": output.stat().st_size, "integrity": "quick_check_ok",
                "source_replaced": False, "source_deleted": False}
    except BaseException:
        if conn is not None:
            conn.close()
        # Only these newly created destination files are touched.
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(output) + suffix).unlink(missing_ok=True)
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset-id", type=int, default=1)
    p.add_argument("--path", type=Path, help="override standard dataset cache path")
    p.add_argument("--copy-current-to", type=Path, help="explicit new file; original stays intact")
    args = p.parse_args()
    path = args.path or Path(default_persistent_feature_cache_path(args.dataset_id))
    factory = load_production_module("feature_factory", "main")
    namespace = _production_cache_namespace(factory)
    result = inspect(path, namespace, production_cache_contract(factory))
    if args.copy_current_to:
        result["copy"] = compact_copy(path, args.copy_current_to, namespace)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
