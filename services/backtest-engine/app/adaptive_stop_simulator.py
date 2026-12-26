from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any
from math import isfinite
from strategies.tradetower_portfolio_v21 import management as MG

PHASE18_ADAPTIVE_STOP_MODEL_VERSION = "phase18i_hf1_adaptive_stop_parity"
V21_TREND_STOP_VERSION = "phase19e33_trend_tp1_half_risk_v1"


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return float(default)
        return float(value)
    except Exception:
        return float(default)


@dataclass(frozen=True)
class AdaptiveStopConfig:
    enabled: bool = True
    version: str = PHASE18_ADAPTIVE_STOP_MODEL_VERSION

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "AdaptiveStopConfig":
        return cls(enabled=bool(config.get("adaptive_stop_enabled", True)))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def adaptive_stop_model_contract(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = AdaptiveStopConfig.from_config(config or {})
    if (config or {}).get("strategy_name") == "tradetower_portfolio_v21" and "tp1_half_risk" in MG.resolve(config).values():
        return {
            "version": V21_TREND_STOP_VERSION,
            "config": {"enabled": True, "mode": "tp1_half_risk", "global_adaptive_stop_enabled": cfg.enabled},
            "implemented_rules": {
                "scope": "configured entry sleeve trend_long or trend_short only",
                "sleeve_management": MG.resolve(config),
                "tp1_half_risk": "after actual TP1 fill, tighten existing remaining-size stop to halfway between original stop and actual entry",
                "tp2": "no additional change",
            },
            "safety_rules": ["never loosen the stop", "no new SL2 order", "next management cycle earliest stop evaluation", "existing stop-limit repricing/fallback retained"],
        }
    return {
        "version": PHASE18_ADAPTIVE_STOP_MODEL_VERSION,
        "config": cfg.to_dict(),
        "implemented_rules": {
            "tp1_half_risk": "after TP1, move SL to 50% of original risk",
            "tp2_breakeven": "after TP2, move SL to breakeven / entry price",
        },
        "safety_rules": [
            "never move a long stop downward",
            "never move a short stop upward",
            "do nothing when proposed stop is not more protective",
        ],
    }


def _is_improvement(*, side: str, current_stop: float, candidate_stop: float) -> bool:
    if side == "long":
        return float(candidate_stop) > float(current_stop)
    if side == "short":
        return float(candidate_stop) < float(current_stop)
    return False


def _half_risk_stop(*, side: str, entry: float, original_stop: float) -> float:
    entry = float(entry)
    original_stop = float(original_stop)
    if side == "long":
        # Example: entry 100, original stop 90 => 95
        return original_stop + ((entry - original_stop) * 0.5)
    if side == "short":
        # Example: entry 100, original stop 110 => 105
        return original_stop - ((original_stop - entry) * 0.5)
    raise ValueError(f"unsupported_position_side: {side}")


def _v21_trend_tp1_update(*, position: dict[str, Any], trigger_role: str, timestamp) -> dict[str, Any] | None:
    # Entry sleeve, not current regime. Apply only after the runner has recorded an actual TP1 fill.
    if str(trigger_role).lower() != "tp1" or "tp1" not in (position.get("partial_tp_filled") or []):
        return None
    side = str(position.get("side") or "").lower()
    sleeve = ((position.get("debug") or {}).get("v2") or {}).get("sleeve")
    if side not in ("long", "short") or sleeve != f"trend_{side}":
        return None
    entry = float(position["entry"])
    original_stop = float(position["original_stop"])
    current_stop = float(position["stop"])
    qty = float(position["qty"])
    if not all(isfinite(x) and x > 0 for x in (entry, original_stop, current_stop, qty)):
        raise ValueError("invalid V2.1 trend protective levels")
    if (side == "long" and original_stop >= entry) or (side == "short" and original_stop <= entry):
        raise ValueError("invalid V2.1 original stop direction")
    candidate = _half_risk_stop(side=side, entry=entry, original_stop=original_stop)
    improvement = _is_improvement(side=side, current_stop=current_stop, candidate_stop=candidate)
    return {
        "version": V21_TREND_STOP_VERSION,
        "action": "adaptive_stop_updated" if improvement else "skipped_not_improvement",
        "action_code": "v21_trend_tp1_half_risk",
        "policy": "V21_TREND_TP1_MOVE_STOP_TO_HALF_RISK",
        "trigger_role": "tp1", "side": side, "sleeve": sleeve,
        "position_id": position.get("position_id"),
        "entry": entry, "original_stop": original_stop, "old_stop": current_stop,
        "candidate_stop": candidate, "new_stop": candidate if improvement else current_stop,
        "remaining_size": qty,
        "timestamp": timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp),
    }


def build_adaptive_stop_update(
    *,
    position: dict[str, Any],
    trigger_role: str,
    timestamp,
    config: dict[str, Any],
) -> dict[str, Any] | None:
    if config.get("strategy_name") == "tradetower_portfolio_v21":
        if MG.position_profile(config, position) != "tp1_half_risk":
            return None
        return _v21_trend_tp1_update(position=position, trigger_role=trigger_role, timestamp=timestamp)
    cfg = AdaptiveStopConfig.from_config(config)
    if not cfg.enabled:
        return None

    role = str(trigger_role).lower()
    side = str(position["side"]).lower()
    current_stop = float(position["stop"])
    entry = float(position["entry"])
    original_stop = float(position.get("original_stop", position.get("initial_stop", current_stop)))

    if role == "tp1":
        candidate_stop = _half_risk_stop(side=side, entry=entry, original_stop=original_stop)
        policy = "TP1_MOVE_STOP_TO_HALF_RISK"
        action_code = "tp1_half_risk"
    elif role == "tp2":
        candidate_stop = entry
        policy = "TP2_MOVE_STOP_TO_BREAKEVEN"
        action_code = "tp2_breakeven"
    else:
        return None

    if not _is_improvement(side=side, current_stop=current_stop, candidate_stop=candidate_stop):
        return {
            "version": PHASE18_ADAPTIVE_STOP_MODEL_VERSION,
            "action": "skipped_not_improvement",
            "action_code": action_code,
            "policy": policy,
            "trigger_role": role,
            "side": side,
            "entry": entry,
            "original_stop": original_stop,
            "current_stop": current_stop,
            "candidate_stop": candidate_stop,
            "new_stop": current_stop,
            "timestamp": timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp),
        }

    return {
        "version": PHASE18_ADAPTIVE_STOP_MODEL_VERSION,
        "action": "adaptive_stop_updated",
        "action_code": action_code,
        "policy": policy,
        "trigger_role": role,
        "side": side,
        "entry": entry,
        "original_stop": original_stop,
        "old_stop": current_stop,
        "candidate_stop": candidate_stop,
        "new_stop": candidate_stop,
        "remaining_size": float(position.get("qty") or 0.0),
        "timestamp": timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp),
    }
