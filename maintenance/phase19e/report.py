"""Read-only compact position-level and router report for a single V2 backtest."""
import json,sys
from db import get_conn
if len(sys.argv)!=2 or not sys.argv[1].isdigit() or int(sys.argv[1])<=0:raise SystemExit("pass one positive run_id")
rid=int(sys.argv[1])
with get_conn() as conn,conn.cursor() as cur:
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0]!="on":raise RuntimeError("must be read-only")
    cur.execute("""SELECT row_to_json(r) FROM backtest_runs r WHERE run_id=%s AND strategy_name='tradetower_portfolio_v2'""",(rid,))
    row=cur.fetchone()
    if not row:raise RuntimeError("V2 run not found")
    run=row[0]
    def query(sql):
        cur.execute(sql,(rid,))
        keys=[d[0] for d in cur.description]
        return [dict(zip(keys,r)) for r in cur.fetchall()]
    sleeves=query("""WITH p AS (
      SELECT COALESCE(metadata_json->'debug'->'v2'->>'sleeve','missing') AS sleeve, realized_pnl AS net,fees,entry_time,exit_time
      FROM backtest_positions WHERE run_id=%s AND status='closed')
      SELECT sleeve,COUNT(*) AS positions,COUNT(*) FILTER(WHERE net>0) AS wins,
       SUM(net) AS net_pnl, AVG(net) AS mean_net, SUM(fees) AS fees,
       SUM(net) FILTER(WHERE net>0) / NULLIF(-SUM(net) FILTER(WHERE net<0),0) AS position_pf,
       AVG(EXTRACT(EPOCH FROM exit_time-entry_time)/3600) AS mean_hold_hours
      FROM p GROUP BY sleeve ORDER BY sleeve""")
    router=query("""WITH d AS(
      SELECT jsonb_array_elements(details_json->'decisions')->'diagnostics'->'v2' AS v
      FROM backtest_logs WHERE run_id=%s AND event_type='CYCLE_DECISIONS')
      SELECT v->>'regime' AS regime, v->>'sleeve' AS sleeve, v->>'reason' AS reason,COUNT(*) AS observations
      FROM d WHERE v IS NOT NULL AND v->>'reason'<>'V2_WAIT_FOR_HOURLY_CLOSE'
      GROUP BY 1,2,3 ORDER BY 1,2,3""")
    event_counts=query("""SELECT event_type,COUNT(*) AS n FROM backtest_logs
       WHERE run_id=%s AND event_type<>'CYCLE_DECISIONS' GROUP BY event_type ORDER BY event_type""")
    exits=query("""SELECT COALESCE(metadata_json->'debug'->'v2'->>'sleeve','missing') AS sleeve,exit_reason,
       COUNT(*) AS positions,SUM(realized_pnl) AS net_pnl FROM backtest_positions
       WHERE run_id=%s AND status='closed' GROUP BY 1,2 ORDER BY 1,2""")
    position_check=query("""SELECT COUNT(*) AS positions,COUNT(*) FILTER(WHERE status='closed') AS closed,
       SUM(realized_pnl) FILTER(WHERE status='closed') AS closed_net FROM backtest_positions WHERE run_id=%s""")
    legs=query("""SELECT COUNT(*) AS exit_legs,SUM(net_pnl) AS ledger_net FROM backtest_trades WHERE run_id=%s""")
    print(json.dumps(dict(run=run,sleeves=sleeves,router=router,event_counts=event_counts,exits=exits,position_check=position_check,legs=legs),default=str,indent=2))
