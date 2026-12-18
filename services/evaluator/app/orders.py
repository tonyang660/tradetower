from db import get_conn
from trade_guardian_client import fetch_trade_guardian_open_orders


def get_open_orders(account_id: int):
    orders, error = fetch_trade_guardian_open_orders(account_id)
    if error:
        return {
            "ok": False,
            "error": error,
        }, 500

    return {
        "ok": True,
        "account_id": account_id,
        "count": len(orders),
        "items": orders,
    }, 200


def get_executed_orders(account_id: int, limit: int):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH candidates AS MATERIALIZED (
                    SELECT *
                    FROM execution_reports
                    WHERE account_id = %s
                    ORDER BY execution_timestamp DESC NULLS LAST, execution_id DESC
                    LIMIT %s
                ), scoped AS MATERIALIZED (
                    SELECT er.*, o.order_type AS verified_order_type,
                           COALESCE(p.position_id, links.position_id) AS verified_position_id
                    FROM candidates er
                    LEFT JOIN orders o ON o.order_id = er.order_id
                    LEFT JOIN positions p ON p.position_id = o.linked_position_id
                    LEFT JOIN LATERAL (
                        SELECT count(*) AS event_count,
                               count(DISTINCT pe.position_id) AS position_count,
                               min(pe.position_id) AS position_id,
                               bool_and(pe.account_id = er.account_id AND
                                        owner.account_id IS NOT DISTINCT FROM er.account_id) AS owner_ok
                        FROM position_events pe
                        LEFT JOIN positions owner ON owner.position_id = pe.position_id
                        WHERE pe.execution_id = er.execution_id
                    ) links ON true
                    WHERE (o.order_id IS NULL OR o.account_id = er.account_id)
                      AND (p.position_id IS NULL OR p.account_id = er.account_id)
                      AND (links.event_count = 0 OR (links.owner_ok IS TRUE AND links.position_count = 1))
                      AND (p.position_id IS NULL OR links.position_id IS NULL OR p.position_id = links.position_id)
                )
                SELECT er.execution_id, er.order_id, er.account_id, er.symbol,
                       er.execution_type, er.position_side, er.fill_price, er.filled_size,
                       er.fee_paid, er.slippage_bps, er.execution_timestamp, er.notes,
                       COALESCE(er.verified_order_type,
                           CASE WHEN er.notes ILIKE '%%limit%%' THEN 'limit'
                                WHEN er.notes ILIKE '%%market%%' THEN 'market'
                                ELSE 'unknown' END),
                       er.verified_position_id,
                       CASE WHEN ge.details_json ? 'realized_pnl'
                            THEN (ge.details_json->>'realized_pnl')::numeric ELSE NULL END
                FROM scoped er
                LEFT JOIN LATERAL (
                    SELECT g.details_json
                    FROM guardian_events g
                    WHERE g.account_id = er.account_id
                      AND g.details_json->>'execution_id' = er.execution_id::text
                      AND g.event_type IN ('TP1_HIT', 'TP2_HIT', 'TP3_HIT', 'STOP_LOSS_HIT')
                    ORDER BY g.created_at DESC, g.event_id DESC
                    LIMIT 1
                ) ge ON true
                ORDER BY er.execution_timestamp DESC NULLS LAST, er.execution_id DESC
                """,
                (account_id, limit),
            )
            rows = cur.fetchall()

    items = []
    for row in rows:
        (
            execution_id,
            order_id,
            account_id_row,
            symbol,
            execution_type,
            position_side,
            fill_price,
            filled_size,
            fee_paid,
            slippage_bps,
            execution_timestamp,
            notes,
            order_type,
            linked_position_id,
            realized_pnl,
        ) = row

        items.append({
            "execution_id": int(execution_id),
            "order_id": int(order_id) if order_id is not None else None,
            "account_id": int(account_id_row),
            "symbol": str(symbol),
            "execution_type": str(execution_type),
            "position_side": str(position_side).lower() if position_side is not None else "unknown",
            "order_type": str(order_type).lower() if order_type is not None else "unknown",
            "fill_price": float(fill_price) if fill_price is not None else 0.0,
            "filled_size": float(filled_size) if filled_size is not None else 0.0,
            "fee_paid": float(fee_paid) if fee_paid is not None else 0.0,
            "slippage_bps": float(slippage_bps) if slippage_bps is not None else 0.0,
            "execution_timestamp": execution_timestamp.isoformat().replace("+00:00", "Z") if execution_timestamp else None,
            "notes": str(notes) if notes is not None else None,
            "linked_position_id": int(linked_position_id) if linked_position_id is not None else None,
            "realized_pnl": float(realized_pnl) if realized_pnl is not None else None,
        })

    return {
        "ok": True,
        "account_id": account_id,
        "count": len(items),
        "items": items,
    }

