from __future__ import annotations

from urllib.parse import parse_qs
import psycopg

from analytics_read_budget import AnalyticsBudgetExceeded, strategy_read_budget
from strategy_analytics_v2 import (
    STRATEGY_ANALYTICS_V2_VERSION, bounded_limit, bounded_cycle_limit,
    get_strategy_analytics_v2_bundle, get_strategy_analytics_v2_regimes,
    get_strategy_analytics_v2_risk_rejections, get_strategy_analytics_v2_score_buckets,
    get_strategy_analytics_v2_score_components, get_strategy_analytics_v2_setups,
    get_strategy_analytics_v2_summary, get_strategy_analytics_v2_symbols,
)

ROUTE_PREFIX = "/strategy-analytics/v2"
STRATEGY_ANALYTICS_V2_ROUTES = {
    ROUTE_PREFIX, *(ROUTE_PREFIX + "/" + name for name in (
        "summary", "regimes", "setups", "score-buckets", "symbols",
        "score-components", "risk-rejections",
    )),
}


def handle_strategy_analytics_v2_get(handler, parsed) -> bool:
    if parsed.path not in STRATEGY_ANALYTICS_V2_ROUTES:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = int(query.get("account_id", ["1"])[0])
        if not 1 <= account_id <= 2147483647:
            raise ValueError("invalid_account_id")
        limit = bounded_limit(int(query.get("limit", ["500"])[0]))
        cycle_limit = bounded_cycle_limit(int(query.get("cycle_limit", ["100"])[0]))
    except (TypeError, ValueError):
        handler._send_json({"ok": False, "error": "invalid_strategy_parameters",
                            "strategy_analytics_v2_version": STRATEGY_ANALYTICS_V2_VERSION}, status=400)
        return True
    try:
        with strategy_read_budget():
            if parsed.path == ROUTE_PREFIX:
                payload = get_strategy_analytics_v2_bundle(account_id, limit, cycle_limit)
                status = 200 if any(payload["sections"].values()) else 503
            else:
                name = parsed.path.rsplit("/", 1)[-1]
                funcs = {
                    "summary": (get_strategy_analytics_v2_summary, limit),
                    "regimes": (get_strategy_analytics_v2_regimes, limit),
                    "setups": (get_strategy_analytics_v2_setups, limit),
                    "score-buckets": (get_strategy_analytics_v2_score_buckets, limit),
                    "symbols": (get_strategy_analytics_v2_symbols, limit),
                    "score-components": (get_strategy_analytics_v2_score_components, cycle_limit),
                    "risk-rejections": (get_strategy_analytics_v2_risk_rejections, cycle_limit),
                }
                func, arg = funcs[name]
                payload = func(account_id, arg)
                status = 200 if payload.get("ok") else 503
    except (AnalyticsBudgetExceeded, psycopg.errors.QueryCanceled):
        payload, status = {"ok": False, "account_id": account_id, "error": "strategy_read_timeout"}, 503
    except psycopg.Error:
        handler.log_error("Strategy Analytics read failed")
        payload, status = {"ok": False, "account_id": account_id, "error": "strategy_database_error"}, 503
    payload.setdefault("strategy_analytics_v2_version", STRATEGY_ANALYTICS_V2_VERSION)
    handler._send_json(payload, status=status)
    return True
