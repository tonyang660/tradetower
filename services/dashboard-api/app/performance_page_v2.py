"""Compact, section-aware Performance page; no Guardian polling or raw copies."""
from __future__ import annotations

from config import EVALUATOR_BASE_URL
from http_client import get_json
from time_utils import iso_now

PERFORMANCE_PAGE_V2_VERSION = "dp1c_compact_performance_page"
EVALUATOR_VERSION = "dp1c_bounded_performance_sections"
SECTION_NAMES = ("account_balance", "equity_window", "position_outcomes")

def _summary(balance, equity, position):
    equity_summary = equity.get("summary") or {} if equity else {}
    position = position or {}
    balance = balance or {}
    # Lifetime balances, range drawdown, sample trade quality: never divide
    # lifetime PnL by a capped trade count or fabricate zero on failure.
    return {
        "gross_pnl": balance.get("gross_realized_pnl"),
        "net_pnl": balance.get("net_realized_pnl"),
        "total_fees_paid": balance.get("fees_paid_total"),
        "net_pnl_source": "account_balances" if balance else None,
        "equity_change_pct": equity_summary.get("equity_change_pct"),
        "max_drawdown_pct": equity_summary.get("max_drawdown_pct"),
        "max_drawdown_value": equity_summary.get("max_drawdown_value"),
        "total_trades": position.get("positions_closed"),
        "win_rate": position.get("position_win_rate"),
        "expectancy": position.get("expectancy_net_pnl"),
        "profit_factor": position.get("profit_factor"),
        "average_win": position.get("average_win_pnl"),
        "average_loss": position.get("average_loss_pnl"),
        "average_rr": position.get("average_rr", position.get("average_realized_r")),
        "sharpe_ratio": position.get("sharpe_ratio"),
        "best_trade": position.get("best_trade"),
        "worst_trade": position.get("worst_trade"),
        "wins": position.get("wins"),
        "losses": position.get("losses"),
    }

def get_performance_page_v2(account_id: int, limit: int = 500,
                            equity_limit: int = 600, range_days: int = 30):
    path = "/performance/v2"
    payload, status, transport_error = get_json(
        f"{EVALUATOR_BASE_URL}{path}",
        params={"account_id": account_id, "limit": limit, "equity_limit": equity_limit,
                "range_days": range_days, "include_positions": "false"},
        timeout=27,
    )
    errors = []
    message = None
    if transport_error:
        message = str(transport_error)[:256]
    elif not isinstance(payload, dict):
        message = "invalid_performance_payload"
    elif status != 200:
        message = str(payload.get("error") or payload.get("errors") or "upstream_performance_failed")[:256]
    elif payload.get("account_id") != account_id:
        message = "upstream_account_mismatch"
    elif payload.get("performance_v2_version") != EVALUATOR_VERSION:
        message = "incompatible_performance_evaluator_version"
    elif not isinstance(payload.get("sections"), dict):
        message = "missing_performance_sections"
    if message is not None:
        errors.append({"source": "performance_v2", "path": path,
                       "status_code": status, "error": message})
        payload = {}
    else:
        errors.extend({"source": str(e.get("source", "performance_v2")),
                       "path": path, "status_code": status,
                       "error": str(e.get("error", "section_unavailable"))[:256]}
                      for e in payload.get("errors", []) if isinstance(e, dict))

    source_sections = payload.get("sections") or {}
    balance = payload.get("account_balance_pnl")
    equity = payload.get("equity")
    position = payload.get("position_summary")
    sample = payload.get("position_sample")
    analytics = payload.get("time_analytics")
    window = equity.get("window") if isinstance(equity, dict) else None
    raw_points = equity.get("items") if isinstance(equity, dict) else None
    sections = {
        "account_balance": source_sections.get("account_balance") is True and isinstance(balance, dict)
                            and balance.get("account_id") == account_id
                            and all(isinstance(balance.get(k), (int, float)) for k in
                                    ("gross_realized_pnl", "net_realized_pnl", "fees_paid_total")),
        "equity_window": source_sections.get("equity_window") is True and isinstance(window, dict)
                         and window.get("range_days") == range_days
                         and isinstance(raw_points, list) and len(raw_points) <= min(equity_limit, 1200)
                         and window.get("returned_count") == len(raw_points)
                         and isinstance(equity.get("summary"), dict),
        "position_outcomes": source_sections.get("position_outcomes") is True
                             and isinstance(position, dict) and isinstance(sample, dict)
                             and sample.get("limit") == limit and isinstance(analytics, dict),
    }
    for key in SECTION_NAMES:
        if not sections[key] and not any(e["source"] == key for e in errors) and message is None:
            errors.append({"source": key, "path": path, "status_code": status,
                           "error": "section_unavailable_or_invalid"})
    # Single chart array consumed by both chart components. Underwater values
    # are negative for display, from the full-window SQL peak (not resampled).
    points = []
    if sections["equity_window"]:
        try:
            points = [{"snapshot_id": p["snapshot_id"], "recorded_at": p["recorded_at"],
                       "equity": p["equity"], "realized_pnl": p["realized_pnl"],
                       "unrealized_pnl": p["unrealized_pnl"], "peak_equity": p["peak_equity"],
                       "drawdown_value": -p["drawdown_value"], "drawdown_pct": -p["drawdown_pct"]}
                      for p in raw_points]
        except (KeyError, TypeError):
            sections["equity_window"] = False
            points = []
            errors.append({"source": "equity_window", "path": path, "status_code": status,
                           "error": "invalid_chart_points"})
    if not sections["account_balance"]:
        balance = None
    if not sections["equity_window"]:
        equity, window = None, None
    if not sections["position_outcomes"]:
        position, sample, analytics = None, None, {}
    partial = not all(sections.values()) or bool(errors)
    return {
        "ok": not partial, "partial": partial,
        "performance_page_v2_version": PERFORMANCE_PAGE_V2_VERSION,
        "account_id": account_id, "generated_at": iso_now(),
        "sections": sections, "errors": errors,
        "summary": _summary(balance, equity, position) if any(sections.values()) else None,
        "account_balance_pnl": balance,
        "position_sample": sample,
        "equity_window": window,
        "chart_points": points,
        "directional_breakdown": analytics.get("directional_breakdown"),
        "hourly_performance": analytics.get("hourly_performance") or [],
        "weekday_performance": analytics.get("weekday_performance") or [],
        "session_performance": analytics.get("session_performance") or [],
        "calendar_days": analytics.get("calendar_days") or [],
        "monthly_summary": analytics.get("monthly_summary"),
        "services": {"performance_v2": {"ok": not partial, "error": errors[0] if errors else None}},
    }
