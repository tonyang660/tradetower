from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from db import get_conn
from analytics_read_budget import prepare_analytics_read

from performance_equity_window import read_equity_window, DEFAULT_EQUITY_POINTS, DEFAULT_RANGE_DAYS

PERFORMANCE_V2_VERSION = "dp1c_bounded_performance_sections"
DEFAULT_POSITION_LIMIT = 500
MAX_POSITION_LIMIT = 2000

def bounded_position_limit(limit: int | None) -> int:
    limit = DEFAULT_POSITION_LIMIT if limit is None else limit
    if not 1 <= limit <= MAX_POSITION_LIMIT:
        raise ValueError("invalid_position_limit")
    return limit


PNL_CONVENTION = {
    "realized_pnl": "Gross trading PnL before execution fees, as stored in account_balances and position_events.",
    "net_realized_pnl": "Gross trading PnL minus actual execution fees. Use this as the main closed-trade PnL.",
    "gross_realized_pnl": "Trading PnL before execution fees.",
    "unrealized_pnl": "Live gross mark/last PnL. Do not subtract estimated exit fees.",
    "fees": "Actual fees are deducted from net realized PnL and also visible separately for transparency.",
    "slippage": "Slippage should remain visible separately when execution data provides it.",
    "spread": "Spread should remain visible separately when pricing context provides it.",
    "funding": "Funding should remain separate later when available.",
}


def _to_float(value: Any, default: float | None = 0.0) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except Exception:
        return default


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat().replace("+00:00", "Z")
    return str(value)


def _rate(numerator: int, denominator: int) -> float:
    return round((numerator / denominator * 100.0), 4) if denominator else 0.0


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 8) if values else None


POSITION_COLUMNS = """            position_id,
            account_id,
            symbol,
            side,
            original_size,
            remaining_size,
            entry_price,
            leverage,
            margin_used,
            stop_loss,
            risk_amount,
            tp1_price,
            tp2_price,
            tp3_price,
            tp1_hit,
            tp2_hit,
            tp3_hit,
            opened_at,
            closed_at,
            status
"""

@contextmanager
def _read_cursor(cursor=None):
    if cursor is not None:
        yield cursor
    else:
        with get_conn() as conn, conn.cursor() as cur:
            yield cur

def _positions_from_rows(rows):
    items = []
    for row in rows:
        items.append({
            "position_id": int(row[0]),
            "account_id": int(row[1]),
            "symbol": row[2],
            "side": row[3],
            "original_size": _to_float(row[4]),
            "remaining_size": _to_float(row[5]),
            "entry_price": _to_float(row[6]),
            "leverage": _to_float(row[7]),
            "margin_used": _to_float(row[8]),
            "stop_loss": _to_float(row[9], None),
            "risk_amount": _to_float(row[10]),
            "tp1_price": _to_float(row[11], None),
            "tp2_price": _to_float(row[12], None),
            "tp3_price": _to_float(row[13], None),
            "tp1_hit": bool(row[14]),
            "tp2_hit": bool(row[15]),
            "tp3_hit": bool(row[16]),
            "opened_at": _iso(row[17]),
            "closed_at": _iso(row[18]),
            "status": row[19],
        })
    return items


def fetch_positions(account_id: int, limit: int | None = None, cursor=None,
                    *, closed_start=None, closed_end=None, position_ids=None) -> list[dict[str, Any]]:
    sql = f"SELECT {POSITION_COLUMNS} FROM positions WHERE account_id = %s"
    params: list[Any] = [account_id]
    if closed_start is not None and closed_end is not None:
        sql += " AND status = 'closed' AND closed_at >= %s AND closed_at < %s"
        params += [closed_start, closed_end]
    if position_ids is not None:
        sql += " AND position_id = ANY(%s)"
        params.append(position_ids)
    sql += (" ORDER BY closed_at DESC, position_id DESC" if closed_start is not None and closed_end is not None
            else " ORDER BY COALESCE(closed_at, opened_at) DESC NULLS LAST, position_id DESC")
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    with _read_cursor(cursor) as cur:
        prepare_analytics_read(cur)
        cur.execute(sql, params)
        return _positions_from_rows(cur.fetchall())


