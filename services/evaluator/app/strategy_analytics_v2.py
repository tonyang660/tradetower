from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from db import get_conn
from analytics_read_budget import prepare_analytics_read
from strategy_score_attribution import resolve_trade_scores, attribution_metadata

STRATEGY_ANALYTICS_V2_VERSION = "dp1b_bounded_strategy_attribution"
DEFAULT_LIMIT = 500
MAX_LIMIT = 2000
MAX_CYCLE_LIMIT = 200


def bounded_limit(limit: int | None) -> int:
    value = DEFAULT_LIMIT if limit is None else limit
    if not 1 <= value <= MAX_LIMIT:
        raise ValueError("invalid_strategy_limit")
    return value


def bounded_cycle_limit(limit: int) -> int:
    if not 1 <= limit <= MAX_CYCLE_LIMIT:
        raise ValueError("invalid_cycle_limit")
    return limit


def _to_float(value: Any, default: float | None = 0.0) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except Exception:
        return default


def _rate(numerator: int, denominator: int) -> float:
    return round((numerator / denominator * 100.0), 4) if denominator else 0.0


def _avg(values: list[float]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return round(sum(clean) / len(clean), 8) if clean else None


def _parse_dt(value: Any):
    if value is None:
        return None
    if hasattr(value, "timestamp"):
        return value
    try:
        text = str(value)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except Exception:
        return None


def _normalize_strategy_name(value: Any) -> str:
    raw = str(value or "").strip()
    lowered = raw.lower().replace("_", "-").replace(" ", "-")
    if "mean" in lowered and "reversion" in lowered:
        return "mean_reversion"
    if "trend" in lowered:
        return "trend_following"
    if lowered in ("long", "short"):
        return "direction_only"
    if not lowered or lowered == "none":
        return "unknown"
    return lowered


def _regime_bucket(regime: Any) -> str:
    lowered = str(regime or "").strip().lower()
    if lowered in ("trending", "strong_trend", "uptrend", "downtrend", "early_trend"):
        return "trend_regime"
    if lowered in ("choppy", "ranging", "range", "sideways", "low_volatility"):
        return "mean_reversion_style_regime"
    if lowered == "high_volatility":
        return "high_volatility"
    if not lowered or lowered == "none":
        return "unknown"
    return lowered


def _score_bucket(score: Any) -> str:
    value = _to_float(score, None)
    if value is None:
        return "unknown"
    if value >= 90:
        return "90+"
    if value >= 85:
        return "85-89"
    if value >= 80:
        return "80-84"
    if value >= 75:
        return "75-79"
    if value >= 70:
        return "70-74"
    if value >= 60:
        return "60-69"
    if value >= 0:
        return "<60"
    return "unknown"


def fetch_account_balance_pnl(account_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            prepare_analytics_read(cur)
            cur.execute(
                """
                SELECT
                    realized_pnl,
                    fees_paid_total,
                    unrealized_pnl,
                    cash_balance,
                    equity,
                    updated_at
                FROM account_balances
                WHERE account_id = %s
                """,
                (account_id,),
            )
            row = cur.fetchone()

    if not row:
        return None

    gross = _to_float(row[0])
    fees = abs(_to_float(row[1]))
    net = gross - fees

    return {
        "source": "account_balances",
        "gross_pnl": round(gross, 8),
        "total_fees": round(fees, 8),
        "net_pnl": round(net, 8),
        "unrealized_pnl": round(_to_float(row[2]), 8),
        "cash_balance": round(_to_float(row[3]), 8),
        "equity": round(_to_float(row[4]), 8),
        "updated_at": row[5].isoformat().replace("+00:00", "Z") if row[5] else None,
        "formula": "net_pnl = account_balances.realized_pnl - account_balances.fees_paid_total",
    }


def apply_account_balance_pnl_to_trade_summary(summary: dict[str, Any], account_balance_pnl: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(summary, dict):
        summary = {}
    if not isinstance(account_balance_pnl, dict):
        return summary

    updated = dict(summary)
    updated["gross_pnl"] = account_balance_pnl["gross_pnl"]
    updated["net_pnl"] = account_balance_pnl["net_pnl"]
    updated["total_fees"] = account_balance_pnl["total_fees"]
    gross = _to_float(updated.get("gross_pnl"))
    fees = _to_float(updated.get("total_fees"))
    updated["fee_to_gross_ratio"] = round(fees / abs(gross), 6) if gross else None
    updated["pnl_source"] = "account_balances"
    updated["account_balance_pnl"] = account_balance_pnl
    return updated


def fetch_decision_rows(account_id: int, limit: int | None = None) -> list[dict[str, Any]]:
    # Funnel/regime/setup analytics use only these scalar columns and a bounded
    # sample. Full decision JSON never crosses into Python for these summaries.
    limit = bounded_limit(limit)
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute(
            """
            SELECT account_id, symbol, candidate_score, strategy_regime,
                   best_strategy_candidate, best_strategy_score, final_decision,
                   risk_approved, guardian_allowed, paper_submitted, filled
            FROM evaluator_decision_history
            WHERE account_id = %s
            ORDER BY id DESC LIMIT %s
            """, (account_id, limit)
        )
        rows = cur.fetchall()
    return [{
        "account_id": int(row[0]), "symbol": row[1],
        "candidate_score": _to_float(row[2], None), "strategy_regime": row[3],
        "best_strategy_candidate": row[4], "best_strategy_score": _to_float(row[5], None),
        "final_decision": row[6], "risk_approved": row[7],
        "guardian_allowed": row[8], "paper_submitted": row[9], "filled": row[10],
    } for row in rows]


def fetch_cycle_summaries(account_id: int, limit: int = 100) -> list[dict[str, Any]]:
    limit = bounded_cycle_limit(limit)
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute(
            """
            WITH recent AS MATERIALIZED (
                SELECT cycle_id, summary_json, completed_at, started_at
                FROM evaluator_cycle_history WHERE account_id = %s
                ORDER BY completed_at DESC NULLS LAST, started_at DESC, cycle_id DESC
                LIMIT %s
            )
            SELECT cycle_id,
                   summary_json->'strategy_engine'->'results',
                   summary_json->'risk_engine'->'results'
            FROM recent
            ORDER BY completed_at DESC NULLS LAST, started_at DESC, cycle_id DESC
            """, (account_id, limit)
        )
        rows = cur.fetchall()
    return [{
        "cycle_id": row[0],
        "summary": {
            "strategy_engine": {"results": row[1] if isinstance(row[1], list) else []},
            "risk_engine": {"results": row[2] if isinstance(row[2], list) else []},
        },
    } for row in rows]

def fetch_position_items_from_performance_v2(account_id: int, limit: int | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    try:
        from performance_v2 import build_position_performance

        payload = build_position_performance(account_id, bounded_limit(limit))
        items = payload.get("items") if isinstance(payload, dict) else None
        if (isinstance(items, list) and payload.get("account_id") == account_id
            and all(item.get("account_id") == account_id for item in items)):
            return items, None

        return [], {
            "error": "performance_v2_items_missing",
            "payload_keys": list(payload.keys()) if isinstance(payload, dict) else None,
        }
    except Exception as exc:
        return [], {
            "error": "performance_v2_position_items_failed",
            "details": str(exc)[:256],
        }

def summarize_decision_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    trade_candidates = [row for row in rows if str(row.get("final_decision") or "").lower() == "trade"]
    risk_approved = [row for row in rows if row.get("risk_approved") is True]
    guardian_allowed = [row for row in rows if row.get("guardian_allowed") is True]
    paper_submitted = [row for row in rows if row.get("paper_submitted") is True]
    filled = [row for row in rows if row.get("filled") is True]

    best_scores = [_to_float(row.get("best_strategy_score"), None) for row in rows if row.get("best_strategy_score") is not None]
    candidate_scores = [_to_float(row.get("candidate_score"), None) for row in rows if row.get("candidate_score") is not None]

    return {
        "rows": total,
        "trade_candidates": len(trade_candidates),
        "risk_approved": len(risk_approved),
        "guardian_allowed": len(guardian_allowed),
        "paper_submitted": len(paper_submitted),
        "filled": len(filled),
        "trade_candidate_rate": _rate(len(trade_candidates), total),
        "risk_approval_rate": _rate(len(risk_approved), len(trade_candidates)),
        "guardian_allow_rate": _rate(len(guardian_allowed), len(risk_approved)),
        "paper_submit_rate": _rate(len(paper_submitted), len(guardian_allowed)),
        "fill_rate": _rate(len(filled), len(paper_submitted)),
        "average_best_strategy_score": round(sum(best_scores) / len(best_scores), 4) if best_scores else None,
        "average_candidate_score": round(sum(candidate_scores) / len(candidate_scores), 4) if candidate_scores else None,
    }


def group_rows(rows: list[dict[str, Any]], key_fn) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(key_fn(row))].append(row)

    items = [{"key": key, **summarize_decision_rows(values)} for key, values in grouped.items()]
    return sorted(items, key=lambda item: (item.get("filled", 0), item.get("trade_candidates", 0), item["key"]), reverse=True)


def extract_strategy_results_from_cycles(cycles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for cycle in cycles:
        cycle_id = cycle["cycle_id"]
        summary = cycle.get("summary") or {}
        strategy_section = summary.get("strategy_engine") or {}
        for item in strategy_section.get("results", []):
            if isinstance(item, dict):
                enriched = dict(item)
                enriched["cycle_id"] = cycle_id
                results.append(enriched)
    return results


def extract_risk_results_from_cycles(cycles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for cycle in cycles:
        cycle_id = cycle["cycle_id"]
        summary = cycle.get("summary") or {}
        risk_section = summary.get("risk_engine") or {}
        for item in risk_section.get("results", []):
            if isinstance(item, dict):
                enriched = dict(item)
                enriched["cycle_id"] = cycle_id
                results.append(enriched)
    return results


def score_component_summary(strategy_results: list[dict[str, Any]]) -> dict[str, Any]:
    component_values: dict[str, list[float]] = defaultdict(list)
    component_hits: dict[str, int] = defaultdict(int)

    for item in strategy_results:
        breakdown = item.get("score_breakdown") or item.get("breakdown") or item.get("best_strategy_breakdown") or {}
        if not isinstance(breakdown, dict):
            continue

        for key, value in breakdown.items():
            if isinstance(value, bool):
                if value:
                    component_hits[str(key)] += 1
            elif isinstance(value, (int, float)):
                component_values[str(key)].append(float(value))
            elif isinstance(value, dict):
                score = value.get("score") or value.get("points") or value.get("value")
                if isinstance(score, (int, float)):
                    component_values[str(key)].append(float(score))
                if value.get("passed") is True or value.get("active") is True:
                    component_hits[str(key)] += 1

    items = []
    for key in sorted(set(component_values.keys()) | set(component_hits.keys())):
        values = component_values.get(key, [])
        items.append({
            "component": key,
            "count": len(values),
            "average_score": round(sum(values) / len(values), 4) if values else None,
            "max_score": round(max(values), 4) if values else None,
            "min_score": round(min(values), 4) if values else None,
            "hits": component_hits.get(key, 0),
        })

    return {
        "count": len(items),
        "items": items,
        "note": "Score component extraction is best-effort because strategy result payloads may vary by phase.",
    }


def risk_rejection_summary(risk_results: list[dict[str, Any]]) -> dict[str, Any]:
    by_reason: dict[str, int] = defaultdict(int)
    by_symbol: dict[str, int] = defaultdict(int)
    rejected = []
    rejection_count = 0

    for item in risk_results:
        approved = bool(item.get("approved", item.get("risk_decision") == "approved"))
        if approved:
            continue

        symbol = str(item.get("symbol") or "unknown").upper()
        by_symbol[symbol] += 1

        reasons = item.get("reason_codes") or item.get("reasons") or []
        if isinstance(reasons, str):
            reasons = [reasons]
        if not reasons:
            reasons = ["unknown"]

        rejection_count += 1
        if not isinstance(reasons, list):
            reasons = ["unknown"]
        reason_labels = [str(reason)[:128] for reason in reasons]
        for reason in reason_labels:
            by_reason[reason] += 1
        if len(rejected) < 100:
            rejected.append({"cycle_id": item.get("cycle_id"), "symbol": symbol,
                             "approved": False, "reason_codes": reason_labels[:20]})

    return {
        "rejections": rejection_count,
        "by_reason": dict(sorted(by_reason.items(), key=lambda x: x[1], reverse=True)),
        "by_symbol": dict(sorted(by_symbol.items(), key=lambda x: x[1], reverse=True)),
        "items": rejected,
    }


def _closed_position_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if str(item.get("status") or "").lower() == "closed"]


def _hold_minutes(item: dict[str, Any]) -> float | None:
    opened = _parse_dt(item.get("opened_at"))
    closed = _parse_dt(item.get("closed_at"))
    if opened is None or closed is None:
        return None
    try:
        return max((closed - opened).total_seconds() / 60.0, 0.0)
    except Exception:
        return None


def _trade_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    trades = len(items)
    gross = sum(_to_float(item.get("gross_realized_pnl")) for item in items)
    net = sum(_to_float(item.get("net_realized_pnl")) for item in items)
    fees = sum(_to_float(item.get("fees_paid")) for item in items)
    wins = sum(1 for item in items if _to_float(item.get("net_realized_pnl")) > 0)
    hold_values = [value for value in (_hold_minutes(item) for item in items) if value is not None]

    return {
        "trades": trades,
        "gross_pnl": round(gross, 8),
        "net_pnl": round(net, 8),
        "total_fees": round(fees, 8),
        "win_rate": _rate(wins, trades),
        "expectancy": round(net / trades, 8) if trades else 0.0,
        "avg_hold_minutes": round(sum(hold_values) / len(hold_values), 4) if hold_values else 0.0,
    }


def build_strategy_trade_summary_v2(items: list[dict[str, Any]], scores_by_position: dict[int, float]) -> dict[str, Any]:
    closed = _closed_position_items(items)
    stats = _trade_stats(closed)

    scores = [
        score for score in (scores_by_position.get(item["position_id"]) for item in closed)
        if score is not None
    ]

    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in closed:
        by_symbol[str(item.get("symbol") or "unknown").upper()].append(item)

    symbol_pnls = [
        (symbol, sum(_to_float(item.get("net_realized_pnl")) for item in rows))
        for symbol, rows in by_symbol.items()
    ]
    symbol_pnls.sort(key=lambda pair: pair[1], reverse=True)

    gross = stats["gross_pnl"]
    fees = stats["total_fees"]

    return {
        "total_closed_trades": stats["trades"],
        "gross_pnl": stats["gross_pnl"],
        "net_pnl": stats["net_pnl"],
        "total_fees": stats["total_fees"],
        "avg_trade_score": round(sum(scores) / len(scores), 4) if scores else None,
        "avg_hold_minutes": stats["avg_hold_minutes"],
        "best_symbol": symbol_pnls[0][0] if symbol_pnls else None,
        "worst_symbol": symbol_pnls[-1][0] if symbol_pnls else None,
        "fee_to_gross_ratio": round(fees / abs(gross), 6) if gross else None,
    }


def build_strategy_score_buckets_v2(items: list[dict[str, Any]], scores_by_position: dict[int, float]) -> list[dict[str, Any]]:
    closed = _closed_position_items(items)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in closed:
        score = scores_by_position.get(item["position_id"])
        grouped[_score_bucket(score)].append(item)

    order = {"unknown": -1, "<60": 0, "60-69": 1, "70-74": 2, "75-79": 3, "80-84": 4, "85-89": 5, "90+": 6}
    rows = []

    for bucket, bucket_items in grouped.items():
        stats = _trade_stats(bucket_items)
        rows.append({"bucket_label": bucket, **stats})

    return sorted(rows, key=lambda row: order.get(row["bucket_label"], -1))


def build_strategy_symbols_v2(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    closed = _closed_position_items(items)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in closed:
        grouped[str(item.get("symbol") or "unknown").upper()].append(item)

    rows = []
    for symbol, symbol_items in grouped.items():
        stats = _trade_stats(symbol_items)

        stop_hits = 0
        tp1_hits = 0
        tp2_hits = 0
        tp3_hits = 0
        for item in symbol_items:
            exit_reason = str(item.get("exit_reason") or "").lower()
            tp_hits = item.get("tp_hits") or {}
            if "stop" in exit_reason:
                stop_hits += 1
            if bool(tp_hits.get("tp1")):
                tp1_hits += 1
            if bool(tp_hits.get("tp2")):
                tp2_hits += 1
            if bool(tp_hits.get("tp3")):
                tp3_hits += 1

        trades = stats["trades"]
        gross = stats["gross_pnl"]
        fees = stats["total_fees"]

        rows.append({
            "symbol": symbol,
            **stats,
            "stop_out_rate": _rate(stop_hits, trades),
            "tp1_rate": _rate(tp1_hits, trades),
            "tp2_rate": _rate(tp2_hits, trades),
            "tp3_rate": _rate(tp3_hits, trades),
            "fee_to_gross_ratio": round(fees / abs(gross), 6) if gross else None,
        })

    return sorted(rows, key=lambda row: row["net_pnl"], reverse=True)


def build_holding_times_v2(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = _closed_position_items(items)
    hold_values = [value for value in (_hold_minutes(item) for item in closed) if value is not None]
    winner_holds = [
        value for item in closed
        if _to_float(item.get("net_realized_pnl")) > 0
        for value in [_hold_minutes(item)]
        if value is not None
    ]
    loser_holds = [
        value for item in closed
        if _to_float(item.get("net_realized_pnl")) < 0
        for value in [_hold_minutes(item)]
        if value is not None
    ]

    median = None
    if hold_values:
        ordered = sorted(hold_values)
        mid = len(ordered) // 2
        median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in closed:
        hold = _hold_minutes(item)
        if hold is None:
            continue
        if hold < 5:
            label = "<5m"
        elif hold < 15:
            label = "5-15m"
        elif hold < 30:
            label = "15-30m"
        elif hold < 60:
            label = "30-60m"
        elif hold < 240:
            label = "1-4h"
        else:
            label = "4h+"
        buckets[label].append(item)

    order = {"<5m": 0, "5-15m": 1, "15-30m": 2, "30-60m": 3, "1-4h": 4, "4h+": 5}
    bucket_rows = []
    for label, bucket_items in buckets.items():
        bucket_rows.append({
            "bucket_label": label,
            "trades": len(bucket_items),
            "winners": sum(1 for item in bucket_items if _to_float(item.get("net_realized_pnl")) > 0),
            "losers": sum(1 for item in bucket_items if _to_float(item.get("net_realized_pnl")) < 0),
            "gross_pnl": round(sum(_to_float(item.get("gross_realized_pnl")) for item in bucket_items), 8),
            "net_pnl": round(sum(_to_float(item.get("net_realized_pnl")) for item in bucket_items), 8),
        })

    return {
        "summary": {
            "avg_hold_minutes": _avg(hold_values) or 0.0,
            "median_hold_minutes": round(median, 4) if median is not None else 0.0,
            "avg_winner_hold_minutes": _avg(winner_holds) or 0.0,
            "avg_loser_hold_minutes": _avg(loser_holds) or 0.0,
            "immediate_stopouts_count": sum(
                1 for item in closed
                if _to_float(item.get("net_realized_pnl")) < 0
                and (_hold_minutes(item) is not None and _hold_minutes(item) < 5)
            ),
            "fast_winners_count": sum(
                1 for item in closed
                if _to_float(item.get("net_realized_pnl")) > 0
                and (_hold_minutes(item) is not None and _hold_minutes(item) < 15)
            ),
        },
        "items": sorted(bucket_rows, key=lambda row: order.get(row["bucket_label"], 99)),
    }


def build_exit_outcomes_v2(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = _closed_position_items(items)
    total = len(closed)

    exit_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stop_count = 0
    tp1_count = 0
    tp2_count = 0
    tp3_count = 0

    for item in closed:
        exit_reason = str(item.get("exit_reason") or "").lower()
        tp_hits = item.get("tp_hits") or {}

        if "stop" in exit_reason:
            exit_type = "STOP_LOSS"
            stop_count += 1
        elif bool(tp_hits.get("tp3")):
            exit_type = "TP3"
        elif bool(tp_hits.get("tp2")):
            exit_type = "TP2"
        elif bool(tp_hits.get("tp1")):
            exit_type = "TP1"
        else:
            exit_type = "UNKNOWN"

        if bool(tp_hits.get("tp1")):
            tp1_count += 1
        if bool(tp_hits.get("tp2")):
            tp2_count += 1
        if bool(tp_hits.get("tp3")):
            tp3_count += 1

        exit_groups[exit_type].append(item)

    rows = []
    order = {"STOP_LOSS": 0, "TP1": 1, "TP2": 2, "TP3": 3, "UNKNOWN": 4}
    for exit_type, group_items in exit_groups.items():
        net_values = [_to_float(item.get("net_realized_pnl")) for item in group_items]
        rows.append({
            "exit_type": exit_type,
            "executions": len(group_items),
            "avg_realized_pnl": round(sum(net_values) / len(net_values), 8) if net_values else None,
            "total_realized_pnl": round(sum(net_values), 8),
            "total_fees": round(sum(_to_float(item.get("fees_paid")) for item in group_items), 8),
        })

    return {
        "summary": {
            "stop_loss_rate": _rate(stop_count, total),
            "tp1_rate": _rate(tp1_count, total),
            "tp2_rate": _rate(tp2_count, total),
            "tp3_rate": _rate(tp3_count, total),
        },
        "items": sorted(rows, key=lambda row: order.get(row["exit_type"], 99)),
    }


def build_fee_pressure_v2(items: list[dict[str, Any]], symbols=None) -> dict[str, Any]:
    if symbols is None:
        symbols = build_strategy_symbols_v2(items)
    total_fees = sum(_to_float(row.get("total_fees")) for row in symbols)
    gross = sum(_to_float(row.get("gross_pnl")) for row in symbols)
    trades = sum(int(row.get("trades") or 0) for row in symbols)

    worst_fee_symbol = None
    best_fee_efficiency_symbol = None
    if symbols:
        worst_fee_symbol = max(symbols, key=lambda row: _to_float(row.get("total_fees")))["symbol"]
        efficient = [row for row in symbols if row.get("fee_to_gross_ratio") is not None]
        if efficient:
            best_fee_efficiency_symbol = min(efficient, key=lambda row: _to_float(row.get("fee_to_gross_ratio")))["symbol"]

    rows = [
        {
            "symbol": row["symbol"],
            "gross_pnl": row["gross_pnl"],
            "total_fees": row["total_fees"],
            "net_pnl": row["net_pnl"],
            "avg_fees_per_trade": round(_to_float(row.get("total_fees")) / int(row.get("trades") or 1), 8),
            "fee_to_gross_ratio": row.get("fee_to_gross_ratio"),
        }
        for row in symbols
    ]

    return {
        "summary": {
            "total_fees": round(total_fees, 8),
            "fee_to_gross_ratio": round(total_fees / abs(gross), 6) if gross else None,
            "avg_fees_per_trade": round(total_fees / trades, 8) if trades else 0.0,
            "worst_fee_symbol": worst_fee_symbol,
            "best_fee_efficiency_symbol": best_fee_efficiency_symbol,
        },
        "items": sorted(rows, key=lambda row: _to_float(row.get("fee_to_gross_ratio"), -1), reverse=True),
    }


def _error(source: str, exc: Exception | str) -> dict[str, Any]:
    return {"source": source, "error": str(exc)[:256]}


def _capture(source, func, errors, fallback=None):
    try:
        return func()
    except Exception as exc:
        errors.append(_error(source, exc))
        return fallback


def _positions_and_scores(account_id, limit, errors):
    items, position_error = fetch_position_items_from_performance_v2(account_id, limit)
    if position_error:
        errors.append({"source": "position_outcomes", **position_error})
        return None, {}, attribution_metadata([], {}, limit, "position_source_unavailable"), position_error
    ids = [int(item["position_id"]) for item in _closed_position_items(items)]
    scores = _capture("score_attribution", lambda: resolve_trade_scores(account_id, ids), errors)
    metadata = attribution_metadata(ids, scores or {}, limit, "score_attribution_failed" if scores is None else None)
    return items, scores or {}, metadata, None


def get_strategy_analytics_v2_bundle(account_id: int, limit: int | None = None, cycle_limit: int = 100) -> dict[str, Any]:
    limit = bounded_limit(limit)
    cycle_limit = bounded_cycle_limit(cycle_limit)
    errors = []
    # Retrieve the authoritative account totals and bounded position sample first.
    balance = _capture("account_balance", lambda: fetch_account_balance_pnl(account_id), errors)
    if balance is None and not any(e["source"] == "account_balance" for e in errors):
        errors.append(_error("account_balance", "account_balance_not_found"))
    decisions = _capture("decision_analytics", lambda: fetch_decision_rows(account_id, limit), errors)
    items, scores, attribution, position_error = _positions_and_scores(account_id, limit, errors)
    cycles = _capture("cycle_analytics", lambda: fetch_cycle_summaries(account_id, cycle_limit), errors)

    trade_summary = None
    symbols = []
    score_buckets = []
    holding_times = None
    exit_outcomes = None
    fee_pressure = None
    if items is not None:
        trade_summary = build_strategy_trade_summary_v2(items, scores)
        trade_summary = apply_account_balance_pnl_to_trade_summary(trade_summary, balance)
        trade_summary["pnl_source"] = "account_balances" if balance is not None else "position_sample"
        if attribution["error"] is None:
            score_buckets = build_strategy_score_buckets_v2(items, scores)
        symbols = build_strategy_symbols_v2(items)
        holding_times = build_holding_times_v2(items)
        exit_outcomes = build_exit_outcomes_v2(items)
        fee_pressure = build_fee_pressure_v2(items, symbols)

    sections = {
        "position_outcomes": items is not None,
        "score_attribution": items is not None and attribution["error"] is None,
        "account_balance": balance is not None,
        "decision_analytics": decisions is not None,
        "cycle_analytics": cycles is not None,
    }
    # If only account balance is available, still distinguish actual balance data
    # from an unavailable position sample; no zero-trade summary is synthesized.
    return {
        "ok": all(sections.values()),
        "partial": not all(sections.values()),
        "strategy_analytics_v2_version": STRATEGY_ANALYTICS_V2_VERSION,
        "account_id": account_id,
        "summary": trade_summary,
        "trade_summary": trade_summary,  # compatibility for direct evaluator consumers
        "account_balance_pnl": balance,
        "decision_summary": summarize_decision_rows(decisions) if decisions is not None else None,
        "regimes": group_rows(decisions, lambda row: _regime_bucket(row.get("strategy_regime"))) if decisions is not None else [],
        "setups": group_rows(decisions, lambda row: _normalize_strategy_name(row.get("best_strategy_candidate"))) if decisions is not None else [],
        "score_buckets": score_buckets,
        "symbols": symbols,
        "holding_times": holding_times,
        "exit_outcomes": exit_outcomes,
        "fee_pressure": fee_pressure,
        "score_components": score_component_summary(extract_strategy_results_from_cycles(cycles)) if cycles is not None else None,
        "risk_rejections": risk_rejection_summary(extract_risk_results_from_cycles(cycles)) if cycles is not None else None,
        "positions": {"count": len(items), "closed_count": len(_closed_position_items(items))} if items is not None else None,
        "position_source_error": position_error,
        "score_attribution": attribution,
        "sample": {
            "position_limit": limit,
            "decision_limit": limit,
            "decision_rows": len(decisions) if decisions is not None else None,
            "cycle_limit": cycle_limit,
            "cycle_rows": len(cycles) if cycles is not None else None,
            "pnl_scope": "account_balances" if balance is not None else "bounded_position_sample",
        },
        "sections": sections,
        "errors": errors,
        "pnl_convention": {
            "source": "account_balances for top-line pnl when available; bounded Performance V2 position sample for attribution tables",
            "gross_pnl": "account_balances.realized_pnl",
            "net_pnl": "account_balances.realized_pnl - account_balances.fees_paid_total",
            "fees": "account_balances.fees_paid_total",
        },
    }


def _base(account_id, **fields):
    return {"ok": True, "account_id": account_id,
            "strategy_analytics_v2_version": STRATEGY_ANALYTICS_V2_VERSION, **fields}


def get_strategy_analytics_v2_summary(account_id: int, limit: int | None = None):
    limit = bounded_limit(limit)
    errors = []
    items, scores, attribution, position_error = _positions_and_scores(account_id, limit, errors)
    balance = _capture("account_balance", lambda: fetch_account_balance_pnl(account_id), errors)
    decisions = _capture("decision_analytics", lambda: fetch_decision_rows(account_id, limit), errors)
    summary = apply_account_balance_pnl_to_trade_summary(
        build_strategy_trade_summary_v2(items, scores), balance
    ) if items is not None else None
    if summary is not None:
        summary["pnl_source"] = "account_balances" if balance is not None else "position_sample"
    result = _base(account_id, summary=summary, account_balance_pnl=balance,
                   decision_summary=summarize_decision_rows(decisions) if decisions is not None else None,
                   position_source_error=position_error, score_attribution=attribution, errors=errors)
    result["ok"] = not errors
    return result


def get_strategy_analytics_v2_regimes(account_id: int, limit: int | None = None):
    return _base(account_id, items=group_rows(fetch_decision_rows(account_id, limit),
                                            lambda row: _regime_bucket(row.get("strategy_regime"))))


def get_strategy_analytics_v2_setups(account_id: int, limit: int | None = None):
    return _base(account_id, items=group_rows(fetch_decision_rows(account_id, limit),
                                            lambda row: _normalize_strategy_name(row.get("best_strategy_candidate"))))


def get_strategy_analytics_v2_score_buckets(account_id: int, limit: int | None = None):
    limit = bounded_limit(limit)
    errors = []
    items, scores, attribution, position_error = _positions_and_scores(account_id, limit, errors)
    result = _base(account_id,
        items=build_strategy_score_buckets_v2(items, scores) if items is not None and not errors else [],
        score_attribution=attribution, position_source_error=position_error, errors=errors)
    result["ok"] = not errors
    return result


def get_strategy_analytics_v2_symbols(account_id: int, limit: int | None = None):
    items, error = fetch_position_items_from_performance_v2(account_id, bounded_limit(limit))
    result = _base(account_id, items=build_strategy_symbols_v2(items) if not error else [],
                   position_source_error=error)
    result["ok"] = error is None
    return result


def get_strategy_analytics_v2_score_components(account_id: int, cycle_limit: int = 100):
    cycles = fetch_cycle_summaries(account_id, cycle_limit)
    results = extract_strategy_results_from_cycles(cycles)
    return _base(account_id, cycle_count=len(cycles), strategy_result_count=len(results),
                 score_components=score_component_summary(results))


def get_strategy_analytics_v2_risk_rejections(account_id: int, cycle_limit: int = 100):
    cycles = fetch_cycle_summaries(account_id, cycle_limit)
    results = extract_risk_results_from_cycles(cycles)
    return _base(account_id, cycle_count=len(cycles), risk_result_count=len(results),
                 risk_rejections=risk_rejection_summary(results))
