-- DP1A.1 one-time, manually invoked staging repair.
-- NOT a migration. Do not run on another environment or on live exchange data.
-- Exact historical state supplied by Tony on 2026-12-18.
-- Records the original values, never replays the fill or changes accounting.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL statement_timeout = '5s';
SET LOCAL lock_timeout = '2s';

DO $repair$
DECLARE
    old_order record;
    report_time timestamptz;
    rows_changed integer;
BEGIN
    SELECT o.order_id, o.requested_size, o.filled_size, o.remaining_size,
           o.status, o.filled_at, o.updated_at
    INTO old_order
    FROM orders o
    JOIN positions p ON p.position_id = o.linked_position_id
                    AND p.account_id = o.account_id
    JOIN accounts a ON a.account_id = o.account_id
    WHERE o.order_id = 1301
      AND o.account_id = 2
      AND o.linked_position_id = 257
      AND o.symbol = 'PEPEUSDT' AND p.symbol = o.symbol
      AND o.role = 'tp3'
      AND a.account_type = 'paper' AND a.execution_mode = 'paper'
      AND p.status = 'closed' AND p.closed_at IS NOT NULL
      AND p.remaining_size = 0 AND p.tp3_hit IS TRUE
    FOR UPDATE OF o, p, a;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Guard failed: verified paper order/closed position ownership not found';
    END IF;

    -- Re-running after this specific repair is harmless.
    IF old_order.status = 'filled'
       AND old_order.requested_size = old_order.filled_size
       AND old_order.filled_size = 55332002.69999930
       AND old_order.remaining_size = 0
       AND EXISTS (
           SELECT 1 FROM guardian_events
           WHERE account_id = 2 AND event_type = 'ORDER_LIFECYCLE_REPAIRED'
             AND reason_code = 'TP3_ROUNDING_RESIDUE_DP1A1'
             AND details_json->>'order_id' = '1301'
       ) THEN
        RAISE NOTICE 'Verified DP1A.1 repair already applied; no write performed';
        RETURN;
    END IF;

    IF old_order.status IS DISTINCT FROM 'partially_filled'
       OR old_order.requested_size IS DISTINCT FROM 55332002.69999970::numeric
       OR old_order.filled_size IS DISTINCT FROM 55332002.69999930::numeric
       OR old_order.remaining_size IS DISTINCT FROM 0.00000039::numeric
       OR old_order.updated_at IS DISTINCT FROM '2026-09-26 12:41:32.629176+00'::timestamptz THEN
        RAISE EXCEPTION 'Guard failed: order state differs from verified residual; inspect manually';
    END IF;

    SELECT execution_timestamp INTO report_time
    FROM execution_reports
    WHERE execution_id = 744 AND account_id = 2 AND order_id = 1301
      AND execution_type = 'TP3' AND symbol = 'PEPEUSDT'
      AND filled_size = old_order.filled_size;

    IF NOT FOUND OR report_time IS NULL OR
       (SELECT count(*) FROM execution_reports WHERE order_id = 1301) <> 1 THEN
        RAISE EXCEPTION 'Guard failed: expected single exact TP3 execution report not found';
    END IF;

    -- Match Guardian's existing terminal-order normalization convention.
    -- Original request/residue are preserved in the audit record below.
    UPDATE orders
    SET requested_size = filled_size,
        remaining_size = 0,
        status = 'filled',
        filled_at = COALESCE(filled_at, report_time),
        updated_at = NOW()
    WHERE order_id = 1301 AND account_id = 2 AND linked_position_id = 257
      AND status = 'partially_filled';
    GET DIAGNOSTICS rows_changed = ROW_COUNT;
    IF rows_changed <> 1 THEN
        RAISE EXCEPTION 'Guard failed: expected precisely one updated row, got %', rows_changed;
    END IF;

    INSERT INTO guardian_events (account_id, event_type, reason_code, details_json, created_at)
    VALUES (2, 'ORDER_LIFECYCLE_REPAIRED', 'TP3_ROUNDING_RESIDUE_DP1A1',
        jsonb_build_object(
            'order_id', 1301,
            'position_id', 257,
            'execution_id', 744,
            'symbol', 'PEPEUSDT',
            'old_status', old_order.status,
            'old_requested_size', old_order.requested_size,
            'old_filled_size', old_order.filled_size,
            'old_remaining_size', old_order.remaining_size,
            'old_filled_at', old_order.filled_at,
            'old_updated_at', old_order.updated_at,
            'new_status', 'filled',
            'new_requested_size', old_order.filled_size,
            'new_filled_size', old_order.filled_size,
            'new_remaining_size', 0,
            'note', 'Closed paper position; terminal order rounding residue normalized without replaying execution'
        ), NOW());
    RAISE NOTICE 'Order 1301 normalized; no execution, position, trade or balance was modified';
END;
$repair$;

SELECT order_id, account_id, linked_position_id, role, status,
       requested_size, filled_size, remaining_size, filled_at
FROM orders WHERE order_id = 1301 AND account_id = 2;

COMMIT;
