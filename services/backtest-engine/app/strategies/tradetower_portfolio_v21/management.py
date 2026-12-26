"""Versioned, entry-sleeve-scoped V2.1 research management profiles.

No strategy P&L feedback, no classifier changes. Legacy global trend setting is
accepted for old runs; explicit sleeve keys override it. Profiles are exclusive
for controlled ablations, not arbitrary combinations.
"""
from strategies.tradetower_portfolio_v2.core import SLEEVES

VERSION = "phase19e35e_sleeve_management_v1"
REFERENCE_ENTRY = "channel_break_24h_expansion"
CHANNEL_MODES = ("channel_break_24h", REFERENCE_ENTRY)
LEGACY_MODES = ("fixed", "tp1_half_risk")


def allowed_profiles(sleeve):
    return ("fixed", "fast_stop_fallback") + (
        ("tp1_half_risk", "tp_runner_30_30_40") if sleeve in ("trend_long", "trend_short") else ()
    ) + (("atr_floor_1_5",) if sleeve == "trend_long" else ())


def resolve(config):
    """Return canonical six-sleeve map; caller validates first."""
    legacy = config.get("v21_trend_management", "fixed")
    overrides = config.get("v21_sleeve_management", {})
    return {
        sleeve: overrides.get(sleeve, legacy if sleeve.startswith("trend_") else "fixed")
        for sleeve in SLEEVES
    }


def active(config, sleeve):
    return config.get("v2_sleeve", "all") in ("all", sleeve)


def errors(config):
    legacy = config.get("v21_trend_management", "fixed")
    if legacy not in LEGACY_MODES:
        return ["invalid_v21_trend_management"]
    overrides = config.get("v21_sleeve_management", {})
    if not isinstance(overrides, dict):
        return ["v21_sleeve_management_must_be_object"]
    for sleeve, profile in overrides.items():
        if sleeve not in SLEEVES or profile not in allowed_profiles(sleeve):
            return [f"invalid_v21_sleeve_management:{sleeve}"]
    policies = resolve(config)
    mode = config.get("v21_trend_long_mode", REFERENCE_ENTRY)
    result = []
    if active(config, "trend_long") and policies["trend_long"] == "atr_floor_1_5" and mode not in CHANNEL_MODES:
        result.append("v21_atr_floor_requires_channel_trend_long")
    if config.get("v21_entry_timeframe", "1h") != "1h" and any(
        active(config, sleeve) and policies[sleeve] == "tp1_half_risk"
        for sleeve in ("trend_long", "trend_short")
    ):
        result.append("v21_trend_management_requires_hourly_entry")
    return result


def position_profile(config, position):
    if config.get("strategy_name") != "tradetower_portfolio_v21":
        return "fixed"
    sleeve = ((position.get("debug") or {}).get("v2") or {}).get("sleeve")
    return resolve(config).get(sleeve, "fixed")


def tp_config(config, position):
    """Use identical tranche quantities at protective order creation and fills."""
    if position_profile(config, position) == "tp_runner_30_30_40":
        return {**config, "tp1_close_pct": 30.0, "tp2_close_pct": 30.0, "tp3_close_pct": 40.0}
    return config


def tp_allocations(config):
    return {sleeve: ([30.0, 30.0, 40.0] if profile == "tp_runner_30_30_40" else [50.0, 30.0, 20.0])
            for sleeve, profile in resolve(config).items()}
