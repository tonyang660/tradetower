from __future__ import annotations

from time import monotonic
from typing import Any

from config import EVALUATOR_BASE_URL
from http_client import get_json
from time_utils import iso_now

POSITIONS_ORDERS_V2_VERSION = "dp1b_account_history_verified_positions_orders"
LIFECYCLE_VERSION = "dp1b_account_bound_position_lifecycle"

# All five bounded page sources now carry an actual row-level account_id.
# Never stamp the requested account onto an unverified upstream row.
PAGE_ITEM_KEYS = {
    "open_positions": ("positions", "items"),
    "recent_positions": ("items",),
    "open_orders": ("items",),
    "executed_orders": ("items",),
    "recent_position_lifecycles": ("items",),
}


def _ownership_error(source: str, payload: dict, account_id: int) -> str | None:
    expected = str(account_id)
    if str(payload.get("account_id")) != expected:
        return "upstream_account_mismatch_or_missing"
    if source in PAGE_ITEM_KEYS:
        rows = next((payload[key] for key in PAGE_ITEM_KEYS[source] if isinstance(payload.get(key), list)), None)
        if rows is None:
            return "upstream_items_missing"
        if any(not isinstance(row, dict) or str(row.get("account_id")) != expected for row in rows):
            return "upstream_row_account_mismatch_or_missing"
        if source == "recent_position_lifecycles":
            for row in rows:
                events = row.get("events")
                if not isinstance(events, list) or any(
                    not isinstance(event, dict) or str(event.get("account_id")) != expected
                    or event.get("position_id") != row.get("position_id")
                    for event in events
                ):
                    return "upstream_preview_position_mismatch"
    if source == "open_positions":
        account_status = payload.get("account_status")
        if account_status is not None and (
            not isinstance(account_status, dict) or str(account_status.get("account_id")) != expected
        ):
            return "upstream_account_status_mismatch"
    if source == "position_lifecycle":
        position = payload.get("position")
        timeline = payload.get("timeline")
        if not isinstance(position, dict) or str(position.get("account_id")) != expected:
            return "upstream_detail_account_mismatch"
        if position.get("position_id") != payload.get("position_id"):
            return "upstream_detail_position_mismatch"
        if not isinstance(timeline, list) or any(
            not isinstance(event, dict) or str(event.get("account_id")) != expected
            or event.get("position_id") != position.get("position_id")
            for event in timeline
        ):
            return "upstream_timeline_position_mismatch"
    return None


def _safe_get(source: str, path: str, params: dict[str, Any], timeout: float = 8):
    payload, status_code, error = get_json(f"{EVALUATOR_BASE_URL}{path}", params=params, timeout=timeout)
    message = None
    if error:
        message = str(error)[:256]
    elif status_code != 200:
        message = str(payload.get("error", "upstream_http_error") if isinstance(payload, dict) else "upstream_http_error")[:256]
    elif not isinstance(payload, dict):
        message = "non_dict_payload"
    elif payload.get("ok") is not True:
        message = str(payload.get("error", "upstream_reported_failure"))[:256]
    elif (ownership_error := _ownership_error(source, payload, params["account_id"])) is not None:
        message = ownership_error
    elif path.startswith("/positions/lifecycle") and (
        payload.get("position_lifecycle_version") != LIFECYCLE_VERSION
        or str(payload.get("account_id")) != str(params["account_id"])
    ):
        message = "incompatible_evaluator_lifecycle_response"
    elif "position_id" in params and str(payload.get("position_id")) != str(params["position_id"]):
        message = "upstream_position_mismatch"
    elif path.endswith("/lifecycle/event") and (
        payload.get("source") != params["source"] or str(payload.get("event_id")) != str(params["event_id"])
    ):
        message = "upstream_event_mismatch"
    if message is not None:
        return None, {"source": source, "path": path, "status_code": status_code, "error": message}
    return payload, None


