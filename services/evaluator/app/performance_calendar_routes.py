from urllib.parse import parse_qs
import psycopg
from analytics_read_budget import AnalyticsBudgetExceeded, strategy_read_budget
from performance_calendar import (CALENDAR_VERSION, get_performance_calendar, month_bounds,
                                  CalendarCapacityError, CalendarAccountNotFound)

def handle_performance_calendar_get(handler, parsed):
    if parsed.path != "/performance/v2/calendar":
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    try:
        account_id = int(query.get("account_id", ["1"])[0])
        if not 1 <= account_id <= 2147483647:
            raise ValueError("invalid_account_id")
        month = month_bounds(query.get("month", [None])[0])[0]
    except (ValueError, TypeError):
        handler._send_json({"ok":False,"error":"invalid_calendar_parameters","calendar_version":CALENDAR_VERSION}, status=400)
        return True
    try:
        with strategy_read_budget(12):
            payload, status = get_performance_calendar(account_id, month), 200
    except CalendarAccountNotFound:
        payload, status = {"ok":False,"error":"calendar_account_not_found"},404
    except (CalendarCapacityError, AnalyticsBudgetExceeded, psycopg.errors.QueryCanceled) as exc:
        payload, status = {"ok":False,"error":str(exc)[:160] or "calendar_read_timeout"},503
    except psycopg.Error:
        handler.log_error("Calendar read failed")
        payload, status = {"ok":False,"error":"calendar_database_read_failed"},503
    except RuntimeError as exc:
        payload, status = {"ok":False,"error":str(exc)[:160]},503
    payload.setdefault("calendar_version",CALENDAR_VERSION)
    payload.setdefault("account_id",account_id)
    payload.setdefault("month",month)
    handler._send_json(payload,status=status)
    return True
