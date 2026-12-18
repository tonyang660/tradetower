"""Complete selected UTC month of closed-position net PnL (not a recent sample)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from collections import defaultdict
from analytics_read_budget import prepare_analytics_read
from db import get_conn
from performance_v2 import fetch_positions, build_position_items

CALENDAR_VERSION = "dp2_monthly_closed_position_calendar"
MAX_MONTH_POSITIONS = 10000
BATCH_SIZE = 500
MONEY_PRECISION = Decimal("0.00000001")

class CalendarCapacityError(Exception):
    pass

class CalendarAccountNotFound(Exception):
    pass

def month_bounds(month: str | None = None, now=None):
    now = now or datetime.now(timezone.utc)
    current = now.strftime("%Y-%m")
    month = current if month is None else month
    if len(month) != 7 or month[4] != "-" or not (month[:4]+month[5:]).isascii() or not (month[:4]+month[5:]).isdigit():
        raise ValueError("invalid_calendar_month")
    year, number = int(month[:4]), int(month[5:])
    if not 1970 <= year <= 9998 or not 1 <= number <= 12 or month > current:
        raise ValueError("invalid_calendar_month")
    start = datetime(year, number, 1, tzinfo=timezone.utc)
    next_month = datetime(year+int(number==12), number%12+1, 1, tzinfo=timezone.utc)
    return month, start, next_month, min(next_month, now)

def _round(value):
    return float(value.quantize(MONEY_PRECISION))

def aggregate_month(items, start, next_month, now):
    """Decimal sums on DP1C's already rounded net position amounts."""
    cutoff = min((next_month - timedelta(days=1)).date(), now.date())
    buckets = defaultdict(lambda: {"pnl":Decimal(0), "trades":0, "wins":0})
    for item in items:
        d = datetime.fromisoformat(item["closed_at"].replace("Z","+00:00")).astimezone(timezone.utc).date()
        if not start.date() <= d <= cutoff or item["status"] != "closed":
            raise RuntimeError("calendar_outcome_outside_month")
        pnl = Decimal(str(item["net_realized_pnl"]))
        if not pnl.is_finite():
            raise RuntimeError("invalid_position_pnl")
        b = buckets[d]
        b["pnl"] += pnl
        b["trades"] += 1
        b["wins"] += int(pnl > 0)
    days, week_map = [], defaultdict(lambda: {"pnl":Decimal(0), "trades":0})
    closed_days = []
    d = start.date()
    while d <= cutoff:
        b = buckets[d]
        days.append({"date":d.isoformat(), "pnl":_round(b["pnl"]), "trades":b["trades"],
                     "win_rate":round(100*b["wins"]/b["trades"],4) if b["trades"] else 0})
        week = (d - timedelta(days=d.weekday())).isoformat()
        week_map[week]["pnl"] += b["pnl"]
        week_map[week]["trades"] += b["trades"]
        if b["trades"]:
            closed_days.append(b["pnl"])
        d += timedelta(days=1)
    weeks = [{"week_start": k, "pnl":_round(v["pnl"]), "trades":v["trades"]}
             for k,v in sorted(week_map.items())]
    return days, weeks, {
        "pnl": _round(sum(closed_days, Decimal(0))),
        "closed_trades": sum(b["trades"] for b in buckets.values()),
        "winning_days": sum(p > 0 for p in closed_days),
        "losing_days": sum(p < 0 for p in closed_days),
        "no_closed_trade_days": len(days)-len(closed_days),
        "zero_net_with_closures_days": sum(p == 0 for p in closed_days),
        "best_day": _round(max(closed_days)) if closed_days else None,
        "worst_day": _round(min(closed_days)) if closed_days else None,
        "elapsed_days":len(days),
    }

def get_performance_calendar(account_id: int, month: str | None = None):
    now = datetime.now(timezone.utc)
    month, start, end, cutoff = month_bounds(month, now)
    # Calendar isolation is independent of equity/chart range and recent sample.
    with get_conn() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        prepare_analytics_read(cur)
        cur.execute("SELECT account_id FROM accounts WHERE account_id=%s", (account_id,))
        if not cur.fetchone():
            raise CalendarAccountNotFound("account_not_found")
        positions = fetch_positions(account_id, MAX_MONTH_POSITIONS+1, cur,
                                    closed_start=start, closed_end=cutoff)
        if len(positions)>MAX_MONTH_POSITIONS:
            raise CalendarCapacityError("calendar_month_position_limit_exceeded")
        items, cached = [], 0
        for i in range(0, len(positions), BATCH_SIZE):
            batch, meta = build_position_items(account_id, positions[i:i+BATCH_SIZE], cur)
            items.extend(batch)
            cached += meta["cached"]
        days, weeks, summary = aggregate_month(items, start, end, now)
    return {"ok":True, "calendar_version":CALENDAR_VERSION, "account_id":account_id,
            "month":month, "current_month":now.strftime("%Y-%m"), "as_of":now.isoformat().replace("+00:00","Z"),
            "timezone":"UTC", "scope":"all_closed_positions_in_selected_month",
            "days":days, "weeks":weeks, "summary":summary,
            "read_model":{"cached":cached, "raw":len(items)-cached}}
