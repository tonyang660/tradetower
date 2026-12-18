from __future__ import annotations

from typing import Any

from db import get_conn

POSITION_LIFECYCLE_VERSION = "dp1b_account_bound_position_lifecycle"
PREVIEW_LIMIT = 80
MAX_PAGE_SIZE = 100
MAX_OFFSET = 10000
RAW_CHAR_LIMIT = 16384
ATTRIBUTION_NOTICE = (
    "Management events require an explicit matching position ID. "
    "Historical events without an unambiguous ID are omitted, not attributed by symbol."
)

# Normalized ID takes precedence. Legacy fallback only when the column is absent
# and the two known explicit ID fields do not disagree.
MANAGEMENT_MATCH = """
    (ee.position_id = %(position_id_text)s OR (
        NULLIF(ee.position_id, '') IS NULL
        AND COALESCE(
            NULLIF(ee.payload_json->'raw_result'->>'position_id', ''),
            NULLIF(ee.payload_json->'decision'->>'position_id', '')
        ) = %(position_id_text)s
        AND (
            NULLIF(ee.payload_json->'raw_result'->>'position_id', '') IS NULL
            OR NULLIF(ee.payload_json->'decision'->>'position_id', '') IS NULL
            OR ee.payload_json->'raw_result'->>'position_id' =
               ee.payload_json->'decision'->>'position_id'
        )
    ))
"""

# Reject ledger rows with conflicting actual order or execution ownership.
# Missing legacy links remain allowed; there is no symbol-only reconstruction.
LEDGER_OWNERSHIP = """
    NOT EXISTS (
        SELECT 1 FROM orders o WHERE o.order_id = pe.order_id
        AND (o.account_id <> pe.account_id
             OR (o.linked_position_id IS NOT NULL AND o.linked_position_id <> pe.position_id))
    )
    AND NOT EXISTS (
        SELECT 1 FROM execution_reports er_owner WHERE er_owner.execution_id = pe.execution_id
        AND er_owner.account_id <> pe.account_id
    )
"""

LEDGER_DETAIL_KEYS = (
    "close_reason", "old_price", "new_price", "role", "order_role",
    "realized_pnl", "fee_paid", "reason", "reason_code", "action", "module",
    "old_stop", "new_stop", "proposed_stop",
)
MANAGEMENT_DETAIL_KEYS = (
    "module", "action", "reason_code", "old_stop", "new_stop", "proposed_stop",
    "is_noop",
)


def _compact_json(column: str, keys: tuple[str, ...]) -> str:
    # Only internal, constant expressions/keys enter this SQL.
    fields = ", ".join(f"'{key}', left({column}->>'{key}', 256)" for key in keys)
    return f"jsonb_strip_nulls(jsonb_build_object({fields}))"


def _iso(value: Any) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value is not None else None


def _number(value: Any) -> float | None:
    return float(value) if value is not None else None


def _event(row: tuple) -> dict[str, Any]:
    return {
        "source": row[0],
        "event_id": str(row[1]),  # bigint-safe in JS
        "position_id": int(row[2]),
        "event_timestamp": _iso(row[3]),
        "event_type": row[4],
        "price": _number(row[5]),
        "details": row[6] or {},
        "account_id": int(row[7]),
    }


def _timeout(cur) -> None:
    # Dedicated autocommit connection; does not change ingestion or server settings.
    cur.execute("SET statement_timeout = '5000ms'")


def _position(row: tuple) -> dict[str, Any]:
    return {
        "position_id": int(row[0]), "symbol": row[1], "side": row[2],
        "status": row[3], "opened_at": _iso(row[4]), "closed_at": _iso(row[5]),
        "tp1_hit": bool(row[6]), "tp2_hit": bool(row[7]), "tp3_hit": bool(row[8]),
        "account_id": int(row[9]),
    }


POSITION_COLUMNS = "position_id, symbol, side, status, opened_at, closed_at, tp1_hit, tp2_hit, tp3_hit, account_id"


