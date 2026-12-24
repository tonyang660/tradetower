
from __future__ import annotations

from typing import Any
from copy import deepcopy

from strategies.config_loader import metadata_payload, merge_config_defaults
from strategies.base import StrategyMetadata
from strategies.experimental.volatility_breakout_v1.strategy import VolatilityBreakoutV1Strategy
from strategies.mean_reversion_v1.strategy import MeanReversionV1Strategy
from strategies.regime_adaptive_v1.strategy import RegimeAdaptiveV1Strategy
from strategies.tradetower_baseline_v1.strategy import TradeTowerBaselineV1Strategy
from strategies.trend_following_v1.strategy import TrendFollowingV1Strategy
from strategies.tradetower_portfolio_v2.strategy import TradeTowerPortfolioV2Strategy
from strategies.tradetower_portfolio_v21.strategy import TradeTowerPortfolioV21Strategy


_STRATEGY_FACTORIES = {
    "tradetower_baseline_v1": TradeTowerBaselineV1Strategy,
    "trend_following_v1": TrendFollowingV1Strategy,
    "tradetower_portfolio_v2": TradeTowerPortfolioV2Strategy,
    "tradetower_portfolio_v21": TradeTowerPortfolioV21Strategy,
    "mean_reversion_v1": MeanReversionV1Strategy,
    "regime_adaptive_v1": RegimeAdaptiveV1Strategy,
    "volatility_breakout_v1": VolatilityBreakoutV1Strategy,

    # Compatibility aliases.
    "phase14a_baseline": TradeTowerBaselineV1Strategy,
    "baseline": TradeTowerBaselineV1Strategy,
}

_CANONICAL_NAMES = {
    "phase14a_baseline": "tradetower_baseline_v1",
    "baseline": "tradetower_baseline_v1",
}


def canonical_strategy_name(strategy_name: str | None) -> str:
    key = str(strategy_name or "tradetower_baseline_v1").strip()
    return _CANONICAL_NAMES.get(key, key)


def list_strategies(include_details: bool = True) -> list[dict[str, Any]]:
    seen: set[str] = set()
    items: list[dict[str, Any]] = []

    for name, factory in _STRATEGY_FACTORIES.items():
        metadata = factory.metadata
        canonical = metadata.name
        if canonical in seen:
            continue
        seen.add(canonical)

        item = deepcopy(metadata.to_dict())
        if include_details:
            item.update(metadata_payload(canonical))
        # metadata_payload may expose a manifest object under "version".
        # Keep the executable version explicit for clients.
        item["runtime_version"] = metadata.version
        items.append(item)

    return sorted(items, key=lambda item: (item["family"], item["name"]))


def build_strategy(strategy_name: str | None, config: dict[str, Any] | None = None):
    canonical = canonical_strategy_name(strategy_name)
    factory = _STRATEGY_FACTORIES.get(canonical)
    if factory is None:
        raise ValueError(f"unknown_strategy:{strategy_name}")

    merged_config = merge_config_defaults(canonical, config or {})
    return factory(merged_config)


def get_strategy_metadata(strategy_name: str | None) -> StrategyMetadata:
    canonical = canonical_strategy_name(strategy_name)
    factory = _STRATEGY_FACTORIES.get(canonical)
    if factory is None:
        raise ValueError(f"unknown_strategy:{canonical}")
    return factory.metadata


def get_strategy_detail(strategy_name: str | None) -> dict[str, Any]:
    canonical = canonical_strategy_name(strategy_name)
    metadata = get_strategy_metadata(canonical)
    return {
        **deepcopy(metadata.to_dict()),
        **metadata_payload(canonical),
        "runtime_version": metadata.version,
    }
