"""HF2 filesystem admission and bounded feature-cache storage policy.

The root and historical mount are checked locally. A separately mounted/remote
Postgres volume is outside the engine's visibility and needs host monitoring.
"""
from __future__ import annotations

import os
from importlib import metadata
import platform
from pathlib import Path
import time
from typing import Any

GIB = 1024 ** 3
MIB = 1024 ** 2
DATA_ROOT = Path("/data/historical/binance")


def _number(name: str, default: float, maximum: float) -> float:
    value = float(os.getenv(name, str(default)))
    if not 0 < value <= maximum:
        raise ValueError(f"invalid_storage_setting:{name}")
    return value


def storage_policy() -> dict[str, Any]:
    policy = {
        "cache_budget_bytes": int(_number("BACKTEST_CACHE_BUDGET_GIB", 40, 100000) * GIB),
        "warning_pct": _number("BACKTEST_DISK_WARNING_PCT", 80, 100),
        "cache_write_stop_pct": _number("BACKTEST_CACHE_WRITE_STOP_PCT", 85, 100),
        "critical_pct": _number("BACKTEST_DISK_CRITICAL_PCT", 95, 100),
        "min_free_bytes": int(_number("BACKTEST_MIN_FREE_GIB", 10, 100000) * GIB),
        "critical_free_bytes": int(_number("BACKTEST_CRITICAL_FREE_GIB", 5, 100000) * GIB),
        "check_interval_seconds": 5.0,
        "sqlite_page_cache_kib": 65536,
    }
    if not policy["warning_pct"] < policy["cache_write_stop_pct"] < policy["critical_pct"]:
        raise ValueError("invalid_storage_threshold_order")
    if policy["critical_free_bytes"] >= policy["min_free_bytes"]:
        raise ValueError("invalid_storage_free_threshold_order")
    return policy


def cache_root() -> Path:
    return Path(os.getenv("BACKTEST_FEATURE_CACHE_ROOT", str(DATA_ROOT / ".backtest-feature-cache")))


def existing_ancestor(path: Path) -> Path:
    path = path.absolute()
    while not path.exists():
        if path == path.parent:
            raise OSError(f"no_existing_ancestor:{path}")
        path = path.parent
    return path


def filesystem_state(path: Path) -> dict[str, Any]:
    actual = existing_ancestor(path)
    stats = os.statvfs(actual)
    size = stats.f_frsize
    used = (stats.f_blocks - stats.f_bfree) * size
    available = max(0, stats.f_bavail * size)
    # Use f_bavail (not privileged/reserved blocks), like df reports.
    usage = 100.0 * used / max(1, used + available)
    return {"path": str(path), "checked_path": str(actual),
            "device": actual.stat().st_dev, "used_bytes": used, "available_bytes": available,
            "usage_pct": round(usage, 3)}


def _filesystem_states(cache_path: str | Path | None) -> list[dict[str, Any]]:
    paths = [Path("/"), DATA_ROOT, cache_root()]
    if cache_path:
        paths.append(Path(cache_path).parent)
    states = []
    for path in paths:
        try:
            states.append(filesystem_state(path))
        except OSError as exc:
            states.append({"path": str(path), "error": f"{type(exc).__name__}:{exc}"})
    return states


def _conditions(states, free_bytes, usage_pct):
    return [
        {"path": state["path"], "reason": "filesystem_probe_failed" if "error" in state else
         "insufficient_free_space" if state["available_bytes"] < free_bytes else "disk_usage_limit"}
        for state in states
        if "error" in state or state["available_bytes"] < free_bytes or state["usage_pct"] >= usage_pct
    ]


def run_storage_status(cache_path: str | Path | None = None, *, policy=None) -> dict[str, Any]:
    policy = policy if policy is not None else storage_policy()
    states = _filesystem_states(cache_path)
    return {
        "policy": policy, "filesystems": states,
        "warnings": _conditions(states, policy["min_free_bytes"], policy["warning_pct"]),
        "admission_blockers": _conditions(states, policy["min_free_bytes"], policy["critical_pct"]),
        "critical_blockers": _conditions(states, policy["critical_free_bytes"], policy["critical_pct"]),
        "cache_write_blockers": _conditions(states, policy["min_free_bytes"], policy["cache_write_stop_pct"]),
    }


def cache_family_bytes(path: Path) -> int:
    total = 0
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            total += Path(str(path) + suffix).stat().st_size
        except FileNotFoundError:
            pass
    return total


def cache_budget_status(path: str | Path, *, policy=None) -> dict[str, Any]:
    """Count standard dataset caches in configured root + active custom file.

    No table scans or SQLite writes. Unmanaged/custom files outside this root
    still consume filesystem space and are subject to the free-space guards.
    """
    policy = policy if policy is not None else storage_policy()
    current = Path(path).resolve()
    root = cache_root().resolve()
    candidates = {current}
    if root.exists():
        # Include surviving sidecars, including a sidecar with no main file.
        for item in root.glob("dataset-*.sqlite3*"):
            name = item.name
            stem, sep, tail = name.partition(".sqlite3")
            if sep and tail in ("", "-wal", "-shm", "-journal"):
                candidates.add((root / (stem + sep)).resolve())
    current_bytes = cache_family_bytes(current)
    other_bytes = sum(cache_family_bytes(item) for item in candidates if item != current)
    total = current_bytes + other_bytes
    return {"cache_root": str(root), "current_file_bytes": current_bytes,
            "other_cache_bytes": other_bytes, "total_cache_bytes": total,
            "cache_file_count": len(candidates), "budget_bytes": policy["cache_budget_bytes"],
            "budget_remaining_bytes": max(0, policy["cache_budget_bytes"] - total)}


class RunStorageGuard:
    def __init__(self, cache_path=None):
        self.cache_path = cache_path
        self.policy = storage_policy()
        self.last_checked = -float("inf")
        self.last_status = None

    def check(self, *, force=False):
        now = time.monotonic()
        if force or now - self.last_checked >= self.policy["check_interval_seconds"]:
            self.last_status = run_storage_status(self.cache_path, policy=self.policy)
            self.last_checked = now
        return self.last_status

def runtime_environment() -> dict[str, Any]:
    """No native imports in the HTTP supervisor."""
    versions = {}
    for package in ("pandas", "numpy", "pyarrow", "psycopg", "psycopg-binary", "requests"):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return {"python": platform.python_version(), "packages": versions}