def build_recent_position_lifecycles(account_id: int, limit: int = 10) -> dict[str, Any]:
    """One bounded batch of positions and ledger events. No evaluator_events scan."""
    with get_conn() as conn, conn.cursor() as cur:
        _timeout(cur)
        cur.execute(f"""
            SELECT {POSITION_COLUMNS}
            FROM positions WHERE account_id = %s
            ORDER BY COALESCE(closed_at, opened_at) DESC NULLS LAST, position_id DESC
            LIMIT %s
        """, (account_id, limit))
        items = [_position(row) for row in cur.fetchall()]
        if items:
            cur.execute(f"""
                SELECT 'position_events', pe.position_event_id, pe.position_id,
                       pe.event_timestamp, pe.event_type, pe.price,
                       {_compact_json("pe.details_json", LEDGER_DETAIL_KEYS)}, pe.account_id
                FROM position_events pe
                WHERE pe.account_id = %s AND pe.position_id = ANY(%s)
                  AND {LEDGER_OWNERSHIP}
                ORDER BY pe.event_timestamp DESC NULLS LAST, pe.position_event_id DESC
                LIMIT %s
            """, (account_id, [item["position_id"] for item in items], PREVIEW_LIMIT + 1))
            rows = cur.fetchall()
        else:
            rows = []
    by_id = {item["position_id"]: item for item in items}
    for item in items:
        item["events"] = []
    for row in rows[:PREVIEW_LIMIT]:
        event = _event(row)
        by_id[event["position_id"]]["events"].append(event)
    return {
        "ok": True,
        "position_lifecycle_version": POSITION_LIFECYCLE_VERSION,
        "account_id": account_id,
        "count": len(items),
        "items": items,
        "preview": {
            "source": "position_events", "event_limit": PREVIEW_LIMIT,
            "event_count": min(len(rows), PREVIEW_LIMIT),
            "has_more": len(rows) > PREVIEW_LIMIT,
        },
    }


def _execution_columns(cur) -> tuple[str, str, str]:
    # Support the deployed schema plus prior variants.
    cur.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'execution_reports'
    """)
    cols = {row[0] for row in cur.fetchall()}
    timestamp = "er.executed_at" if "executed_at" in cols else "er.execution_timestamp"
    side = "er.side" if "side" in cols else "er.position_side" if "position_side" in cols else "NULL::text"
    raw = "er.details_json" if "details_json" in cols else (
        "jsonb_build_object('notes', er.notes)" if "notes" in cols else "'{}'::jsonb"
    )
    return timestamp, side, raw


def _find_position(cur, account_id: int, position_id: int):
    cur.execute(f"""
        SELECT {POSITION_COLUMNS} FROM positions
        WHERE account_id = %s AND position_id = %s
    """, (account_id, position_id))
    row = cur.fetchone()
    return _position(row) if row else None


def _params(account_id: int, position_id: int) -> dict[str, Any]:
    return {
        "account_id": account_id, "position_id": position_id,
        "position_id_text": str(position_id),
    }


def build_position_lifecycle(account_id: int, position_id: int, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Return a single compact timeline page, globally ordered across sources."""
    params = {**_params(account_id, position_id), "offset": offset, "limit": limit + 1}
    with get_conn() as conn, conn.cursor() as cur:
        _timeout(cur)
        position = _find_position(cur, account_id, position_id)
        if position is None:
            return {"ok": False, "error": "position_not_found", "account_id": account_id, "position_id": position_id}
        timestamp, side, raw = _execution_columns(cur)
        cur.execute(f"""
            WITH timeline AS (
                SELECT 'position_events'::text AS source, pe.position_event_id::bigint AS event_id,
                       pe.position_id, pe.event_timestamp AS event_time, pe.event_type,
                       pe.price::numeric AS price,
                       {_compact_json("pe.details_json", LEDGER_DETAIL_KEYS)} AS details, pe.account_id
                FROM position_events pe
                WHERE pe.account_id = %(account_id)s AND pe.position_id = %(position_id)s
                  AND {LEDGER_OWNERSHIP}
                UNION ALL
                SELECT 'execution_reports', er.execution_id::bigint, %(position_id)s::integer,
                       {timestamp}, er.execution_type, er.fill_price::numeric,
                       jsonb_strip_nulls(jsonb_build_object(
                           'side', {side}, 'filled_size', er.filled_size,
                           'fee_paid', er.fee_paid, 'slippage_bps', er.slippage_bps,
                           'notes', left(({raw})->>'notes', 256)
                       )), er.account_id
                FROM execution_reports er
                WHERE er.account_id = %(account_id)s AND EXISTS (
                    SELECT 1 FROM position_events pe
                    WHERE pe.account_id = %(account_id)s AND pe.position_id = %(position_id)s
                      AND pe.execution_id = er.execution_id
                      AND {LEDGER_OWNERSHIP}
                )
                UNION ALL
                SELECT 'evaluator_events', ee.id::bigint, %(position_id)s::integer,
                       ee.event_time, ee.event_type, NULL::numeric,
                       {_compact_json("ee.payload_json", MANAGEMENT_DETAIL_KEYS)}, ee.account_id
                FROM evaluator_events ee
                WHERE ee.account_id = %(account_id)s
                  AND ee.event_family = 'position_management'
                  AND {MANAGEMENT_MATCH}
            )
            SELECT source, event_id, position_id, event_time, event_type, price, details, account_id
            FROM timeline
            ORDER BY event_time DESC NULLS LAST, source DESC, event_id DESC
            LIMIT %(limit)s OFFSET %(offset)s
        """, params)
        rows = cur.fetchall()

    more = len(rows) > limit
    next_offset = offset + limit if more and offset + limit <= MAX_OFFSET else None
    return {
        "ok": True, "position_lifecycle_version": POSITION_LIFECYCLE_VERSION,
        "account_id": account_id, "position_id": position_id, "position": position,
        "timeline": [_event(row) for row in rows[:limit]],
        "pagination": {
            "limit": limit, "offset": offset, "returned": min(len(rows), limit),
            "has_more": more, "next_offset": next_offset,
            "ceiling_reached": more and next_offset is None,
        },
        "attribution_notice": ATTRIBUTION_NOTICE,
    }


