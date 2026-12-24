from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from math import isfinite
from statistics import median
from typing import Any, Iterable

from db import get_conn
from execution_metrics import score_bucket


PHASE19A_RESEARCH_ANALYTICS_VERSION = "phase19a_position_research_analytics_hf1"
PHASE19E_RESEARCH_ANALYTICS_VERSION = "phase19e_v2_entry_diagnostics_hf2"
V2_NAME = "tradetower_portfolio_v2"


def _number(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if isfinite(result) else default


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _nested(value: Any, *path: str) -> Any:
    current = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _quantile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = max(0.0, min(1.0, fraction)) * (len(ordered) - 1)
    lower = int(index)
    upper = min(len(ordered) - 1, lower + 1)
    weight = index - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _fetch_run(run_id: int) -> dict[str, Any] | None:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT row_to_json(r) FROM backtest_runs r WHERE run_id=%s", (run_id,))
        row = cur.fetchone()
        return row[0] if row else None


def _fetch_rows(table: str, run_id: int, order_by: str) -> list[dict[str, Any]]:
    allowed = {
        "backtest_positions",
        "backtest_trades",
        "backtest_orders",
        "backtest_position_events",
    }
    if table not in allowed:
        raise ValueError("unsupported_research_table")
    with get_conn() as conn, conn.cursor() as cur:
        if table == "backtest_position_events":
            cur.execute("SELECT to_regclass('public.backtest_position_events')")
            if not (cur.fetchone() or [None])[0]:
                return []
        cur.execute(
            f"SELECT row_to_json(t) FROM (SELECT * FROM {table} WHERE run_id=%s ORDER BY {order_by}) t",
            (run_id,),
        )
        return [row[0] for row in cur.fetchall()]


def _fetch_log_event_counts(run_id: int) -> dict[str, int]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_type, COUNT(*) FROM backtest_logs WHERE run_id=%s GROUP BY event_type",
            (run_id,),
        )
        return {str(row[0] or "unknown").upper(): int(row[1] or 0) for row in cur.fetchall()}


