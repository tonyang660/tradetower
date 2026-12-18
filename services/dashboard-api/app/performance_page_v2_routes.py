from __future__ import annotations

from threading import BoundedSemaphore
from urllib.parse import parse_qs
from performance_page_v2 import PERFORMANCE_PAGE_V2_VERSION, get_performance_page_v2

PERFORMANCE_PAGE_V2_ROUTES = {"/dashboard/v2/performance-page"}
_performance_slot = BoundedSemaphore(1)

def handle_performance_page_v2_get(handler, parsed) -> bool:
    if parsed.path not in PERFORMANCE_PAGE_V2_ROUTES:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = int(query.get("account_id", ["1"])[0])
        limit = int(query.get("limit", ["500"])[0])
        equity_limit = int(query.get("equity_limit", ["600"])[0])
        range_days = int(query.get("range_days", ["30"])[0])
        if (not 1 <= account_id <= 2147483647 or not 1 <= limit <= 2000
            or not 8 <= equity_limit <= 10000 or range_days not in (7, 30, 90, 180, 365)):
            raise ValueError("out_of_range")
    except (ValueError, TypeError):
        handler._send_json({"ok": False, "error": "invalid_performance_parameters",
                            "performance_page_v2_version": PERFORMANCE_PAGE_V2_VERSION}, status=400)
        return True
    if not _performance_slot.acquire(blocking=False):
        handler._send_json({"ok": False, "error": "performance_busy", "account_id": account_id,
                            "performance_page_v2_version": PERFORMANCE_PAGE_V2_VERSION}, status=429)
        return True
    try:
        result = get_performance_page_v2(account_id, limit, equity_limit, range_days)
        upstream_busy = any(e.get("status_code") == 429 for e in result["errors"])
        status = 200 if any(result["sections"].values()) else (429 if upstream_busy else 503)
        handler._send_json(result, status=status)
    finally:
        _performance_slot.release()
    return True