# Only events used by the existing position reconstruction are transferred.
# Do not cap realizations per position: that would silently lose PnL.
PERFORMANCE_EVENT_TYPES = (
    "POSITION_OPENED", "POSITION_CLOSED",
    "TP1_HIT", "TP1_FILLED", "TAKE_PROFIT_1", "TAKE_PROFIT_1_FILLED",
    "TP2_HIT", "TP2_FILLED", "TAKE_PROFIT_2", "TAKE_PROFIT_2_FILLED",
    "TP3_HIT", "TP3_FILLED", "TAKE_PROFIT_3", "TAKE_PROFIT_3_FILLED",
    "STOP_FILLED", "SL2_FILLED", "STOP_LOSS_HIT", "STOP_LOSS_FILLED",
    "STOP_LOSS_EXECUTED", "SL_HIT", "SL_FILLED",
)

def fetch_position_events(account_id: int, position_ids: list[int], cursor=None) -> dict[int, list[dict[str, Any]]]:
    if not position_ids:
        return {}
    with _read_cursor(cursor) as cur:
        prepare_analytics_read(cur)
        cur.execute("""
            SELECT position_id, event_type,
                   jsonb_build_object('realized_pnl', details_json->'realized_pnl',
                                      'fee_paid', details_json->'fee_paid',
                                      'slippage_bps', details_json->'slippage_bps',
                                      'close_reason', details_json->'close_reason')
            FROM position_events
            WHERE account_id = %s AND position_id = ANY(%s)
              AND upper(event_type) = ANY(%s)
            ORDER BY event_timestamp ASC, position_event_id ASC
        """, (account_id, position_ids, list(PERFORMANCE_EVENT_TYPES)))
        rows = cur.fetchall()
    grouped = defaultdict(list)
    for position_id, event_type, details in rows:
        grouped[int(position_id)].append({"position_id": int(position_id),
                                         "event_type": event_type, "details": details or {}})
    return grouped

@lru_cache(maxsize=1)
def _has_execution_details_json() -> bool:
    # Schema capability is static for a deployed Evaluator; reset on restart.
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute("""
            SELECT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'execution_reports'
                  AND column_name = 'details_json'
            )
        """)
        return bool(cur.fetchone()[0])

def fetch_execution_costs(account_id: int, position_ids: list[int], cursor=None) -> dict[int, dict[str, Any]]:
    # Fetch actual execution costs per position without double-counting executions.
    if not position_ids:
        return {}

    has_execution_details_json = _has_execution_details_json()
    with _read_cursor(cursor) as cur:
        if has_execution_details_json:
            position_id_texts = [str(position_id) for position_id in position_ids]
            prepare_analytics_read(cur)
            cur.execute(
                """
                WITH distinct_executions AS (
                    SELECT DISTINCT
                        details_json->>'position_id' AS position_id,
                        execution_id,
                        fee_paid,
                        slippage_bps
                    FROM execution_reports
                    WHERE account_id = %s
                      AND details_json->>'position_id' = ANY(%s)
                )
                SELECT
                    position_id,
                    COALESCE(SUM(fee_paid), 0) AS fees_paid,
                    COALESCE(AVG(slippage_bps), 0) AS avg_slippage_bps,
                    COUNT(execution_id) AS executions
                FROM distinct_executions
                GROUP BY position_id
                """,
                (account_id, position_id_texts),
            )
        else:
            prepare_analytics_read(cur)
            cur.execute(
                """
                WITH distinct_executions AS (
                    SELECT DISTINCT
                        pe.position_id,
                        er.execution_id,
                        er.fee_paid,
                        er.slippage_bps
                    FROM position_events pe
                    JOIN execution_reports er
                      ON er.execution_id = pe.execution_id
                     AND er.account_id = pe.account_id
                    WHERE pe.account_id = %s
                      AND pe.position_id = ANY(%s)
                      AND pe.execution_id IS NOT NULL
                )
                SELECT
                    position_id,
                    COALESCE(SUM(fee_paid), 0) AS fees_paid,
                    COALESCE(AVG(slippage_bps), 0) AS avg_slippage_bps,
                    COUNT(execution_id) AS executions
                FROM distinct_executions
                GROUP BY position_id
                """,
                (account_id, position_ids),
            )

        rows = cur.fetchall()

    result = {}
    for row in rows:
        if row[0] is None:
            continue
        result[int(row[0])] = {
            "fees_paid": _to_float(row[1]),
            "avg_slippage_bps": _to_float(row[2], None),
            "executions": int(row[3]),
        }
    return result

