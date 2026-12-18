from __future__ import annotations

from threading import BoundedSemaphore, Lock
from urllib.parse import parse_qs

from positions_orders_v2 import (
    POSITIONS_ORDERS_V2_VERSION, get_position_lifecycle_v2,
    get_positions_orders_v2, get_position_lifecycle_event_v2,
)

POSITIONS_ORDERS_V2_ROUTES = {
    "/dashboard/v2/positions-orders",
    "/dashboard/v2/positions-orders/lifecycle",
    "/dashboard/v2/positions-orders/lifecycle/event",
}
# Bound DP1A read work without changing evaluator's ingestion concurrency.
_slots = BoundedSemaphore(2)
_active = set()
_active_lock = Lock()


def _int(query, key, default, low, high):
    value = int(query.get(key, [default])[0])
    if not low <= value <= high:
        raise ValueError(f"{key}_out_of_range")
    return value


def handle_positions_orders_v2_get(handler, parsed) -> bool:
    if parsed.path not in POSITIONS_ORDERS_V2_ROUTES:
        return False

    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = _int(query, "account_id", 1, 1, 2147483647)
        if parsed.path == "/dashboard/v2/positions-orders":
            args = (
                account_id, _int(query, "recent_limit", 20, 1, 100),
                _int(query, "executed_limit", 50, 1, 100),
                _int(query, "lifecycle_limit", 10, 1, 25),
            )
            work = get_positions_orders_v2
            kind = "page"
        else:
            position_id = _int(query, "position_id", None, 1, 2147483647)
            kind = "detail"
            if parsed.path.endswith("/event"):
                source = query.get("source", [""])[0]
                if source not in {"position_events", "execution_reports", "evaluator_events"}:
                    raise ValueError("invalid_source")
                args = (account_id, position_id, source, _int(query, "event_id", None, 1, 9223372036854775807))
                work = get_position_lifecycle_event_v2
            else:
                args = (account_id, position_id, _int(query, "limit", 50, 1, 100),
                        _int(query, "offset", 0, 0, 10000))
                work = get_position_lifecycle_v2
    except (ValueError, TypeError):
        handler._send_json({"ok": False, "error": "invalid_positions_orders_parameters",
                            "positions_orders_v2_version": POSITIONS_ORDERS_V2_VERSION}, status=400)
        return True

    key = (account_id, kind)
    with _active_lock:
        acquired = key not in _active and _slots.acquire(blocking=False)
        if acquired:
            _active.add(key)
    if not acquired:
        handler._send_json({"ok": False, "error": "positions_orders_busy",
                            "positions_orders_v2_version": POSITIONS_ORDERS_V2_VERSION,
                            "account_id": account_id}, status=429)
        return True
    try:
        result = work(*args)
        if kind == "page":
            # Partial sections remain usable; total upstream failure is not success.
            status = 200 if any(service["ok"] for service in result["services"].values()) else 503
            handler._send_json(result, status=status)
        else:
            payload, status = result
            handler._send_json(payload, status=status)
    finally:
        with _active_lock:
            _active.remove(key)
            _slots.release()
    return True