def _position_signal(position: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    metadata = _mapping(position.get("metadata_json"))
    debug = _mapping(metadata.get("debug"))
    signal = _mapping(debug.get("strategy_signal"))
    return metadata, debug, signal


def _position_regime_reason(debug: dict[str, Any]) -> str:
    snapshot = _mapping(debug.get("market_snapshot_v2"))
    reason = _nested(
        snapshot,
        "timeframes",
        "15m",
        "regime_inputs",
        "v1_regime_detection_inputs",
        "reason",
    )
    return str(reason or "unknown")


def _position_bos(signal: dict[str, Any]) -> str:
    bos = _mapping(_nested(signal, "entry_validation", "details", "bos"))
    if not bos:
        return "not_recorded"
    if bool(bos.get("detected")):
        bars_ago = _number(bos.get("bars_ago"), None)
        if bars_ago is not None and bars_ago <= 2:
            return "detected_fresh"
        if bars_ago is not None and bars_ago <= 5:
            return "detected_recent"
        return "detected_older"
    return "absent"


def _position_htf_context(signal: dict[str, Any]) -> str:
    validation = _mapping(signal.get("entry_validation"))
    passed = {str(item) for item in _list(validation.get("passed_conditions"))}
    details = _mapping(validation.get("details"))
    if {
        "HTF_NEUTRAL_FAST_RALLY_OVERRIDE",
        "HTF_NEUTRAL_FAST_CORRECTION_OVERRIDE",
    } & passed:
        return "neutral_fast_move_override"
    htf_trend = str(details.get("htf_trend") or "").lower()
    if htf_trend in {"bullish", "bearish"}:
        return "directionally_aligned"
    if htf_trend == "neutral":
        return "neutral_without_recorded_override"
    if "HTF_NOT_OPPOSING" in passed:
        return "not_opposing_legacy"
    return "not_recorded"


def _score_components(signal: dict[str, Any]) -> dict[str, float]:
    # The production strategy signal persists score components at the top-level
    # ``score_breakdown`` key. Retain the older nested shape for compatibility
    # with proxy/legacy runs.
    raw = _mapping(signal.get("score_breakdown"))
    if not raw:
        raw = _mapping(_nested(signal, "score_result", "breakdown"))
    result: dict[str, float] = {}
    for name, value in raw.items():
        points = _number(_mapping(value).get("points") if isinstance(value, dict) else value, None)
        if points is not None:
            result[str(name)] = points
    return result


def _path_metrics(metadata: dict[str, Any]) -> dict[str, Any]:
    path = _mapping(metadata.get("research_path"))
    if not path:
        return {}
    return {
        "mfe_pnl": _number(path.get("mfe_pnl"), None),
        "mae_pnl": _number(path.get("mae_pnl"), None),
        "mfe_r": _number(path.get("mfe_r"), None),
        "mae_r": _number(path.get("mae_r"), None),
        "mfe_time": path.get("mfe_time"),
        "mae_time": path.get("mae_time"),
        "resolution": path.get("resolution"),
        "entry_candle_excluded": bool(path.get("entry_candle_excluded", False)),
        "intrabar_ordering_known": bool(path.get("intrabar_ordering_known", False)),
    }


def _v2_position_diagnostics(position: dict[str, Any], debug: dict[str, Any]) -> dict[str, Any]:
    v = _mapping(debug.get("v2"))
    ctx = _mapping(v.get("context"))
    side = str(position.get("side") or "").lower()
    direction = ctx.get("direction")
    side_direction = {"long": 1, "short": -1}.get(side)
    local = ("neutral" if direction == 0 else
             "aligned" if direction in (-1, 1) and direction == side_direction else
             "opposing" if direction in (-1, 1) and side_direction is not None else "not_recorded")
    btc = v.get("btc_context")
    btc_relation = ("self_reference" if position.get("symbol") == "BTCUSDT" and btc in {"bullish", "bearish", "neutral"}
                    else "neutral" if btc == "neutral"
                    else "aligned" if (btc, side) in {("bullish", "long"), ("bearish", "short")}
                    else "opposing" if btc in {"bullish", "bearish"} and side_direction is not None
                    else "not_recorded")
    corr = _number(v.get("btc_return_correlation72h"), None)
    corr_band = ("not_recorded" if corr is None else
                 "negative" if corr < 0 else "0–0.5" if corr < .5 else
                 "0.5–0.8" if corr < .8 else "0.8–1")
    plan = _mapping(v.get("plan"))
    entry, stop, atr = (_number(plan.get("entry")), _number(plan.get("stop")), _number(ctx.get("atr1h")))
    stop_atr = abs(entry - stop) / atr if entry is not None and stop is not None and atr is not None and atr > 0 else None
    stop_band = ("not_recorded" if stop_atr is None else
                 "<1 ATR" if stop_atr < 1 else "1–2 ATR" if stop_atr < 2 else "2+ ATR")
    model = _mapping(v.get("regime_model"))
    state = model.get("active_state")
    probability = _number(_mapping(model.get("probabilities")).get(state), None) if isinstance(state, str) else None
    probability_band = ("not_recorded" if probability is None else
                        "45–65%" if probability < .65 else "65–80%" if probability < .80 else "80–90%" if probability < .90 else "90–100%")
    return {
        "v21_active_state": str(state or "not_recorded"),
        "v21_state_probability_band": probability_band,
        "v2_metadata_present": bool(v),
        "v2_subregime": str(ctx.get("subregime") or "not_recorded"),
        "v2_entry_reason": str(v.get("reason") or "not_recorded"),
        "v2_htf_alignment": local,
        "v2_btc_context": str(btc or "not_recorded"),
        "v2_btc_relation": btc_relation,
        "v2_btc_correlation_band": corr_band,
        "v2_planned_stop_atr_band": stop_band,
    }


def _position_record(position: dict[str, Any], is_v2: bool = False) -> dict[str, Any]:
    metadata, debug, signal = _position_signal(position)
    candidate = _mapping(debug.get("candidate_filter_context"))
    net = _number(position.get("realized_pnl"), 0.0) or 0.0
    fees = abs(_number(position.get("fees"), 0.0) or 0.0)
    gross = net + fees
    entry = _number(position.get("entry_price"), _number(metadata.get("entry"), 0.0)) or 0.0
    original_stop = _number(metadata.get("original_stop"), _number(metadata.get("stop"), None))
    original_qty = _number(metadata.get("original_qty"), _number(position.get("size"), 0.0)) or 0.0
    initial_risk = abs(entry - original_stop) * original_qty if original_stop is not None else 0.0
    realized_r = net / initial_risk if initial_risk > 0 else None
    opened = _parse_time(position.get("entry_time"))
    closed = _parse_time(position.get("exit_time"))
    hold_seconds = max(0.0, (closed - opened).total_seconds()) if opened and closed else None
    v2 = _mapping(debug.get("v2")) if is_v2 else {}
    v2_diagnostics = _v2_position_diagnostics(position, debug) if is_v2 else {}
    selected_strategy = str(
        v2.get("sleeve")
        or signal.get("selected_strategy")
        or _nested(signal, "regime_route", "selected_strategy")
        or metadata.get("selected_strategy")
        or "unknown"
    )
    # V2.0 uses a fixed eligibility marker, not an alpha score.
    score = None if is_v2 else _number(signal.get("score"), _number(metadata.get("score"), None))
    return {
        **v2_diagnostics,
        "position_id": position.get("position_id"),
        "symbol": str(position.get("symbol") or metadata.get("symbol") or "unknown"),
        "side": str(position.get("side") or metadata.get("side") or "unknown").lower(),
        "entry_regime": str(v2.get("regime") or position.get("regime") or signal.get("regime") or metadata.get("regime") or "unknown"),
        "selected_strategy": selected_strategy,
        "strategy_score": score,
        "candidate_score": None if is_v2 else _number(candidate.get("candidate_score"), None),
        "score_bucket": score_bucket(score),
        "net_pnl": net,
        "gross_pnl": gross,
        "fees": fees,
        "realized_r": realized_r,
        "initial_risk": initial_risk or None,
        "hold_seconds": hold_seconds,
        "close_reason": str(position.get("exit_reason") or "unknown"),
        "regime_reason": str(_nested(v2, "context", "subregime") or "unknown") if is_v2 else _position_regime_reason(debug),
        "bos_status": "not_recorded" if is_v2 else _position_bos(signal),
        "htf_context": v2_diagnostics["v2_htf_alignment"] if is_v2 else _position_htf_context(signal),
        "score_components": {} if is_v2 else _score_components(signal),
        "path": _path_metrics(metadata),
    }


def _summary(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    items = list(records)
    nets = [float(item.get("net_pnl") or 0.0) for item in items]
    gross = sum(float(item.get("gross_pnl") or 0.0) for item in items)
    fees = sum(abs(float(item.get("fees") or 0.0)) for item in items)
    wins = [value for value in nets if value > 0]
    losses = [value for value in nets if value < 0]
    r_values = [float(value) for value in (item.get("realized_r") for item in items) if value is not None]
    hold_values = [float(value) for value in (item.get("hold_seconds") for item in items) if value is not None]
    return {
        "positions": len(items),
        "gross_pnl": gross,
        "net_pnl": sum(nets),
        "fees": fees,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(items) if items else None,
        "profit_factor": sum(wins) / abs(sum(losses)) if losses else None,
        "expectancy": sum(nets) / len(items) if items else None,
        "average_r": sum(r_values) / len(r_values) if r_values else None,
        "median_pnl": median(nets) if nets else None,
        "p25_pnl": _quantile(nets, 0.25),
        "p75_pnl": _quantile(nets, 0.75),
        "average_hold_seconds": sum(hold_values) / len(hold_values) if hold_values else None,
    }


def _breakdown(records: list[dict[str, Any]], fields: list[str]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        key = tuple(str(record.get(field) or "unknown") for field in fields)
        groups[key].append(record)
    rows = []
    for key, items in groups.items():
        rows.append({
            "key": " / ".join(key),
            "dimensions": {field: value for field, value in zip(fields, key)},
            **_summary(items),
        })
    rows.sort(key=lambda item: (-int(item["positions"]), -float(item["net_pnl"])))
    return rows


def _score_component_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    components: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for record in records:
        for name, points in _mapping(record.get("score_components")).items():
            numeric = _number(points, None)
            if numeric is not None:
                components[str(name)].append((numeric, float(record.get("net_pnl") or 0.0)))
    rows = []
    for name, values in components.items():
        points = [item[0] for item in values]
        pnl = [item[1] for item in values]
        rows.append({
            "component": name,
            "positions": len(values),
            "average_points": sum(points) / len(points),
            "min_points": min(points),
            "max_points": max(points),
            "net_pnl": sum(pnl),
            "win_rate": sum(1 for value in pnl if value > 0) / len(pnl),
        })
    rows.sort(key=lambda item: item["component"])
    return rows


def _score_comparison(records: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [
        (float(record["candidate_score"]), float(record["strategy_score"]))
        for record in records
        if record.get("candidate_score") is not None and record.get("strategy_score") is not None
    ]
    deltas = [strategy - candidate for candidate, strategy in pairs]
    return {
        "positions": len(pairs),
        "coverage": len(pairs) / len(records) if records else 0.0,
        "average_candidate_score": sum(item[0] for item in pairs) / len(pairs) if pairs else None,
        "average_strategy_score": sum(item[1] for item in pairs) / len(pairs) if pairs else None,
        "average_delta": sum(deltas) / len(deltas) if deltas else None,
        "note": "Candidate filtering is a lenient pre-screen; the final strategy score owns the trade threshold.",
    }


def _decision_funnel(
    records: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    log_counts: dict[str, int],
) -> dict[str, Any]:
    entry_orders = [order for order in orders if _order_role(order) == "entry"]
    return {
        "entry_orders_submitted": len(entry_orders),
        "entry_orders_filled": sum(1 for order in entry_orders if str(order.get("status") or "").lower() == "filled"),
        "closed_positions": len(records),
        "production_risk_rejections": log_counts.get("RISK_ENTRY_REJECTED", 0),
        "guardian_rejections": log_counts.get("GUARDIAN_ENTRY_REJECTED", 0),
        "candidate_rejections_available": False,
        "note": "Candidate-filter rejection totals are not reconstructed from sampled cycle logs.",
    }


def _position_events_by_id(events: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        try:
            position_id = int(event.get("position_id"))
        except (TypeError, ValueError):
            continue
        grouped[position_id].append(event)
    return grouped


def _outcome_name(record: dict[str, Any], events: list[dict[str, Any]]) -> str:
    event_types = [str(event.get("event_type") or "").upper() for event in events]
    reason = str(record.get("close_reason") or "").upper()
    has_tp1 = "TP1_FILLED" in event_types
    has_tp2 = "TP2_FILLED" in event_types
    has_tp3 = "TP3_FILLED" in event_types or reason == "TP3"
    has_sl2 = any(value.endswith("SL2_FILLED") for value in event_types)
    stopped = "STOP_LOSS" in reason or "STOP_LOSS_FILLED" in event_types
    if has_tp3:
        return "full_tp3"
    if reason == "END_OF_BACKTEST" or "END_OF_BACKTEST_CLOSED" in event_types:
        return "end_of_backtest"
    if has_sl2 and stopped:
        return "sl2_then_stop"
    if has_sl2:
        return "sl2_then_other_close"
    if stopped and has_tp2:
        return "tp1_tp2_then_stop"
    if stopped and has_tp1:
        return "tp1_then_stop"
    if stopped:
        return "direct_stop"
    if has_tp2:
        return "tp1_tp2_then_other_close"
    if has_tp1:
        return "tp1_then_other_close"
    return "other"


def _outcome_paths(records: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped_events = _position_events_by_id(events)
    paths: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        try:
            position_id = int(record.get("position_id"))
        except (TypeError, ValueError):
            position_id = -1
        paths[_outcome_name(record, grouped_events.get(position_id, []))].append(record)
    rows = [{"key": key, **_summary(items)} for key, items in paths.items()]
    rows.sort(key=lambda item: (-int(item["positions"]), item["key"]))
    return rows


def _order_details(order: dict[str, Any]) -> dict[str, Any]:
    return _mapping(order.get("details_json"))


def _order_position_id(order: dict[str, Any]) -> int | None:
    details = _order_details(order)
    for candidate in (
        details.get("position_id"),
        _nested(details, "order_lifecycle", "position_id"),
        _nested(details, "entry_order_evaluation", "position_id"),
    ):
        try:
            return int(candidate)
        except (TypeError, ValueError):
            continue
    return None


def _order_role(order: dict[str, Any]) -> str:
    details = _order_details(order)
    role = str(details.get("role") or _nested(details, "order_lifecycle", "role") or "").lower()
    reason = str(order.get("reason") or "").upper()
    order_type = str(order.get("order_type") or "").lower()
    if role in {"entry", "tp1", "tp2", "tp3", "stop_loss", "sl2", "end_of_backtest"}:
        return role
    if "ENTRY" in reason or order_type == "limit_entry":
        return "entry"
    for tp in ("TP1", "TP2", "TP3"):
        if tp in reason:
            return tp.lower()
    if "SL2" in reason:
        return "sl2"
    if "STOP" in reason:
        return "stop_loss"
    if "END_OF_BACKTEST" in reason:
        return "end_of_backtest"
    return role or "other"


def _cost_reconciliation(
    run: dict[str, Any],
    records: list[dict[str, Any]],
    trades: list[dict[str, Any]],
    orders: list[dict[str, Any]],
) -> dict[str, Any]:
    filled = [order for order in orders if str(order.get("status") or "").lower() == "filled"]
    role_totals: dict[str, dict[str, Any]] = defaultdict(lambda: {"fills": 0, "fees": 0.0})
    for order in filled:
        role = _order_role(order)
        role_totals[role]["fills"] += 1
        role_totals[role]["fees"] += abs(_number(order.get("fee"), 0.0) or 0.0)
    filled_order_fees = sum(float(row["fees"]) for row in role_totals.values())
    position_fees = sum(float(record.get("fees") or 0.0) for record in records)
    exit_leg_fees = sum(abs(_number(trade.get("fees"), 0.0) or 0.0) for trade in trades)
    run_gross = _number(run.get("gross_pnl"), None)
    run_net = _number(run.get("net_pnl"), None)
    run_fee_delta = abs(run_gross - run_net) if run_gross is not None and run_net is not None else None
    reference = max(position_fees, exit_leg_fees, filled_order_fees, run_fee_delta or 0.0, 1.0)
    tolerance = max(0.01, reference * 1e-6)
    comparisons = {
        "orders_vs_positions": filled_order_fees - position_fees,
        "exit_legs_vs_positions": exit_leg_fees - position_fees,
        "run_delta_vs_positions": (run_fee_delta - position_fees) if run_fee_delta is not None else None,
    }
    comparable = [abs(value) for value in comparisons.values() if value is not None]
    return {
        "filled_order_fees": filled_order_fees,
        "position_fees": position_fees,
        "exit_leg_allocated_fees": exit_leg_fees,
        "run_gross_minus_net": run_fee_delta,
        "tolerance": tolerance,
        "reconciled": bool(comparable) and max(comparable) <= tolerance,
        "differences": comparisons,
        "by_role": [
            {"role": role, "fills": int(values["fills"]), "fees": float(values["fees"])}
            for role, values in sorted(role_totals.items())
        ],
        "notes": [
            "Exit-leg fees include allocated entry fees; do not add them to filled-order fees.",
            "Position fees are the primary position-level lifecycle total.",
        ],
    }


def _sl2_audit(
    run: dict[str, Any],
    records: list[dict[str, Any]],
    orders: list[dict[str, Any]],
) -> dict[str, Any]:
    position_by_id = {int(item["position_id"]): item for item in records if item.get("position_id") is not None}
    sl2_orders = [order for order in orders if _order_role(order) == "sl2"]
    buckets: dict[str, int] = defaultdict(int)
    triggers: dict[str, dict[str, int]] = defaultdict(lambda: {"created": 0, "filled": 0})
    close_reasons: dict[str, int] = defaultdict(int)
    sample_rows = []
    run_completed = str(run.get("status") or "").lower() in {"completed", "failed", "cancelled", "canceled"}
    for order in sl2_orders:
        details = _order_details(order)
        status = str(order.get("status") or "unknown").lower()
        reason = str(order.get("reason") or "unknown").upper()
        trigger_reason = str(details.get("trigger_reason") or reason).upper()
        trigger = "regime_change" if "REGIME" in trigger_reason else "volatility_spike" if "VOLATILITY" in trigger_reason else "unknown"
        triggers[trigger]["created"] += 1
        if status == "filled":
            category = "filled"
            triggers[trigger]["filled"] += 1
        elif status in {"cancelled", "canceled", "expired", "replaced"}:
            category = status
        else:
            position_id = _order_position_id(order)
            position = position_by_id.get(position_id or -1)
            if position and str(position.get("close_reason") or "unknown") != "unknown":
                category = "position_closed_before_fill"
                close_reasons[str(position.get("close_reason") or "unknown").upper()] += 1
            elif run_completed:
                category = "unresolved_after_run"
            else:
                category = "still_open"
        buckets[category] += 1
        if len(sample_rows) < 25:
            sample_rows.append({
                "order_id": order.get("order_id"),
                "position_id": _order_position_id(order),
                "symbol": order.get("symbol"),
                "trigger": trigger,
                "status": status,
                "classification": category,
                "requested_price": _number(order.get("requested_price"), None),
                "created_at": order.get("created_at"),
                "details_available": bool(details),
            })
    return {
        "created": len(sl2_orders),
        "filled": buckets.get("filled", 0),
        "classifications": [{"key": key, "orders": count} for key, count in sorted(buckets.items())],
        "by_trigger": [{"trigger": key, **values} for key, values in sorted(triggers.items())],
        "closed_before_fill_by_position_reason": [
            {"reason": key, "orders": count}
            for key, count in sorted(close_reasons.items())
        ],
        "sample_orders": sample_rows,
        "price_touch_classification_available": False,
        "note": (
            "Historical price-touch causality is not inferred from completed candles. "
            "The audit reports persisted lifecycle outcomes without replaying market data."
        ),
    }


def _path_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    available = [record for record in records if _mapping(record.get("path"))]
    mfe_r = [float(value) for value in (_nested(record, "path", "mfe_r") for record in available) if value is not None]
    mae_r = [float(value) for value in (_nested(record, "path", "mae_r") for record in available) if value is not None]
    captured = []
    for record in available:
        favorable = _nested(record, "path", "mfe_pnl")
        net = _number(record.get("net_pnl"), None)
        if favorable is not None and float(favorable) > 0 and net is not None:
            captured.append(net / float(favorable))
    return {
        "available_positions": len(available),
        "total_positions": len(records),
        "coverage": len(available) / len(records) if records else 0.0,
        "average_mfe_r": sum(mfe_r) / len(mfe_r) if mfe_r else None,
        "average_mae_r": sum(mae_r) / len(mae_r) if mae_r else None,
        "median_mfe_r": median(mfe_r) if mfe_r else None,
        "median_mae_r": median(mae_r) if mae_r else None,
        "average_mfe_captured_ratio": sum(captured) / len(captured) if captured else None,
        "resolution": "5m_candle_extrema",
        "entry_candle_excluded": True,
        "intrabar_ordering_known": False,
        "note": (
            "MAE/MFE is available only for runs created after Phase 19A. "
            "It is diagnostic, excludes the entry candle, and does not affect execution decisions."
        ),
    }


def fetch_backtest_research_analytics(run_id: int) -> dict[str, Any]:
    run = _fetch_run(run_id)
    if not run:
        return {"ok": False, "error": "run_not_found", "run_id": run_id}

    positions = _fetch_rows("backtest_positions", run_id, "position_id")
    trades = _fetch_rows("backtest_trades", run_id, "trade_id")
    orders = _fetch_rows("backtest_orders", run_id, "order_id")
    events = _fetch_rows("backtest_position_events", run_id, "position_id NULLS LAST, sequence_index, event_id")
    log_counts = _fetch_log_event_counts(run_id)
    closed_positions = [position for position in positions if str(position.get("status") or "").lower() == "closed"]
    config = _mapping(run.get("config_json"))
    strategy_name = run.get("strategy_name") or config.get("strategy_name")
    strategy_version = run.get("strategy_version") or config.get("strategy_version")
    is_v2 = strategy_name in (V2_NAME, "tradetower_portfolio_v21")
    records = [_position_record(position, is_v2=is_v2) for position in closed_positions]

    signal_available = sum(1 for position in closed_positions if _position_signal(position)[2])
    regime_reason_available = sum(1 for record in records if record["regime_reason"] != "unknown")
    bos_available = sum(1 for record in records if record["bos_status"] != "not_recorded")
    htf_available = sum(1 for record in records if record["htf_context"] != "not_recorded")

    return {
        "ok": True,
        "version": PHASE19E_RESEARCH_ANALYTICS_VERSION if is_v2 else PHASE19A_RESEARCH_ANALYTICS_VERSION,
        "run_id": run_id,
        "strategy_name": strategy_name,
        "strategy_version": strategy_version,
        "diagnostic_model": "portfolio_v2" if is_v2 else "legacy",
        "position_summary": _summary(records),
        "breakdowns": {
            "side": _breakdown(records, ["side"]),
            "regime_side": _breakdown(records, ["entry_regime", "side"]),
            "strategy_side": _breakdown(records, ["selected_strategy", "side"]),
            "regime_strategy": _breakdown(records, ["entry_regime", "selected_strategy"]),
            "symbol_side": _breakdown(records, ["symbol", "side"]),
            "score_regime_side": [] if is_v2 else _breakdown(records, ["score_bucket", "entry_regime", "side"]),
            **({"v2_sleeve_subregime": _breakdown(records, ["selected_strategy", "v2_subregime"])} if is_v2 else {}),
        },
        "entry_diagnostics": {
            "regime_reason": _breakdown(records, ["regime_reason"]),
            "bos_status": [] if is_v2 else _breakdown(records, ["bos_status"]),
            "htf_context": _breakdown(records, ["htf_context"]),
            "score_components": _score_component_rows(records),
            "score_comparison": _score_comparison(records),
            **({key: _breakdown(records, [key]) for key in ("v2_subregime", "v2_entry_reason", "v2_htf_alignment", "v2_btc_context", "v2_btc_relation", "v2_btc_correlation_band", "v2_planned_stop_atr_band")} if is_v2 else {}),
            **({key: _breakdown(records, [key]) for key in ("v21_active_state", "v21_state_probability_band")} if strategy_name == "tradetower_portfolio_v21" else {}),
            "decision_funnel": _decision_funnel(records, orders, log_counts),
        },
        "outcome_paths": _outcome_paths(records, events),
        "cost_reconciliation": _cost_reconciliation(run, records, trades, orders),
        "secondary_stop_audit": _sl2_audit(run, records, orders),
        "path_metrics": _path_summary(records),
        "availability": {
            "closed_positions": bool(records),
            "position_realized_r": any(record.get("realized_r") is not None for record in records),
            "strategy_signal_positions": signal_available,
            "strategy_signal_coverage": signal_available / len(records) if records else 0.0,
            "regime_reason_positions": regime_reason_available,
            "bos_positions": bos_available,
            **({"v2_metadata_positions": sum(bool(record.get("v2_metadata_present")) for record in records),
                "legacy_score_applicable": False, "legacy_bos_applicable": False} if is_v2 else {}),
            "htf_context_positions": htf_available,
            "position_lifecycle_events": bool(events),
            "path_metrics_positions": _path_summary(records)["available_positions"],
        },
        "semantics": {
            "primary_unit": "closed_position",
            "entry_regime": "regime persisted when the position was opened",
            "gross_pnl": "position net realized PnL plus total persisted position fees",
            "exit_legs": "used only for fee reconciliation; not counted as independent positions",
            **({"v2_diagnostics": "Persisted V2 entry-time subregime, local 4h EMA direction and BTC context; BTC relation is descriptive, not the gate outcome. Planned stop band uses decision-time ATR. Score 75 is a compatibility marker, not probability. V2.1 state probabilities are persisted in debug.v2.regime_model."} if is_v2 else {}),
        },
    }
