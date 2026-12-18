"""Resolve each closed position's historical trade-like score once, in SQL.

The normalized decision history has no stored entry decision FK (legacy
attribution). Exact account + symbol + latest valid timestamp at/before entry;
no candidate-filter score and no future/missing timestamp fallback.
"""
from typing import Any

from analytics_read_budget import prepare_analytics_read
from db import get_conn

ATTRIBUTION_METHOD = "legacy_account_symbol_asof"


def resolve_trade_scores(account_id: int, position_ids: list[int]) -> dict[int, float]:
    if not position_ids:
        return {}
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute(
            """
            WITH targets AS MATERIALIZED (
                SELECT position_id, upper(symbol) AS symbol, opened_at
                FROM positions
                WHERE account_id = %(account_id)s
                  AND position_id = ANY(%(position_ids)s)
                  AND status = 'closed' AND opened_at IS NOT NULL
            ),
            candidate_times AS MATERIALIZED (
                SELECT d.id::bigint AS decision_id, upper(d.symbol) AS symbol,
                       COALESCE(d.best_strategy_score, d.strategy_decision_confidence,
                                d.strategy_setup_confidence) AS score,
                       CASE
                         WHEN d.cycle_id ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$'
                          AND pg_input_is_valid(d.cycle_id, 'timestamp with time zone')
                         THEN d.cycle_id::timestamptz
                         ELSE NULL
                       END AS decision_time
                FROM evaluator_decision_history d
                WHERE d.account_id = %(account_id)s
                  AND upper(d.symbol) IN (SELECT symbol FROM targets)
                  AND (d.paper_submitted IS TRUE OR d.filled IS TRUE
                       OR lower(trim(d.final_decision)) IN ('trade','paper_submitted','submitted','approved'))
                  AND COALESCE(d.best_strategy_score, d.strategy_decision_confidence,
                               d.strategy_setup_confidence) IS NOT NULL
            ),
            latest_open AS (
                SELECT symbol, max(opened_at) AS max_open FROM targets GROUP BY symbol
            ),
            stream AS (
                SELECT d.symbol, d.decision_time AS observed_at, 0 AS kind,
                       d.decision_id AS tie_id, d.score, NULL::integer AS position_id
                FROM candidate_times d JOIN latest_open t ON t.symbol = d.symbol
                WHERE d.decision_time <= t.max_open
                  AND d.score::text NOT IN ('NaN','Infinity','-Infinity')
                UNION ALL
                SELECT symbol, opened_at, 1, position_id::bigint, NULL, position_id
                FROM targets
            ),
            ranked AS MATERIALIZED (
                SELECT *, row_number() OVER (
                    PARTITION BY symbol ORDER BY observed_at, kind, tie_id
                ) AS seq FROM stream
            ),
            marked AS (
                SELECT *, max(CASE WHEN kind = 0 THEN seq END) OVER (
                    PARTITION BY symbol ORDER BY seq ROWS UNBOUNDED PRECEDING
                ) AS previous_decision
                FROM ranked
            )
            SELECT m.position_id, r.score
            FROM marked m
            JOIN ranked r ON r.symbol = m.symbol AND r.seq = m.previous_decision
            WHERE m.kind = 1
            """,
            {"account_id": account_id, "position_ids": position_ids},
        )
        return {int(position_id): float(score) for position_id, score in cur.fetchall()}


def attribution_metadata(position_ids: list[int], scores: dict[int, float],
                         limit: int, error: str | None = None) -> dict[str, Any]:
    return {
        "method": ATTRIBUTION_METHOD,
        "positions_requested": len(position_ids),
        "positions_matched": len(scores) if error is None else None,
        "positions_unknown": len(position_ids) - len(scores) if error is None else None,
        "matched_rows_returned": len(scores) if error is None else None,
        "position_limit": limit,
        "error": error,
        "note": "Latest eligible timestamp at or before entry; legacy temporal attribution, not an exact entry-decision ID. Missing or invalid timestamps remain unknown.",
    }
