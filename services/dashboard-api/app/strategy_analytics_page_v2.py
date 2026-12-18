from __future__ import annotations

from typing import Any

from config import EVALUATOR_BASE_URL
from http_client import get_json
from time_utils import iso_now

STRATEGY_ANALYTICS_PAGE_V2_VERSION = "dp1b_bounded_strategy_page"
EVALUATOR_VERSION = "dp1b_bounded_strategy_attribution"


def get_strategy_analytics_page_v2(account_id: int, limit: int = 500, cycle_limit: int = 100) -> dict[str, Any]:
    path = "/strategy-analytics/v2"
    payload, status, transport_error = get_json(
        f"{EVALUATOR_BASE_URL}{path}",
        params={"account_id": account_id, "limit": limit, "cycle_limit": cycle_limit},
        timeout=27,
    )
    message = None
    if transport_error:
        message = str(transport_error)[:256]
    elif not isinstance(payload, dict):
        message = "invalid_strategy_payload"
    elif status != 200:
        message = str(payload.get("error") or payload.get("errors") or "upstream_strategy_failed")[:256]
    elif payload.get("account_id") != account_id:
        message = "upstream_account_mismatch"
    elif payload.get("strategy_analytics_v2_version") != EVALUATOR_VERSION:
        message = "incompatible_strategy_evaluator_version"
    elif not isinstance(payload.get("sections"), dict) or not any(payload["sections"].values()):
        message = "strategy_sections_unavailable"

    errors = []
    if message is not None:
        errors.append({"source": "strategy_analytics_v2", "path": path, "status_code": status, "error": message})
        payload = {}
    else:
        for error in payload.get("errors", []):
            if isinstance(error, dict):
                errors.append({
                    "source": str(error.get("source", "strategy_analytics_v2")),
                    "path": path, "status_code": status,
                    "error": str(error.get("error", "section_unavailable"))[:128],
                    "details": str(error.get("details", ""))[:256],
                })
    sections = payload.get("sections") or {}
    partial = not bool(sections) or not all(sections.values()) or bool(errors)
    # Canonical page fields; no copies under services.data or v2.strategy_analytics.
    return {
        "ok": not partial, "partial": partial,
        "strategy_analytics_page_v2_version": STRATEGY_ANALYTICS_PAGE_V2_VERSION,
        "account_id": account_id, "generated_at": iso_now(),
        "summary": payload.get("summary"),
        "score_buckets": payload.get("score_buckets") or [],
        "symbols": payload.get("symbols") or [],
        "holding_times": payload.get("holding_times") or {"summary": None, "items": []},
        "exit_outcomes": payload.get("exit_outcomes") or {"summary": None, "items": []},
        "fee_pressure": payload.get("fee_pressure") or {"summary": None, "items": []},
        "account_balance_pnl": payload.get("account_balance_pnl"),
        "sections": sections,
        "sample": payload.get("sample"),
        "score_attribution": payload.get("score_attribution"),
        "v2": {
            "decision_summary": payload.get("decision_summary"),
            "regimes": payload.get("regimes") or [],
            "setups": payload.get("setups") or [],
            "score_components": payload.get("score_components"),
            "risk_rejections": payload.get("risk_rejections"),
            "positions": payload.get("positions"),
            "pnl_convention": payload.get("pnl_convention"),
        },
        "services": {"strategy_analytics_v2": {"ok": not partial, "error": errors[0] if errors else None}},
        "errors": errors,
    }