def get_raw_lifecycle_event(account_id: int, position_id: int, source: str, event_id: int) -> dict[str, Any]:
    """Return at most one explicitly owned event's raw detail, capped in SQL."""
    params = {**_params(account_id, position_id), "event_id": event_id, "cap": RAW_CHAR_LIMIT + 1}
    with get_conn() as conn, conn.cursor() as cur:
        _timeout(cur)
        if _find_position(cur, account_id, position_id) is None:
            return {"ok": False, "error": "position_not_found"}
        if source == "position_events":
            sql = f"""
                SELECT left(COALESCE(pe.details_json, '{{}}'::jsonb)::text, %(cap)s)
                FROM position_events pe WHERE pe.account_id = %(account_id)s
                AND pe.position_id = %(position_id)s AND pe.position_event_id = %(event_id)s
                AND {LEDGER_OWNERSHIP}
            """
        elif source == "execution_reports":
            _, _, raw = _execution_columns(cur)
            sql = f"""
                SELECT left(COALESCE({raw}, '{{}}'::jsonb)::text, %(cap)s)
                FROM execution_reports er WHERE er.account_id = %(account_id)s
                AND er.execution_id = %(event_id)s AND EXISTS (
                    SELECT 1 FROM position_events pe
                    WHERE pe.account_id = %(account_id)s AND pe.position_id = %(position_id)s
                    AND pe.execution_id = er.execution_id
                    AND {LEDGER_OWNERSHIP}
                )
            """
        elif source == "evaluator_events":
            sql = f"""
                SELECT left(COALESCE(ee.payload_json, '{{}}'::jsonb)::text, %(cap)s)
                FROM evaluator_events ee WHERE ee.account_id = %(account_id)s
                AND ee.id = %(event_id)s AND ee.event_family = 'position_management'
                AND {MANAGEMENT_MATCH}
            """
        else:
            raise ValueError("invalid_source")
        cur.execute(sql, params)
        row = cur.fetchone()
    if row is None:
        return {"ok": False, "error": "event_not_found"}
    raw_text = row[0] or ""
    return {
        "ok": True, "position_lifecycle_version": POSITION_LIFECYCLE_VERSION,
        "account_id": account_id, "position_id": position_id,
        "source": source, "event_id": str(event_id),
        "raw_text": raw_text[:RAW_CHAR_LIMIT], "truncated": len(raw_text) > RAW_CHAR_LIMIT,
    }
