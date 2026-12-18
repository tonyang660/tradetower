from __future__ import annotations

from threading import BoundedSemaphore
from urllib.parse import parse_qs

from strategy_analytics_page_v2 import STRATEGY_ANALYTICS_PAGE_V2_VERSION, get_strategy_analytics_page_v2

STRATEGY_ANALYTICS_PAGE_V2_ROUTES = {"/dashboard/v2/strategy-analytics-page"}
# DP1C Evaluator shares one heavy analytics lane. Do not queue duplicate page reads.
_strategy_slot = BoundedSemaphore(1)


def handle_strategy_analytics_page_v2_get(handler, parsed) -> bool:
    if parsed.path not in STRATEGY_ANALYTICS_PAGE_V2_ROUTES:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = int(query.get("account_id", ["1"])[0])
        limit = int(query.get("limit", ["500"])[0])
        cycle_limit = int(query.get("cycle_limit", ["100"])[0])
        if not 1 <= account_id <= 2147483647 or not 1 <= limit <= 2000 or not 1 <= cycle_limit <= 200:
            raise ValueError("out_of_range")
    except (TypeError, ValueError):
        handler._send_json({"ok": False, "error": "invalid_strategy_parameters",
                            "strategy_analytics_page_v2_version": STRATEGY_ANALYTICS_PAGE_V2_VERSION}, status=400)
        return True
    if not _strategy_slot.acquire(blocking=False):
        handler._send_json({"ok": False, "error": "strategy_analytics_busy",
                            "account_id": account_id,
                            "strategy_analytics_page_v2_version": STRATEGY_ANALYTICS_PAGE_V2_VERSION}, status=429)
        return True
    try:
        result = get_strategy_analytics_page_v2(account_id, limit, cycle_limit)
        upstream_busy = any(e.get("status_code") == 429 for e in result["errors"])
        handler._send_json(result, status=200 if any(result["sections"].values()) else (429 if upstream_busy else 503))
    finally:
        _strategy_slot.release()
    return True
