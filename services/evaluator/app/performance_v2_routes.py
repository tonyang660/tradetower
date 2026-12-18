from __future__ import annotations

from urllib.parse import parse_qs
import psycopg
from analytics_read_budget import AnalyticsBudgetExceeded, strategy_read_budget
from performance_equity_window import DEFAULT_EQUITY_POINTS, DEFAULT_RANGE_DAYS, validate_equity_window
from performance_v2 import (
    PERFORMANCE_V2_VERSION, bounded_position_limit,
    get_performance_v2, get_performance_v2_equity,
    get_performance_v2_positions, get_performance_v2_summary,
)

PERFORMANCE_V2_ROUTES = {"/performance/v2", "/performance/v2/summary",
                         "/performance/v2/positions", "/performance/v2/equity"}

def handle_performance_v2_get(handler, parsed) -> bool:
    if parsed.path not in PERFORMANCE_V2_ROUTES:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = int(query.get("account_id", ["1"])[0])
        if not 1 <= account_id <= 2147483647:
            raise ValueError("invalid_account")
        limit = bounded_position_limit(int(query.get("limit", ["500"])[0]))
        range_days, equity_limit = validate_equity_window(
            int(query.get("range_days", [str(DEFAULT_RANGE_DAYS)])[0]),
            int(query.get("equity_limit", [str(DEFAULT_EQUITY_POINTS)])[0]),
        )
        include = query.get("include_positions", ["true"])[0].lower()
        if include not in ("true", "false"):
            raise ValueError("invalid_include_positions")
    except (ValueError, TypeError):
        handler._send_json({"ok": False, "error": "invalid_performance_parameters",
                            "performance_v2_version": PERFORMANCE_V2_VERSION}, status=400)
        return True

    try:
        with strategy_read_budget(22):
            if parsed.path == "/performance/v2":
                payload = get_performance_v2(account_id, limit, equity_limit, range_days, include == "true")
                status = 200 if any(payload["sections"].values()) else 503
            elif parsed.path == "/performance/v2/summary":
                payload, status = get_performance_v2_summary(account_id, limit), 200
            elif parsed.path == "/performance/v2/positions":
                payload, status = get_performance_v2_positions(account_id, limit), 200
            else:
                payload, status = get_performance_v2_equity(account_id, equity_limit, range_days), 200
    except (AnalyticsBudgetExceeded, psycopg.errors.QueryCanceled):
        payload, status = {"ok": False, "error": "performance_read_timeout"}, 503
    except psycopg.Error:
        handler.log_error("Performance V2 read failed")
        payload, status = {"ok": False, "error": "performance_database_error"}, 503
    payload.setdefault("performance_v2_version", PERFORMANCE_V2_VERSION)
    payload.setdefault("account_id", account_id)
    handler._send_json(payload, status=status)
    return True
