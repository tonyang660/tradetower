from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import pickle
import sqlite3
from threading import Lock
import time
from typing import Any
import zlib

from production_runtime import load_production_module
from backtest_storage import MIB, cache_budget_status, run_storage_status, storage_policy


BACKTEST_PRODUCTION_FEATURE_ADAPTER_VERSION = "backtest_production_feature_factory_adapter_v2"
BACKTEST_SHARED_FEATURE_COMPUTATION_VERSION = "exact_production_call_memoization_v1"
PERSISTENT_FEATURE_CACHE_VERSION = "production_feature_block_cache_v1"

_ADAPTER_INSTALL_LOCK = Lock()

_active_shared_calculation: ContextVar[dict[str, Any] | None] = ContextVar(
    "backtest_active_shared_feature_calculation",
    default=None,
)


def _install_shared_calculation_adapter(factory) -> None:
    """Memoize repeated pure indicator calls inside one production block.

    The production module is a private read-only copy loaded only by the
    backtest service. Its public compute functions and call order remain exact;
    wrappers merely return the first result when the same pure function is
    invoked again for the same candle frame in that block. ContextVar keeps
    caches isolated if callers explicitly enable multiple feature workers.
    """
    with _ADAPTER_INSTALL_LOCK:
        if getattr(factory, "_backtest_shared_calculation_adapter", None) == BACKTEST_SHARED_FEATURE_COMPUTATION_VERSION:
            return

        originals = {name: getattr(factory, name) for name in ("compute_ema", "compute_rsi", "compute_atr", "compute_adx", "compute_macd")}
        if not all(callable(original) for original in originals.values()):
            raise TypeError("production_feature_calculation_not_callable")
        for function_name, original in originals.items():

            def wrapper(*args, __name=function_name, __original=original, **kwargs):
                active = _active_shared_calculation.get()
                if active is None:
                    return __original(*args, **kwargs)
                # Production uses each wrapped function with one candle close/frame
                # per timeframe block. Parameters fully identify repeated calls
                # inside that isolated context.
                key = (__name, args[1:], tuple(sorted(kwargs.items())))
                cached = active["values"].get(key)
                if cached is not None:
                    active["hits"] += 1
                    return cached
                result = __original(*args, **kwargs)
                active["values"][key] = result
                active["misses"] += 1
                return result

            setattr(factory, function_name, wrapper)

        factory._backtest_shared_calculation_adapter = BACKTEST_SHARED_FEATURE_COMPUTATION_VERSION


@contextmanager
def _shared_calculation_scope(factory):
    _install_shared_calculation_adapter(factory)
    state: dict[str, Any] = {"values": {}, "hits": 0, "misses": 0}
    token = _active_shared_calculation.set(state)
    try:
        yield state
    finally:
        _active_shared_calculation.reset(token)