def fetch_latest_equity(account_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            prepare_analytics_read(cur)
            cur.execute(
                """
                SELECT
                    recorded_at,
                    cash_balance,
                    equity,
                    realized_pnl,
                    unrealized_pnl,
                    fees_paid_total,
                    trading_enabled,
                    manual_halt,
                    daily_kill_switch,
                    weekly_kill_switch
                FROM evaluator_equity_history
                WHERE account_id = %s
                ORDER BY recorded_at DESC, id DESC
                LIMIT 1
                """,
                (account_id,),
            )
            row = cur.fetchone()

    if not row:
        return None

    gross_realized_pnl = _to_float(row[3])
    fees_paid_total = _to_float(row[5])
    net_realized_pnl = gross_realized_pnl - fees_paid_total

    return {
        "recorded_at": _iso(row[0]),
        "cash_balance": _to_float(row[1]),
        "equity": _to_float(row[2]),
        "realized_pnl": gross_realized_pnl,
        "gross_realized_pnl": gross_realized_pnl,
        "net_realized_pnl": net_realized_pnl,
        "unrealized_pnl": _to_float(row[4]),
        "fees_paid_total": fees_paid_total,
        "trading_enabled": bool(row[6]),
        "manual_halt": bool(row[7]),
        "daily_kill_switch": bool(row[8]),
        "weekly_kill_switch": bool(row[9]),
    }


def _event_type_level(event_type: str) -> str | None:
    upper = str(event_type or "").upper()

    if upper in ("TP1_HIT", "TP1_FILLED", "TAKE_PROFIT_1", "TAKE_PROFIT_1_FILLED"):
        return "tp1"

    if upper in ("TP2_HIT", "TP2_FILLED", "TAKE_PROFIT_2", "TAKE_PROFIT_2_FILLED"):
        return "tp2"

    if upper in ("TP3_HIT", "TP3_FILLED", "TAKE_PROFIT_3", "TAKE_PROFIT_3_FILLED"):
        return "tp3"

    if upper in (
        "STOP_FILLED",
        "SL2_FILLED",
        "STOP_LOSS_HIT",
        "STOP_LOSS_FILLED",
        "STOP_LOSS_EXECUTED",
        "SL_HIT",
        "SL_FILLED",
    ):
        return "stop_loss"

    return None

def build_position_performance_item(
    position: dict[str, Any],
    events: list[dict[str, Any]],
    costs: dict[str, Any] | None,
) -> dict[str, Any]:
    realized_pnl = 0.0
    fees_from_events = 0.0
    slippage_values = []
    exit_reason = "open" if position.get("status") == "open" else "closed_unknown"

    tp_hits = {"tp1": bool(position.get("tp1_hit")), "tp2": bool(position.get("tp2_hit")), "tp3": bool(position.get("tp3_hit"))}
    leg_pnl = {"tp1": 0.0, "tp2": 0.0, "tp3": 0.0, "stop_loss": 0.0}

    counted_execution_ids: set[int] = set()

    for event in events:
        details = event.get("details") or {}
        event_type = str(event.get("event_type") or "").upper()
        level = _event_type_level(event_type)

        execution_id = event.get("execution_id")
        execution_key = None
        try:
            if execution_id is not None:
                execution_key = int(execution_id)
        except Exception:
            execution_key = None

        pnl = _to_float(details.get("realized_pnl"), 0.0)
        fee = _to_float(details.get("fee_paid"), 0.0)
        slippage = _to_float(details.get("slippage_bps"), None)

        # POSITION_CLOSED is an audit/lifecycle marker. Real realized PnL comes
        # from fill events only.
        is_close_audit_event = event_type == "POSITION_CLOSED"
        is_realization_event = level is not None and not is_close_audit_event

        if is_realization_event:
            if execution_key is None or execution_key not in counted_execution_ids:
                realized_pnl += pnl
                fees_from_events += fee
                if execution_key is not None:
                    counted_execution_ids.add(execution_key)

            if slippage is not None:
                slippage_values.append(float(slippage))

            leg_pnl[level] += pnl
            if level in tp_hits:
                tp_hits[level] = True
            if level == "stop_loss":
                exit_reason = "stop_loss"
            elif level == "tp3":
                exit_reason = "tp3_full_completion"

        elif event_type == "POSITION_OPENED":
            if execution_key is None or execution_key not in counted_execution_ids:
                fees_from_events += fee
                if execution_key is not None:
                    counted_execution_ids.add(execution_key)

        elif is_close_audit_event:
            close_reason = str(details.get("close_reason") or "").upper()
            if close_reason == "STOP_LOSS":
                exit_reason = "stop_loss"
            elif close_reason == "TP3":
                exit_reason = "tp3_full_completion"

    if position.get("status") == "closed" and exit_reason == "closed_unknown":
        if tp_hits["tp3"]:
            exit_reason = "tp3_full_completion"
        elif tp_hits["tp2"]:
            exit_reason = "closed_after_tp2_unknown"
        elif tp_hits["tp1"]:
            exit_reason = "closed_after_tp1_unknown"

    cost_fees = _to_float((costs or {}).get("fees_paid"), 0.0)
    total_fees = fees_from_events if fees_from_events else cost_fees

    # Hotfix 20 convention:
    # - event realized_pnl is gross trading PnL before actual execution fees
    # - net/account realized PnL deducts fees exactly once
    gross_realized_pnl = realized_pnl
    net_realized_pnl = realized_pnl - total_fees

    risk_amount = _to_float(position.get("risk_amount"))
    realized_r = (net_realized_pnl / risk_amount) if risk_amount and risk_amount > 0 else None

    return {
        "position_id": position["position_id"],
        "account_id": position["account_id"],
        "symbol": position["symbol"],
        "side": position["side"],
        "status": position["status"],
        "opened_at": position.get("opened_at"),
        "closed_at": position.get("closed_at"),
        "entry_price": position.get("entry_price"),
        "original_size": position.get("original_size"),
        "remaining_size": position.get("remaining_size"),
        "risk_amount": risk_amount,
        "gross_realized_pnl": round(gross_realized_pnl, 8),
        "fees_paid": round(total_fees, 8),
        "net_realized_pnl": round(net_realized_pnl, 8),
        "realized_r": round(realized_r, 8) if realized_r is not None else None,
        "avg_slippage_bps": (costs or {}).get("avg_slippage_bps") if costs else (_avg(slippage_values) if slippage_values else None),
        "executions": int((costs or {}).get("executions", len(counted_execution_ids))),
        "tp_hits": tp_hits,
        "leg_gross_pnl": {key: round(value, 8) for key, value in leg_pnl.items()},
        "exit_reason": exit_reason,
    }

def build_raw_position_items(account_id, positions, cursor=None):
    ids = [int(p["position_id"]) for p in positions]
    events = fetch_position_events(account_id, ids, cursor)
    costs = fetch_execution_costs(account_id, ids, cursor)
    return [build_position_performance_item(p, events.get(p["position_id"], []),
                                            costs.get(p["position_id"])) for p in positions]

def build_position_items(account_id, positions, cursor):
    """Use only source-version-valid closed facts; rebuild misses/open positions."""
    from position_outcome_model import read_position_facts
    if any(p.get("account_id") != account_id for p in positions):
        raise RuntimeError("position_account_mismatch")
    cached = read_position_facts(cursor, account_id, positions)
    missing = [p for p in positions if p["position_id"] not in cached]
    fresh = build_raw_position_items(account_id, missing, cursor) if missing else []
    combined = {**cached, **{p["position_id"]: p for p in fresh}}
    return [combined[p["position_id"]] for p in positions], {
        "cached": len(cached), "raw": len(missing), "mode": "source_revision_validated"
    }

def build_position_performance(account_id: int, limit: int | None = None) -> dict[str, Any]:
    limit = bounded_position_limit(limit)
    # Source revision, selected rows and raw fallback all share one snapshot.
    with get_conn() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        fetched = fetch_positions(account_id, limit + 1, cur)
        positions = fetched[:limit]
        items, cache_meta = build_position_items(account_id, positions, cur)

    return {
        "ok": True,
        "performance_v2_version": PERFORMANCE_V2_VERSION,
        "account_id": account_id,
        "count": len(items),
        "items": items,
        "read_model": cache_meta,
        "sample": {
            "limit": limit, "count": len(items), "truncated": len(fetched) > limit,
            "closed_count": sum(p["status"] == "closed" for p in items),
            "first_position_at": min((p.get("closed_at") or p.get("opened_at") for p in items
                                      if p.get("closed_at") or p.get("opened_at")), default=None),
            "last_position_at": max((p.get("closed_at") or p.get("opened_at") for p in items
                                     if p.get("closed_at") or p.get("opened_at")), default=None),
            "scope": "recent_positions",
        },
    }



def summarize_position_performance(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [item for item in items if item.get("status") == "closed"]
    open_items = [item for item in items if item.get("status") == "open"]

    closed_pnls = [_to_float(item.get("net_realized_pnl")) for item in closed]
    winners = [item for item in closed if _to_float(item.get("net_realized_pnl")) > 0]
    losers = [item for item in closed if _to_float(item.get("net_realized_pnl")) < 0]
    breakeven = [item for item in closed if _to_float(item.get("net_realized_pnl")) == 0]

    win_pnls = [_to_float(item.get("net_realized_pnl")) for item in winners]
    loss_pnls = [_to_float(item.get("net_realized_pnl")) for item in losers]

    gross_realized = sum(_to_float(item.get("gross_realized_pnl")) for item in closed)
    fees = sum(_to_float(item.get("fees_paid")) for item in closed)
    net_realized = sum(closed_pnls)

    gross_wins = sum(win_pnls)
    gross_losses_abs = abs(sum(loss_pnls))
    profit_factor = gross_wins / gross_losses_abs if gross_losses_abs > 0 else None

    average_win_pnl = _avg(win_pnls) or 0.0
    average_loss_pnl = _avg(loss_pnls) or 0.0

    realized_rs = [_to_float(item.get("realized_r"), None) for item in closed if item.get("realized_r") is not None]
    win_rs = [_to_float(item.get("realized_r"), None) for item in winners if item.get("realized_r") is not None]
    loss_rs = [_to_float(item.get("realized_r"), None) for item in losers if item.get("realized_r") is not None]

    average_win_r = _avg([float(value) for value in win_rs if value is not None])
    average_loss_r = _avg([float(value) for value in loss_rs if value is not None])
    average_rr = None
    if average_win_pnl > 0 and average_loss_pnl < 0:
        average_rr = average_win_pnl / abs(average_loss_pnl)
    elif average_win_r is not None and average_loss_r is not None and average_loss_r < 0:
        average_rr = average_win_r / abs(average_loss_r)

    sharpe_ratio = None
    if len(closed_pnls) > 1:
        mean_val = sum(closed_pnls) / len(closed_pnls)
        variance = sum((value - mean_val) ** 2 for value in closed_pnls) / (len(closed_pnls) - 1)
        std_dev = variance ** 0.5
        if std_dev > 0:
            sharpe_ratio = mean_val / std_dev

    by_exit_reason: dict[str, int] = defaultdict(int)
    for item in closed:
        by_exit_reason[str(item.get("exit_reason") or "unknown")] += 1

    return {
        "positions_total": len(items),
        "positions_open": len(open_items),
        "positions_closed": len(closed),
        "wins": len(winners),
        "losses": len(losers),
        "breakeven": len(breakeven),
        "position_win_rate": _rate(len(winners), len(closed)),
        "gross_realized_pnl": round(gross_realized, 8),
        "fees_paid": round(fees, 8),
        "net_realized_pnl": round(net_realized, 8),
        "fee_to_gross_realized_ratio": round(fees / abs(gross_realized), 8) if gross_realized else None,
        "pnl_convention": PNL_CONVENTION,
        "expectancy_net_pnl": round(net_realized / len(closed), 8) if closed else 0.0,
        "profit_factor": round(profit_factor, 8) if profit_factor is not None else None,
        "average_win_pnl": round(average_win_pnl, 8),
        "average_loss_pnl": round(average_loss_pnl, 8),
        "average_realized_r": _avg([float(value) for value in realized_rs if value is not None]),
        "average_win_r": average_win_r,
        "average_loss_r": average_loss_r,
        "average_rr": round(average_rr, 8) if average_rr is not None else None,
        "best_trade": round(max(closed_pnls), 8) if closed_pnls else 0.0,
        "worst_trade": round(min(closed_pnls), 8) if closed_pnls else 0.0,
        "sharpe_ratio": round(sharpe_ratio, 8) if sharpe_ratio is not None else None,
        "by_exit_reason": dict(by_exit_reason),
    }

def build_leg_performance(items: list[dict[str, Any]]) -> dict[str, Any]:
    levels = {}
    for level in ("tp1", "tp2", "tp3", "stop_loss"):
        if level == "stop_loss":
            hit_items = [item for item in items if item.get("exit_reason") in ("stop_loss", "direct_stop_loss", "tp1_then_stop", "tp2_then_stop")]
        else:
            hit_items = [item for item in items if item.get("tp_hits", {}).get(level)]

        gross_pnl = sum(_to_float(item.get("leg_gross_pnl", {}).get(level)) for item in hit_items)
        levels[level] = {
            "hits": len(hit_items),
            "hit_rate": _rate(len(hit_items), len(items)),
            "gross_pnl": round(gross_pnl, 8),
        }

    tp1_hits = [item for item in items if item.get("tp_hits", {}).get("tp1")]
    tp2_hits = [item for item in items if item.get("tp_hits", {}).get("tp2")]
    tp3_hits = [item for item in items if item.get("tp_hits", {}).get("tp3")]

    return {
        "levels": levels,
        "progression": {
            "tp1_to_tp2": {
                "base": len(tp1_hits),
                "continued": len(tp2_hits),
                "rate": _rate(len(tp2_hits), len(tp1_hits)),
            },
            "tp2_to_tp3": {
                "base": len(tp2_hits),
                "continued": len(tp3_hits),
                "rate": _rate(len(tp3_hits), len(tp2_hits)),
            },
        },
    }


def build_cost_breakdown(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [item for item in items if item.get("status") == "closed"]
    fees = sum(_to_float(item.get("fees_paid")) for item in closed)
    gross_realized = sum(_to_float(item.get("gross_realized_pnl")) for item in closed)

    slippage_values = [
        _to_float(item.get("avg_slippage_bps"), None)
        for item in items
        if item.get("avg_slippage_bps") is not None
    ]

    return {
        "fees_paid": round(fees, 8),
        "fee_to_gross_realized_ratio": round(fees / abs(gross_realized), 8) if gross_realized else None,
        "pnl_convention": PNL_CONVENTION,
        "average_slippage_bps": _avg([float(value) for value in slippage_values if value is not None]),
        "spread_cost": None,
        "spread_note": "Spread cost is not aggregated yet; preserve pricing_context/spread fields for later extraction.",
        "funding_cost": None,
        "funding_note": "Funding is not available yet and should remain separate when added.",
    }



def build_equity_drawdown_v2(account_id: int, limit: int = DEFAULT_EQUITY_POINTS,
                             range_days: int = DEFAULT_RANGE_DAYS) -> dict[str, Any]:
    return read_equity_window(account_id, limit, range_days)


def _parse_dt(value: Any):
    if value is None:
        return None
    try:
        from datetime import datetime, timezone
        if hasattr(value, "hour") and hasattr(value, "date"):
            dt = value
        else:
            text = str(value)
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            dt = datetime.fromisoformat(text)

        if getattr(dt, "tzinfo", None) is None:
            # Database timestamps are intended to be UTC. Treat naive values as UTC
            # so time analytics never depend on container or browser locale.
            return dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _session_name_from_hour(hour: int) -> str:
    if 0 <= hour < 8:
        return "Asia"
    if 8 <= hour < 13:
        return "London"
    if 13 <= hour < 21:
        return "New York"
    return "Late"


def _closed_v2_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if item.get("status") == "closed"]


def _side_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    trades = len(items)
    pnl_values = [_to_float(item.get("net_realized_pnl")) for item in items]
    pnl = sum(pnl_values)
    wins = sum(1 for value in pnl_values if value > 0)
    return {
        "trades": trades,
        "pnl": round(pnl, 8),
        "win_rate": _rate(wins, trades),
        "expectancy": round(pnl / trades, 8) if trades else 0.0,
    }


def build_directional_breakdown_v2(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = _closed_v2_items(items)
    long_items = [item for item in closed if str(item.get("side") or "").lower() == "long"]
    short_items = [item for item in closed if str(item.get("side") or "").lower() == "short"]
    return {
        "long": _side_stats(long_items),
        "short": _side_stats(short_items),
    }


def build_hourly_performance_v2(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # UTC buckets: closed_at is normalized by _parse_dt().
    buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in _closed_v2_items(items):
        closed_at = _parse_dt(item.get("closed_at"))
        if closed_at is None:
            continue
        buckets[int(closed_at.hour)].append(item)

    rows = []
    for hour in sorted(buckets):
        stats = _side_stats(buckets[hour])
        rows.append({
            "hour": hour,
            "pnl": stats["pnl"],
            "trades": stats["trades"],
            "win_rate": stats["win_rate"],
        })
    return rows


def build_weekday_performance_v2(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in _closed_v2_items(items):
        closed_at = _parse_dt(item.get("closed_at"))
        if closed_at is None:
            continue
        buckets[int(closed_at.weekday())].append(item)

    rows = []
    for weekday_index in sorted(buckets):
        stats = _side_stats(buckets[weekday_index])
        rows.append({
            "weekday": weekday_names[weekday_index],
            "pnl": stats["pnl"],
            "trades": stats["trades"],
            "win_rate": stats["win_rate"],
        })
    return rows


def build_session_performance_v2(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    order = ["Asia", "London", "New York", "Late"]
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in _closed_v2_items(items):
        closed_at = _parse_dt(item.get("closed_at"))
        if closed_at is None:
            continue
        buckets[_session_name_from_hour(int(closed_at.hour))].append(item)

    rows = []
    for session in order:
        if session not in buckets:
            continue
        stats = _side_stats(buckets[session])
        rows.append({
            "session": session,
            "pnl": stats["pnl"],
            "trades": stats["trades"],
            "win_rate": stats["win_rate"],
        })
    return rows


def build_calendar_performance_v2(items: list[dict[str, Any]], limit_days: int = 120) -> list[dict[str, Any]]:
    # UTC calendar buckets. This keeps monthly summary, calendar cells,
    # hourly performance, and session analytics aligned.
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in _closed_v2_items(items):
        closed_at = _parse_dt(item.get("closed_at"))
        if closed_at is None:
            continue
        buckets[closed_at.date().isoformat()].append(item)

    dates = sorted(buckets.keys())
    if limit_days and limit_days > 0:
        dates = dates[-limit_days:]

    rows = []
    for date in dates:
        stats = _side_stats(buckets[date])
        rows.append({
            "date": date,
            "pnl": stats["pnl"],
            "trades": stats["trades"],
            "win_rate": stats["win_rate"],
        })
    return rows


def build_monthly_summary_v2(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    calendar_days = build_calendar_performance_v2(items, limit_days=370)
    if not calendar_days:
        return None

    latest_month = max(str(day["date"])[:7] for day in calendar_days)
    month_days = [day for day in calendar_days if str(day["date"]).startswith(latest_month)]

    pnl = sum(_to_float(day.get("pnl")) for day in month_days)
    winning_days = sum(1 for day in month_days if _to_float(day.get("pnl")) > 0)
    losing_days = sum(1 for day in month_days if _to_float(day.get("pnl")) < 0)
    flat_days = sum(1 for day in month_days if _to_float(day.get("pnl")) == 0)
    pnl_values = [_to_float(day.get("pnl")) for day in month_days]

    return {
        "month": latest_month,
        "pnl": round(pnl, 8),
        "pnl_pct": 0.0,
        "winning_days": winning_days,
        "losing_days": losing_days,
        "flat_days": flat_days,
        "best_day": round(max(pnl_values), 8) if pnl_values else None,
        "worst_day": round(min(pnl_values), 8) if pnl_values else None,
    }


def build_time_analytics_v2(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "directional_breakdown": build_directional_breakdown_v2(items),
        "hourly_performance": build_hourly_performance_v2(items),
        "weekday_performance": build_weekday_performance_v2(items),
        "session_performance": build_session_performance_v2(items),
        "calendar_days": build_calendar_performance_v2(items, limit_days=120),
        "monthly_summary": build_monthly_summary_v2(items),
    }


def read_account_balance_pnl(account_id: int) -> dict[str, Any] | None:
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute("""
            SELECT account_id, realized_pnl, fees_paid_total, unrealized_pnl,
                   cash_balance, equity, updated_at
            FROM account_balances WHERE account_id = %s
        """, (account_id,))
        row = cur.fetchone()
    if not row:
        return None
    if int(row[0]) != account_id:
        raise RuntimeError("account_balance_mismatch")
    gross = _to_float(row[1])
    fees = abs(_to_float(row[2]))
    return {
        "account_id": int(row[0]), "source": "account_balances",
        "gross_realized_pnl": gross, "fees_paid_total": fees,
        "net_realized_pnl": gross - fees,
        "unrealized_pnl": _to_float(row[3]),
        "cash_balance": _to_float(row[4]), "equity": _to_float(row[5]),
        "updated_at": _iso(row[6]),
    }

def _capture(source, fn, errors):
    try:
        value = fn()
        if value is None:
            errors.append({"source": source, "error": "not_available"})
        return value
    except Exception as exc:
        errors.append({"source": source, "error": str(exc)[:256] or type(exc).__name__})
        return None

def _position_sections(account_id, limit, include_positions):
    payload = build_position_performance(account_id, limit)
    items = payload["items"]
    return {
        "position_summary": summarize_position_performance(items),
        "leg_summary": build_leg_performance(items),
        "cost_breakdown": build_cost_breakdown(items),
        "time_analytics": build_time_analytics_v2(items),
        "position_sample": {**payload["sample"], "read_model": payload["read_model"]},
        "positions": {"count": len(items), **({"items": items} if include_positions else {})},
    }

def get_performance_v2(account_id: int, limit: int | None = None,
                       equity_limit: int = DEFAULT_EQUITY_POINTS,
                       range_days: int = DEFAULT_RANGE_DAYS,
                       include_positions: bool = True) -> dict[str, Any]:
    limit = bounded_position_limit(limit)
    errors = []
    balance = _capture("account_balance", lambda: read_account_balance_pnl(account_id), errors)
    equity = _capture("equity_window", lambda: build_equity_drawdown_v2(account_id, equity_limit, range_days), errors)
    positions = _capture("position_outcomes", lambda: _position_sections(account_id, limit, include_positions), errors)
    # Legacy detailed bundle consumers retain the optional latest snapshot.
    # The page uses the authoritative balance and last chart point instead.
    latest = None
    if include_positions:
        try:
            latest = fetch_latest_equity(account_id)
        except Exception as exc:
            errors.append({"source": "latest_equity", "error": str(exc)[:256]})
    sections = {"account_balance": balance is not None,
                "equity_window": equity is not None,
                "position_outcomes": positions is not None}
    result = {
        "ok": all(sections.values()) and not errors,
        "partial": not all(sections.values()) or bool(errors),
        "performance_v2_version": PERFORMANCE_V2_VERSION,
        "account_id": account_id, "sections": sections, "errors": errors,
        "pnl_convention": {**PNL_CONVENTION, "position_scope": "recent_position_sample",
                           "account_pnl_source": "account_balances",
                           "account_net_formula": "realized_pnl - fees_paid_total"},
        "account_balance_pnl": balance,
        "latest_equity": latest,
        "equity": equity,
        "position_summary": None, "leg_summary": None, "cost_breakdown": None,
        "time_analytics": None, "position_sample": None, "positions": None,
    }
    if positions is not None:
        result.update(positions)
    return result

def get_performance_v2_summary(account_id: int, limit: int | None = None) -> dict[str, Any]:
    sections = _position_sections(account_id, bounded_position_limit(limit), False)
    return {"ok": True, "performance_v2_version": PERFORMANCE_V2_VERSION,
            "account_id": account_id, "pnl_convention": PNL_CONVENTION,
            "latest_equity": fetch_latest_equity(account_id),
            "account_balance_pnl": read_account_balance_pnl(account_id), **sections}

def get_performance_v2_positions(account_id: int, limit: int | None = None) -> dict[str, Any]:
    return build_position_performance(account_id, bounded_position_limit(limit))

def get_performance_v2_equity(account_id: int, equity_limit: int = DEFAULT_EQUITY_POINTS,
                              range_days: int = DEFAULT_RANGE_DAYS) -> dict[str, Any]:
    return {"ok": True, "performance_v2_version": PERFORMANCE_V2_VERSION,
            "account_id": account_id, "pnl_convention": PNL_CONVENTION,
            "equity": build_equity_drawdown_v2(account_id, equity_limit, range_days)}
