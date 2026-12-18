"""Exact window drawdown on raw equity; return bounded chronological extrema."""
from db import get_conn
from analytics_read_budget import prepare_analytics_read

DEFAULT_RANGE_DAYS = 30
MIN_EQUITY_POINTS = 8
DEFAULT_EQUITY_POINTS = 600
MAX_EQUITY_POINTS = 1200
RANGE_DAYS = (7, 30, 90, 180, 365)

def validate_equity_window(range_days: int, equity_limit: int) -> tuple[int, int]:
    if range_days not in RANGE_DAYS or not MIN_EQUITY_POINTS <= equity_limit <= 10000:
        raise ValueError("invalid_equity_window")
    # Compatibility for former V2 callers explicitly requesting 10,000.
    return range_days, min(equity_limit, MAX_EQUITY_POINTS)

def _iso(value):
    return value.isoformat().replace("+00:00", "Z") if value is not None else None

def read_equity_window(account_id: int, limit: int = DEFAULT_EQUITY_POINTS,
                       range_days: int = DEFAULT_RANGE_DAYS) -> dict:
    range_days, limit = validate_equity_window(range_days, limit)
    # Each bucket contributes at most eight original observations, never
    # interpolated values. Raw-window peak and depth are computed BEFORE
    # sampling, so omitted observations never change reported drawdown.
    with get_conn() as conn, conn.cursor() as cur:
        prepare_analytics_read(cur)
        cur.execute("""
            WITH bounds AS MATERIALIZED (
                SELECT recorded_at AS latest
                FROM evaluator_equity_history
                WHERE account_id = %(account_id)s
                ORDER BY recorded_at DESC, id DESC LIMIT 1
            ), peaked AS (
                SELECT h.id, h.recorded_at, h.equity, h.realized_pnl,
                       h.unrealized_pnl, h.fees_paid_total,
                       max(h.equity) OVER (
                           ORDER BY h.recorded_at, h.id ROWS UNBOUNDED PRECEDING
                       ) AS peak_equity
                FROM evaluator_equity_history h CROSS JOIN bounds b
                WHERE h.account_id = %(account_id)s
                  AND h.recorded_at >= b.latest - %(days)s * interval '24 hours'
                  AND h.recorded_at <= b.latest
            ), depths AS (
                SELECT *, greatest(peak_equity - equity, 0) AS drawdown_value,
                       CASE WHEN peak_equity > 0
                            THEN greatest(peak_equity - equity, 0) / peak_equity * 100
                            ELSE 0 END AS drawdown_pct
                FROM peaked
            ), bucketed AS MATERIALIZED (
                SELECT *, count(*) OVER () AS raw_count,
                       ntile(%(buckets)s) OVER (ORDER BY recorded_at, id) AS bucket,
                       row_number() OVER (ORDER BY recorded_at, id) AS seq
                FROM depths
            ), extrema AS (
                SELECT bucket, min(equity) AS low, max(equity) AS high,
                       min(drawdown_value) AS shallow, max(drawdown_value) AS deep,
                       min(drawdown_pct) AS shallow_pct, max(drawdown_pct) AS deep_pct
                FROM bucketed GROUP BY bucket
            ), picked AS (
                SELECT b.bucket, min(b.seq) AS first_seq, max(b.seq) AS last_seq,
                       min(b.seq) FILTER (WHERE b.equity = e.low) AS low_seq,
                       min(b.seq) FILTER (WHERE b.equity = e.high) AS high_seq,
                       min(b.seq) FILTER (WHERE b.drawdown_value = e.deep) AS deepest_seq,
                       min(b.seq) FILTER (WHERE b.drawdown_pct = e.deep_pct) AS deepest_pct_seq,
                       min(b.seq) FILTER (WHERE b.drawdown_value = e.shallow) AS recover_seq,
                       min(b.seq) FILTER (WHERE b.drawdown_pct = e.shallow_pct) AS recover_pct_seq
                FROM bucketed b JOIN extrema e USING (bucket)
                GROUP BY b.bucket
            )
            SELECT b.id, b.recorded_at, b.equity, b.realized_pnl, b.unrealized_pnl,
                   b.fees_paid_total, b.peak_equity, b.drawdown_value, b.drawdown_pct, b.raw_count
            FROM bucketed b JOIN picked p USING (bucket)
            WHERE b.raw_count <= %(limit)s OR b.seq IN
              (p.first_seq, p.last_seq, p.low_seq, p.high_seq, p.deepest_seq,
               p.deepest_pct_seq, p.recover_seq, p.recover_pct_seq)
            ORDER BY b.recorded_at, b.id
        """, {"account_id": account_id, "days": range_days,
              "buckets": max(1, limit // 8), "limit": limit})
        rows = cur.fetchall()
    if len(rows) > limit:  # explicit invariant; never silently truncate extrema
        raise RuntimeError("equity_point_budget_exceeded")
    items = []
    for row in rows:
        gross, fees = float(row[3]), float(row[5])
        items.append({
            "snapshot_id": int(row[0]), "recorded_at": _iso(row[1]),
            "equity": float(row[2]), "realized_pnl": gross,
            "gross_realized_pnl": gross, "net_realized_pnl": gross - fees,
            "unrealized_pnl": float(row[4]), "fees_paid_total": fees,
            "peak_equity": float(row[6]), "drawdown_value": float(row[7]),
            "drawdown_pct": float(row[8]),
        })
    first, last = (items[0], items[-1]) if items else (None, None)
    raw_count = int(rows[0][9]) if rows else 0
    start_equity = first["equity"] if first else None
    end_equity = last["equity"] if last else None
    # All absolute/percentage drawdown maxima are retained by construction.
    return {
        "count": len(items), "items": items,
        "summary": {
            "start_equity": start_equity, "end_equity": end_equity,
            "equity_change_pct": round((end_equity - start_equity) / start_equity * 100, 4)
                if start_equity is not None and start_equity != 0 else None,
            "max_drawdown_value": round(max(p["drawdown_value"] for p in items), 8) if items else None,
            "max_drawdown_pct": round(max(p["drawdown_pct"] for p in items), 4) if items else None,
        },
        "window": {
            "range_days": range_days, "anchor": "latest_recorded_snapshot",
            "first_recorded_at": first["recorded_at"] if first else None,
            "last_recorded_at": last["recorded_at"] if last else None,
            "raw_count": raw_count, "returned_count": len(items),
            "point_limit": limit, "downsampled": raw_count > len(items),
            "drawdown_scope": "selected_window_peak",
        },
    }