def _items(payload, primary="items", alternate=None):
    if not isinstance(payload, dict):
        return []
    for key in (primary, alternate):
        if key and isinstance(payload.get(key), list):
            return payload[key]
    return []


def get_positions_orders_v2(account_id: int, recent_limit: int = 20, executed_limit: int = 50, lifecycle_limit: int = 10) -> dict[str, Any]:
    # Don't queue multiple 30-second reads behind a busy single-threaded evaluator.
    deadline = monotonic() + 25
    errors = []
    services = {}
    payloads = {}
    for source, path, params in (
        ("open_positions", "/positions/open", {"refresh": "true"}),
        ("recent_positions", "/positions/recent", {"limit": recent_limit}),
        ("open_orders", "/orders/open", {}),
        ("executed_orders", "/orders/executed", {"limit": executed_limit}),
        ("recent_position_lifecycles", "/positions/lifecycles/recent", {"limit": lifecycle_limit}),
    ):
        remaining = deadline - monotonic()
        if remaining <= 0:
            payload, error = None, {"source": source, "path": path, "status_code": None, "error": "page_request_budget_exhausted"}
        else:
            payload, error = _safe_get(source, path, {"account_id": account_id, **params}, timeout=min(16 if source == "open_positions" else 8, remaining))
        if error:
            errors.append(error)
            # Transport failure usually means evaluator is unreachable or busy.
            # Don't send four more requests to the same blocked single-threaded process.
            if error["status_code"] is None:
                deadline = monotonic()
        services[source] = {"ok": error is None, "error": error}
        payloads[source] = payload

    open_payload = payloads["open_positions"] or {}
    preview_payload = payloads["recent_position_lifecycles"] or {}
    open_positions = _items(open_payload, "positions", "items")
    recent_positions = _items(payloads["recent_positions"])
    open_orders = _items(payloads["open_orders"])
    executed_orders = _items(payloads["executed_orders"])
    recent_lifecycles = _items(preview_payload)

    return {
        "ok": not errors, "partial": bool(errors),
        "positions_orders_v2_version": POSITIONS_ORDERS_V2_VERSION,
        "account_id": account_id, "generated_at": iso_now(),
        "open_positions": open_positions,
        "recent_closed_positions": recent_positions,
        "open_orders": open_orders,
        "executed_orders": executed_orders,
        "recent_position_lifecycles": recent_lifecycles,
        "lifecycle_preview": preview_payload.get("preview"),
        "account_status": open_payload.get("account_status"),
        "pricing_errors": open_payload.get("pricing_errors", []),
        "counts": {
            "open_positions": len(open_positions),
            "recent_closed_positions": len(recent_positions),
            "open_orders": len(open_orders),
            "executed_orders": len(executed_orders),
            "recent_position_lifecycles": len(recent_lifecycles),
        },
        "services": services, "errors": errors,
    }


def _detail_response(account_id, position_id, source, path, params, response_key):
    payload, error = _safe_get(source, path, {"account_id": account_id, "position_id": position_id, **params})
    result = {
        "ok": error is None, "positions_orders_v2_version": POSITIONS_ORDERS_V2_VERSION,
        "account_id": account_id, "position_id": position_id, "generated_at": iso_now(),
    }
    if error:
        result["error"] = error
        status = error.get("status_code")
        return result, status if status in (400, 404, 429, 503) else 502
    result[response_key] = payload
    return result, 200


def get_position_lifecycle_v2(account_id: int, position_id: int, limit: int = 50, offset: int = 0):
    return _detail_response(account_id, position_id, "position_lifecycle", "/positions/lifecycle",
                            {"limit": limit, "offset": offset}, "lifecycle")


def get_position_lifecycle_event_v2(account_id: int, position_id: int, source: str, event_id: int):
    return _detail_response(account_id, position_id, "position_lifecycle_event", "/positions/lifecycle/event",
                            {"source": source, "event_id": event_id}, "event")
