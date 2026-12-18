from datetime import datetime, timezone
from threading import BoundedSemaphore
from urllib.parse import parse_qs
from config import EVALUATOR_BASE_URL
from http_client import get_json

ROUTE = "/dashboard/v2/performance-calendar"
VERSION = "dp2_monthly_closed_position_calendar"
_slot = BoundedSemaphore(1)

def handle_performance_calendar_get(handler, parsed):
    if parsed.path != ROUTE:
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account = int(query.get("account_id", ["1"])[0])
        current = datetime.now(timezone.utc).strftime("%Y-%m")
        month = query.get("month", [current])[0]
        if (not 1 <= account <= 2147483647 or len(month) != 7 or month[4] != "-"
            or not (month[:4]+month[5:]).isascii() or not (month[:4]+month[5:]).isdigit()
            or not 1970 <= int(month[:4]) <= 9998 or not 1 <= int(month[5:]) <= 12
            or month > current):
            raise ValueError("invalid_calendar_parameters")
    except (ValueError, TypeError):
        handler._send_json({"ok":False,"error":"invalid_calendar_parameters"},status=400)
        return True
    if not _slot.acquire(blocking=False):
        handler._send_json({"ok":False,"error":"calendar_busy"},status=429)
        return True
    try:
        payload,status,error = get_json(f"{EVALUATOR_BASE_URL}/performance/v2/calendar",
                                      params={"account_id":account,"month":month},timeout=16)
        valid = (status==200 and not error and isinstance(payload,dict)
                 and payload.get("ok") is True and payload.get("calendar_version")==VERSION
                 and payload.get("account_id")==account and payload.get("month")==month
                 and isinstance(payload.get("days"),list) and len(payload["days"])<=31
                 and isinstance(payload.get("weeks"),list) and len(payload["weeks"])<=6
                 and all(isinstance(d,dict) and str(d.get("date","")).startswith(month+"-") for d in payload["days"])
                 and isinstance(payload.get("summary"),dict))
        if valid:
            handler._send_json(payload)
        else:
            message = str(error or (payload.get("error") if isinstance(payload,dict) else None)
                          or "calendar_unavailable_or_account_mismatch")[:256]
            handler._send_json({"ok":False,"account_id":account,"month":month,"error":message},
                               status=status if status in (400,404,429) and not error else 503)
    finally:
        _slot.release()
    return True
