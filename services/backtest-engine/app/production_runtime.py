from __future__ import annotations

import importlib.util
import os
import sys
from threading import RLock
from pathlib import Path
from types import ModuleType


PRODUCTION_ROOT = Path(os.getenv("BACKTEST_PRODUCTION_SOURCE_ROOT", "/app/production"))
PRODUCTION_PARITY_RUNTIME_VERSION = "production_source_runtime_v1"
_MODULE_LOCK = RLock()
_LOADED: dict[tuple[str, str], ModuleType] = {}


def _service_dir(service: str) -> Path:
    path = PRODUCTION_ROOT / service
    if not path.is_dir():
        raise RuntimeError(f"production_reference_missing:{service}:{path}")
    value = str(path)
    if value not in sys.path:
        sys.path.append(value)
    return path


def load_production_module(service: str, module_name: str) -> ModuleType:
    # The old lru_cache did not serialize concurrent cache misses. Inserting a
    # module into sys.modules before exec_module is necessary for imports, but
    # callers must never receive that partially initialized module.
    key = (service, module_name)
    with _MODULE_LOCK:
        if key in _LOADED:
            return _LOADED[key]
        directory = _service_dir(service)
        source = directory / f"{module_name}.py"
        if not source.is_file():
            raise RuntimeError(f"production_module_missing:{service}:{module_name}")

        alias = f"tradetower_production_{service}_{module_name}".replace("-", "_")
        # A re-entrant request back into this loader while the same module is
        # initializing is unsafe. Normal Python imports can use sys.modules.
        if alias in sys.modules:
            raise RuntimeError(f"production_module_initializing_or_alias_conflict:{alias}")
        spec = importlib.util.spec_from_file_location(alias, source)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"production_module_load_failed:{service}:{module_name}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[alias] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            # A failed import must not poison subsequent retries.
            if sys.modules.get(alias) is module:
                del sys.modules[alias]
            raise
        _LOADED[key] = module
        return module


def production_runtime_contract() -> dict:
    return {
        "version": PRODUCTION_PARITY_RUNTIME_VERSION,
        "root": str(PRODUCTION_ROOT),
        "policy": "exact production source copied into backtest image; production services remain untouched",
        "services": [
            "feature_factory",
            "candidate_filter",
            "strategy_engine",
            "risk_engine",
            "trade_guardian",
        ],
    }
