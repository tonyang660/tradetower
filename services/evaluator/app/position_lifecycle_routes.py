from __future__ import annotations

from urllib.parse import parse_qs

import psycopg

from position_lifecycle import (
    POSITION_LIFECYCLE_VERSION, MAX_OFFSET, MAX_PAGE_SIZE,
    build_position_lifecycle, build_recent_position_lifecycles, get_raw_lifecycle_event,
)

POSITION_LIFECYCLE_ROUTES = {
    "/positions/lifecycle", "/positions/lifecycles/recent", "/positions/lifecycle/event",
}


def _int(query, key, default, low, high):
    value = int(query.get(key, [default])[0])
    if not low <= value <= high:
        raise ValueError(f"{key}_out_of_range")
    return value


def handle_position_lifecycle_get(handler, parsed) -> bool:
    if parsed.path not in POSITION_LIFECYCLE_ROUTES:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = _int(query, "account_id", 1, 1, 2147483647)
        if parsed.path == "/positions/lifecycles/recent":
            limit = _int(query, "limit", 10, 1, 25)
            payload = build_recent_position_lifecycles(account_id, limit)
        else:
            position_id = _int(query, "position_id", None, 1, 2147483647)
            if parsed.path == "/positions/lifecycle/event":
                source = query.get("source", [""])[0]
                if source not in {"position_events", "execution_reports", "evaluator_events"}:
                    raise ValueError("invalid_source")
                event_id = _int(query, "event_id", None, 1, 9223372036854775807)
                payload = get_raw_lifecycle_event(account_id, position_id, source, event_id)
            else:
                limit = _int(query, "limit", 50, 1, MAX_PAGE_SIZE)
                offset = _int(query, "offset", 0, 0, MAX_OFFSET)
                payload = build_position_lifecycle(account_id, position_id, limit, offset)
        status = 200 if payload.get("ok") else 404
    except (ValueError, TypeError):
        payload, status = {"ok": False, "error": "invalid_lifecycle_parameters"}, 400
    except psycopg.errors.QueryCanceled:
        payload, status = {"ok": False, "error": "lifecycle_query_timeout"}, 503
    except psycopg.Error:
        payload, status = {"ok": False, "error": "lifecycle_database_error"}, 503
        handler.log_error("Position lifecycle database query failed")
    payload.setdefault("position_lifecycle_version", POSITION_LIFECYCLE_VERSION)
    handler._send_json(payload, status=status)
    return True