class PersistentFeatureBlockCache:
    """Exact v1 disk cache with bounded writes, rollback, and telemetry.

    Keep the old namespace, key and blob encoding. Write suspension is sticky
    for the run, but previously stored results remain readable.
    """

    def __init__(self, path: str, namespace: str, flush_every: int = 128, *, contract=None):
        self.path = str(path)
        self.namespace = namespace
        self.contract = contract
        self.flush_every = max(1, min(128, int(flush_every)))
        self._lock = Lock()
        self._pending: dict[str, bytes] = {}
        self._pending_bytes = 0
        self._conn: sqlite3.Connection | None = None
        self._disabled_reason: str | None = None
        self._write_stop_reason: str | None = None
        self._policy = storage_policy()
        self._budget = None
        self._filesystem = None
        self._last_check = -float("inf")
        self.hits = self.misses = self.writes = self.errors = 0
        self.skipped_writes = self.discarded_pending = 0
        self.lookup_seconds = self.decode_seconds = self.encode_seconds = self.flush_seconds = self.key_seconds = 0.0
        try:
            self._check_storage_locked(force=True)
            target = Path(self.path)
            if self._write_stop_reason:
                # Do not create a new cache when capacity is unavailable.
                if not target.is_file():
                    self._disabled_reason = self._write_stop_reason
                    return
                self._conn = sqlite3.connect(target.resolve().as_uri() + "?mode=ro",
                                             uri=True, timeout=2.0, check_same_thread=False)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(self.path, timeout=2.0, check_same_thread=False)
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=NORMAL")
                self._conn.execute("PRAGMA busy_timeout=2000")
                self._conn.execute("PRAGMA wal_autocheckpoint=1000")
                self._conn.execute("PRAGMA journal_size_limit=4194304")
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS feature_blocks (
                        namespace TEXT NOT NULL,
                        cache_key TEXT NOT NULL,
                        payload BLOB NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY(namespace, cache_key)
                    ) WITHOUT ROWID
                    """
                )
                self._conn.commit()
                # A second, SQLite-native backstop for main-file allocation.
                page_size = self._conn.execute("PRAGMA page_size").fetchone()[0]
                other = self._budget["other_cache_bytes"]
                page_limit = max(1, (self._policy["cache_budget_bytes"] - other) // page_size)
                self._conn.execute(f"PRAGMA max_page_count={page_limit}")
            self._conn.execute(f"PRAGMA cache_size=-{self._policy['sqlite_page_cache_kib']}")
        except Exception as exc:
            self._disabled_reason = f"{type(exc).__name__}:{exc}"
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @property
    def enabled(self) -> bool:
        return self._conn is not None

    def _suspend_locked(self, reason: str) -> None:
        if self._write_stop_reason is None:
            self._write_stop_reason = reason
        self.discarded_pending += len(self._pending)
        self._pending.clear()
        self._pending_bytes = 0

    def _check_storage_locked(self, *, force=False, prospective=0) -> None:
        if self._write_stop_reason:
            return
        now = time.monotonic()
        if not force and now - self._last_check < self._policy["check_interval_seconds"]:
            return
        self._last_check = now
        try:
            self._filesystem = run_storage_status(self.path, policy=self._policy)
            self._budget = cache_budget_status(self.path, policy=self._policy)
            # Include a conservative allocation/WAL allowance for the next
            # transaction. The budget is a soft total-file cap plus main-file
            # page limit, not a filesystem quota.
            reserve = 3 * prospective + 1024 * 1024
            if self._filesystem["cache_write_blockers"]:
                self._suspend_locked("filesystem_write_threshold")
            elif self._budget["budget_remaining_bytes"] < reserve:
                self._suspend_locked("cache_budget_reached")
            elif any(s.get("available_bytes", 0) < self._policy["min_free_bytes"] + reserve
                     for s in self._filesystem["filesystems"]):
                self._suspend_locked("filesystem_write_reserve")
        except Exception as exc:
            self.errors += 1
            self._suspend_locked(f"storage_probe_failed:{type(exc).__name__}:{exc}")

    def note_key_time(self, seconds: float) -> None:
        with self._lock:
            self.key_seconds += seconds

    def get(self, cache_key: str) -> dict[str, Any] | None:
        with self._lock:
            if self._conn is None:
                return None
            started = time.perf_counter()
            blob = self._pending.get(cache_key)
            if blob is None:
                try:
                    row = self._conn.execute(
                        "SELECT payload FROM feature_blocks WHERE namespace=? AND cache_key=?",
                        (self.namespace, cache_key),
                    ).fetchone()
                    blob = row[0] if row else None
                except Exception as exc:
                    self.errors += 1
                    self._suspend_locked(f"cache_read_failed:{type(exc).__name__}:{exc}")
                    self._disabled_reason = self._write_stop_reason
                    try:
                        self._conn.close()
                    except sqlite3.Error:
                        self.errors += 1
                    finally:
                        self._conn = None
                    blob = None
            self.lookup_seconds += time.perf_counter() - started
            if blob is None:
                self.misses += 1
                return None
        # Do not hold the SQLite lock during CPU-only decompression.
        started = time.perf_counter()
        try:
            value = pickle.loads(zlib.decompress(blob))
        except Exception:
            with self._lock:
                self.errors += 1
                self.misses += 1
                self.decode_seconds += time.perf_counter() - started
            return None
        with self._lock:
            self.hits += 1
            self.decode_seconds += time.perf_counter() - started
        return value

    def put(self, cache_key: str, payload: dict[str, Any]) -> None:
        with self._lock:
            if self._conn is None or self._write_stop_reason:
                self.skipped_writes += 1
                return
            self._check_storage_locked()
            if self._write_stop_reason:
                self.skipped_writes += 1
                return
        started = time.perf_counter()
        try:
            blob = zlib.compress(pickle.dumps(payload, protocol=5), level=3)
        except Exception:
            with self._lock:
                self.errors += 1
            return
        with self._lock:
            self.encode_seconds += time.perf_counter() - started
            if self._conn is None or self._write_stop_reason:
                self.skipped_writes += 1
                return
            if len(blob) > 4 * MIB:
                self.skipped_writes += 1
                return
            # Bound pending memory even if flushes fail or payloads grow.
            previous = self._pending.get(cache_key)
            self._pending_bytes += len(blob) - (len(previous) if previous else 0)
            self._pending[cache_key] = blob
            if len(self._pending) >= self.flush_every or self._pending_bytes >= 4 * MIB:
                self._flush_locked()

    def _flush_locked(self) -> None:
        if self._conn is None or not self._pending or self._write_stop_reason:
            return
        self._check_storage_locked(force=True, prospective=self._pending_bytes)
        if self._write_stop_reason:
            return
        started = time.perf_counter()
        try:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO feature_blocks(namespace, cache_key, payload) VALUES (?, ?, ?)",
                [(self.namespace, key, sqlite3.Binary(blob)) for key, blob in self._pending.items()],
            )
            self._conn.commit()
            self.writes += self._conn.total_changes - before
            self._pending.clear()
            self._pending_bytes = 0
        except Exception as exc:
            self.errors += 1
            try:
                self._conn.rollback()
            except sqlite3.Error:
                self.errors += 1
            # Cache is optional. Never retain an ever-growing failed batch.
            self._suspend_locked(f"cache_flush_failed:{type(exc).__name__}:{exc}")
        finally:
            self.flush_seconds += time.perf_counter() - started

    def diagnostics(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "path": self.path, "namespace": self.namespace, "namespace_contract": self.contract,
                "hits": self.hits, "misses": self.misses, "writes": self.writes,
                "pending_writes": len(self._pending), "pending_bytes": self._pending_bytes,
                "errors": self.errors, "disabled_reason": self._disabled_reason,
                "writes_enabled": self.enabled and self._write_stop_reason is None,
                "write_stop_reason": self._write_stop_reason,
                "skipped_writes": self.skipped_writes, "discarded_pending": self.discarded_pending,
                "budget": self._budget,
                "storage_write_blockers": (self._filesystem or {}).get("cache_write_blockers", []),
                "timings_seconds": {name: round(getattr(self, name + "_seconds"), 6)
                                    for name in ("key", "lookup", "decode", "encode", "flush")},
            }

    def close(self) -> None:
        with self._lock:
            self._flush_locked()
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    self.errors += 1
                finally:
                    self._conn = None


def _timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        parsed = datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _candle(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        source = row
    else:
        source = getattr(row, "__dict__", {})
    return {
        "timestamp": _timestamp(source.get("timestamp") or getattr(row, "timestamp", None)),
        "open": float(source.get("open", getattr(row, "open", 0.0))),
        "high": float(source.get("high", getattr(row, "high", 0.0))),
        "low": float(source.get("low", getattr(row, "low", 0.0))),
        "close": float(source.get("close", getattr(row, "close", 0.0))),
        "volume": float(source.get("volume", getattr(row, "volume", 0.0)) or 0.0),
    }


def production_cache_contract(factory) -> dict[str, Any]:
    source_path = Path(str(getattr(factory, "__file__", "")))
    source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest() if source_path.is_file() else "unknown"
    contract = {
        "cache_version": PERSISTENT_FEATURE_CACHE_VERSION,
        "shared_computation_version": BACKTEST_SHARED_FEATURE_COMPUTATION_VERSION,
        "production_source_sha256": source_digest,
        "snapshot_schema": getattr(factory, "SNAPSHOT_SCHEMA_VERSION", None),
        "feature_factory_version": getattr(factory, "FEATURE_FACTORY_VERSION", None),
        "market_snapshot_contract": getattr(factory, "MARKET_SNAPSHOT_CONTRACT_VERSION", None),
        "pandas_version": getattr(getattr(factory, "pd", None), "__version__", None),
        "numpy_version": getattr(getattr(factory, "np", None), "__version__", None),
    }
    return contract


def _production_cache_namespace(factory) -> str:
    return hashlib.sha256(
        json.dumps(production_cache_contract(factory), sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _persistent_block_key(symbol: str, timeframe: str, candles: list[dict[str, Any]]) -> str:
    candle_digest = hashlib.sha256(
        json.dumps(candles, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"{str(symbol).upper()}:{timeframe}:{candle_digest}"


class CanonicalCandleWindow:
    """One previous closed window per symbol/timeframe, not full-run history.

    LocalCandle and CandleBar are frozen in the actual local/sample feed;
    their OHLCV/timestamp scalars cannot change during replay. Keep strong
    references to guard against Python id reuse. Unknown/mutable rows always
    use the original normalization path. Copies prevent snapshot consumers
    from mutating memoized values.
    """

    _IMMUTABLE_TYPES = {
        ("datasets.local_dataset", "LocalCandle"),
        ("historical_feed", "CandleBar"),
    }

    def __init__(self):
        self.previous: dict[int, tuple[Any, dict[str, Any], bytes | None]] = {}
        self._lock = Lock()

    def prepare(self, rows, *, encode):
        with self._lock:
            return self._prepare_locked(rows, encode=encode)

    def _prepare_locked(self, rows, *, encode):
        next_window = {}
        candles = []
        encoded = []
        for row in rows:
            cls = type(row)
            immutable = (cls.__module__, cls.__name__) in self._IMMUTABLE_TYPES and bool(
                getattr(getattr(cls, "__dataclass_params__", None), "frozen", False)
            )
            cached = self.previous.get(id(row)) if immutable else None
            if cached is not None and cached[0] is row:
                candle, blob = cached[1], cached[2]
            else:
                candle, blob = _candle(row), None
            if encode and blob is None:
                blob = json.dumps(candle, sort_keys=True, separators=(",", ":")).encode("utf-8")
            if immutable:
                next_window[id(row)] = (row, candle, blob)
            candles.append(dict(candle))
            if encode:
                encoded.append(blob)
        self.previous = next_window
        return candles, encoded


def _canonical_window_key(symbol, timeframe, encoded):
    # Byte-for-byte equivalent to the old canonical JSON list, including
    # float formatting, Unicode escaping, NaN and negative zero.
    digest = hashlib.sha256(b"[" + b",".join(encoded) + b"]").hexdigest()
    return f"{str(symbol).upper()}:{timeframe}:{digest}"


def _timeframe_block(
    factory,
    timeframe: str,
    source_rows: list[Any],
    *,
    symbol: str = "UNKNOWN",
    persistent_cache: PersistentFeatureBlockCache | None = None,
    canonical_window: CanonicalCandleWindow | None = None,
) -> tuple[dict | None, dict | None, dict[str, Any]]:
    fetch_limit = int(factory.FETCH_WINDOWS[timeframe])
    emit_limit = int(factory.EMIT_WINDOWS[timeframe])
    key_started = time.perf_counter()
    cache_active = persistent_cache is not None and persistent_cache.enabled
    if canonical_window is None:
        candles = [_candle(row) for row in source_rows[-fetch_limit:]]
        encoded = None
    else:
        candles, encoded = canonical_window.prepare(source_rows[-fetch_limit:], encode=cache_active)
    calculation_diagnostics = {
        "persistent_hit": 0,
        "persistent_miss": 0,
        "shared_series_hits": 0,
        "shared_series_misses": 0,
    }
    metadata = {
        "provider": "backtest_local_dataset",
        "market": "futures_um",
        "stored_rows": len(source_rows),
        "first_timestamp": candles[0]["timestamp"] if candles else None,
        "last_timestamp": candles[-1]["timestamp"] if candles else None,
        "status": {
            "healthy": len(candles) >= fetch_limit,
            "reason_codes": [] if len(candles) >= fetch_limit else ["INSUFFICIENT_CANDLE_DATA"],
            "provider": "backtest_local_dataset",
            "market": "futures_um",
            "stored_rows": len(source_rows),
            "first_timestamp": candles[0]["timestamp"] if candles else None,
            "last_timestamp": candles[-1]["timestamp"] if candles else None,
            "has_min_rows": len(candles) >= fetch_limit,
            "gap_count": 0,
        },
    }
    quality = factory.build_timeframe_data_quality(
        timeframe=timeframe,
        limit=fetch_limit,
        candles=candles,
        metadata=metadata,
        fetch_error=None,
    )
    quality["source"] = "backtest_local_dataset"
    quality["closed_candles_only"] = True
    if len(candles) < fetch_limit:
        return (
            None,
            {"timeframe": timeframe, "error": "insufficient_candle_data", "data_quality": quality},
            calculation_diagnostics,
        )

    cache_key = None
    if cache_active:
        cache_key = (_canonical_window_key(symbol, timeframe, encoded) if encoded is not None
                     else _persistent_block_key(symbol, timeframe, candles))
        persistent_cache.note_key_time(time.perf_counter() - key_started)
    computed = persistent_cache.get(cache_key) if cache_key is not None else None
    if computed is not None:
        calculation_diagnostics["persistent_hit"] = 1
    else:
        if persistent_cache is not None and persistent_cache.enabled:
            calculation_diagnostics["persistent_miss"] = 1
        frame = factory.to_dataframe(candles)
        with _shared_calculation_scope(factory) as shared:
            indicators = factory.compute_indicators(frame)
            structure = factory.compute_structure(frame, indicators)
            price_action = factory.compute_price_action(frame, indicators, structure)
            volatility = factory.compute_volatility(frame, indicators)
            regime_inputs = factory.compute_regime_inputs(frame, indicators, structure, volatility)
        calculation_diagnostics["shared_series_hits"] = int(shared["hits"])
        calculation_diagnostics["shared_series_misses"] = int(shared["misses"])
        computed = {
            "indicators": indicators,
            "structure": structure,
            "price_action": price_action,
            "volatility": volatility,
            "regime_inputs": regime_inputs,
        }
        if cache_key is not None:
            persistent_cache.put(cache_key, computed)

    return {
        "timeframe": timeframe,
        "window_size": emit_limit,
        "fetch_window_size": fetch_limit,
        "data_quality": quality,
        "latest": factory.latest_candle_payload(candles),
        "candles": candles[-emit_limit:],
        **computed,
    }, None, calculation_diagnostics


def _rows_signature(source_rows: list[Any]) -> tuple[Any, ...]:
    """Identify immutable closed-candle input without scanning the full history."""
    if not source_rows:
        return (0,)
    first = _candle(source_rows[0])
    last = _candle(source_rows[-1])
    return (
        len(source_rows),
        first["timestamp"],
        last["timestamp"],
        last["open"],
        last["high"],
        last["low"],
        last["close"],
        last["volume"],
    )


def _assemble_market_snapshot(
    factory,
    symbol: str,
    blocks: dict[str, dict],
    qualities: dict[str, dict],
    missing: list[dict],
    timestamp=None,
) -> dict[str, Any]:
    symbol = factory.normalize_symbol(symbol)
    generated_at = _timestamp(timestamp or datetime.now(timezone.utc))
    quality = factory.aggregate_data_quality(qualities)
    quality["source"] = "backtest_local_dataset"
    quality["closed_candles_only"] = True
    quality["missing"] = missing

    return {
        "snapshot_meta": {
            "schema_version": factory.SNAPSHOT_SCHEMA_VERSION,
            "feature_factory_version": factory.FEATURE_FACTORY_VERSION,
            "generated_at": generated_at,
            "symbol": symbol,
            "contract_version": factory.MARKET_SNAPSHOT_CONTRACT_VERSION,
            "indicator_contract_version": factory.INDICATOR_CONTRACT_VERSION,
            "structure_contract_version": factory.STRUCTURE_CONTRACT_VERSION,
            "regime_inputs_contract_version": factory.REGIME_INPUTS_CONTRACT_VERSION,
            "multi_timeframe_context_contract_version": factory.MULTI_TIMEFRAME_CONTEXT_CONTRACT_VERSION,
            "backtest_adapter_version": BACKTEST_PRODUCTION_FEATURE_ADAPTER_VERSION,
        },
        "schema_version": factory.SNAPSHOT_SCHEMA_VERSION,
        "symbol": symbol,
        "snapshot_timestamp": generated_at,
        "source": "backtest_production_feature_factory",
        "v1_parity": factory.build_v1_parity_contract(),
        "data_quality": quality,
        "multi_timeframe_context": factory.build_multi_timeframe_context(blocks) if not missing else {},
        "timeframes": blocks,
    }


def default_persistent_feature_cache_path(dataset_id: int) -> str:
    root = Path(os.getenv(
        "BACKTEST_FEATURE_CACHE_ROOT",
        "/data/historical/binance/.backtest-feature-cache",
    ))
    return str(root / f"dataset-{max(0, int(dataset_id))}.sqlite3")


class ProductionFeatureSnapshotCache:
    """Reuse exact production timeframe outputs until their closed input changes."""

    def __init__(
        self,
        *,
        persistent_enabled: bool = False,
        persistent_path: str | None = None,
    ):
        # Load the module before worker threads start so import-time state stays
        # deterministic and only pure production calculations run in parallel.
        self.factory = load_production_module("feature_factory", "main")
        _install_shared_calculation_adapter(self.factory)
        self._timeframe_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._canonical_windows: dict[tuple[str, str], CanonicalCandleWindow] = {}
        self._lock = Lock()
        self._persistent_cache = (
            PersistentFeatureBlockCache(
                persistent_path or default_persistent_feature_cache_path(0),
                _production_cache_namespace(self.factory),
                contract=production_cache_contract(self.factory),
            )
            if persistent_enabled
            else None
        )

    def clear(self) -> None:
        with self._lock:
            self._timeframe_cache.clear()
            self._canonical_windows.clear()

    def build_market_snapshot_v2(
        self,
        symbol: str,
        timeframe_rows: dict[str, list[Any]],
        timestamp=None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        factory = self.factory
        symbol = factory.normalize_symbol(symbol)
        blocks: dict[str, dict] = {}
        qualities: dict[str, dict] = {}
        missing: list[dict] = []
        diagnostics = {
            "blocks_built": 0,
            "blocks_reused": 0,
            "compute_seconds": 0.0,
            "persistent_hits": 0,
            "persistent_misses": 0,
            "shared_series_hits": 0,
            "shared_series_misses": 0,
            "by_timeframe": {},
        }

        for timeframe in factory.TIMEFRAMES:
            rows = list(timeframe_rows.get(timeframe, []) or [])
            signature = _rows_signature(rows)
            cache_key = (symbol, timeframe)
            with self._lock:
                cached = self._timeframe_cache.get(cache_key)
                canonical_window = self._canonical_windows.get(cache_key)
                if canonical_window is None:
                    canonical_window = CanonicalCandleWindow()
                    self._canonical_windows[cache_key] = canonical_window

            if cached is not None and cached["signature"] == signature:
                block = cached["block"]
                error = cached["error"]
                calculation_diagnostics = {
                    "persistent_hit": 0,
                    "persistent_miss": 0,
                    "shared_series_hits": 0,
                    "shared_series_misses": 0,
                }
                reused = True
                elapsed = 0.0
            else:
                started_at = time.perf_counter()
                block, error, calculation_diagnostics = _timeframe_block(
                    factory,
                    timeframe,
                    rows,
                    symbol=symbol,
                    persistent_cache=self._persistent_cache,
                    canonical_window=canonical_window,
                )
                elapsed = time.perf_counter() - started_at
                reused = False
                with self._lock:
                    self._timeframe_cache[cache_key] = {
                        "signature": signature,
                        "block": block,
                        "error": error,
                    }

            diagnostics["compute_seconds"] += elapsed
            diagnostics["persistent_hits"] += int(calculation_diagnostics["persistent_hit"])
            diagnostics["persistent_misses"] += int(calculation_diagnostics["persistent_miss"])
            diagnostics["shared_series_hits"] += int(calculation_diagnostics["shared_series_hits"])
            diagnostics["shared_series_misses"] += int(calculation_diagnostics["shared_series_misses"])
            diagnostics["by_timeframe"][timeframe] = {
                "built": 0 if reused else 1,
                "reused": 1 if reused else 0,
                "compute_seconds": elapsed,
                **calculation_diagnostics,
            }
            if reused:
                diagnostics["blocks_reused"] += 1
            else:
                diagnostics["blocks_built"] += 1

            if error:
                missing.append(error)
                qualities[timeframe] = error["data_quality"]
            else:
                blocks[timeframe] = block
                qualities[timeframe] = block["data_quality"]

        return _assemble_market_snapshot(
            factory,
            symbol,
            blocks,
            qualities,
            missing,
            timestamp,
        ), diagnostics

    def persistent_diagnostics(self) -> dict[str, Any]:
        if self._persistent_cache is None:
            return {
                "enabled": False,
                "path": None,
                "hits": 0,
                "misses": 0,
                "writes": 0,
                "pending_writes": 0,
                "errors": 0,
                "disabled_reason": "disabled_by_config",
            }
        return self._persistent_cache.diagnostics()

    def close(self) -> None:
        if self._persistent_cache is not None:
            self._persistent_cache.close()


def build_market_snapshot_v2(symbol: str, timeframe_rows: dict[str, list[Any]], timestamp=None) -> dict[str, Any]:
    """Uncached compatibility entrypoint with the original adapter contract."""
    factory = load_production_module("feature_factory", "main")
    symbol = factory.normalize_symbol(symbol)
    blocks: dict[str, dict] = {}
    qualities: dict[str, dict] = {}
    missing: list[dict] = []

    for timeframe in factory.TIMEFRAMES:
        block, error, _ = _timeframe_block(
            factory,
            timeframe,
            list(timeframe_rows.get(timeframe, []) or []),
            symbol=symbol,
        )
        if error:
            missing.append(error)
            qualities[timeframe] = error["data_quality"]
        else:
            blocks[timeframe] = block
            qualities[timeframe] = block["data_quality"]

    return _assemble_market_snapshot(
        factory,
        symbol,
        blocks,
        qualities,
        missing,
        timestamp,
    )
