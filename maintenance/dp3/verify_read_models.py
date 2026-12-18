#!/usr/bin/env python3
"""Run as a separate Python process inside the Evaluator container.
Reads only; no worker/ingestion calls, no schema changes, no activation."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
import math
import sys
import time
sys.path.insert(0, "/app/app")

from db import get_conn
from analytics_read_budget import strategy_read_budget
from performance_v2 import fetch_positions, build_position_items, build_raw_position_items, read_account_balance_pnl
from performance_equity_window import read_equity_window
from decision_rollup import raw_funnel, try_rollup

def emit(check,account,result,**extra):
    print(json.dumps({"check":check,"account_id":account,"result":result,**extra},default=str),flush=True)

@contextmanager
def snapshot():
    with get_conn() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SET LOCAL statement_timeout='8s'")
        cur.execute("SET LOCAL lock_timeout='1s'")
        with strategy_read_budget(20):
            yield cur

def near(a,b,abs_tol=1e-7):
    return math.isclose(float(a),float(b),rel_tol=0,abs_tol=abs_tol)

def tables(cur,*names):
    cur.execute("SELECT bool_and(to_regclass(n) IS NOT NULL) FROM unnest(%s::text[]) n",
                (["public."+n for n in names],))
    return cur.fetchone()[0] is True

def compare_positions(account):
    with snapshot() as cur:
        positions=fetch_positions(account,500,cur)
        modeled,meta=build_position_items(account,positions,cur)
        raw=build_raw_position_items(account,positions,cur)
        diffs=[x["position_id"] for x,y in zip(modeled,raw) if x!=y]
        okay=len(modeled)==len(raw)==len(positions) and not diffs and all(x["account_id"]==account for x in modeled)
        emit("position_fact_parity",account,
             "fail" if not okay else ("pass" if meta["cached"] else "not_exercised"),
             checked=len(raw),cached=meta["cached"],raw=meta["raw"],mismatch_ids=diffs[:10])
        return okay and bool(meta["cached"])

def compare_decisions(account):
    with snapshot() as cur:
        raw=raw_funnel(cur,account)
        model=try_rollup(cur,account)
        if model is None:
            emit("decision_parity",account,"not_exercised",raw_rows=raw["decision_rows"],
                 reason="rollup inactive, unverified, invalidated or dirty backlog exceeds cap")
            return False
        counts,dirty=model
        same=counts==raw
        emit("decision_parity",account,"pass" if same else "fail",raw_rows=raw["decision_rows"],
             dirty_chunks=dirty,differing_counters=[k for k in raw if raw[k]!=counts[k]])
        return same

def check_balance_and_links(account):
    # Read the normal API calculation, then compare with DB state at the same
    # updated_at; a concurrent scheduler update is inconclusive, never a pass.
    with strategy_read_budget(12):
        b=read_account_balance_pnl(account)
    if not b:
        emit("account_balance",account,"fail",reason="missing"); return False
    with snapshot() as cur:
        cur.execute("SELECT realized_pnl,fees_paid_total,updated_at FROM account_balances WHERE account_id=%s",(account,))
        r=cur.fetchone()
        if not r or r[2]!=datetime.fromisoformat(b["updated_at"].replace("Z","+00:00")):
            emit("account_balance",account,"inconclusive",reason="balance_changed_during_read"); balance_ok=False
        else:
            gross,fees=r[0],abs(r[1])
            balance_ok=near(b["gross_realized_pnl"],gross) and near(b["fees_paid_total"],fees) and near(b["net_realized_pnl"],gross-fees)
            emit("account_balance",account,"pass" if balance_ok else "fail")
        # Differences between lifetime balances and legacy trade rows can be
        # legitimate (partial fills, open positions, old imports). Report, not
        # enforce equality or change the canonical balance.
        cur.execute("SELECT count(*),coalesce(sum(realized_pnl),0),coalesce(sum(fees_paid),0) FROM trades WHERE account_id=%s",(account,))
        trades,gross,fees=cur.fetchone()
        emit("legacy_trade_scope",account,"observe",trade_rows=trades,
             lifetime_gross_delta_vs_trade_rows=str(Decimal(str(b["gross_realized_pnl"]))-gross),
             lifetime_fees_delta_vs_trade_rows=str(Decimal(str(b["fees_paid_total"]))-fees))
        cur.execute("""SELECT count(*) FILTER(WHERE p.account_id<>o.account_id),
                          count(*) FILTER(WHERE p.status='closed' AND o.status IN
                              ('created','submitted','acknowledged','open','partially_filled','cancel_pending'))
                       FROM orders o JOIN positions p ON p.position_id=o.linked_position_id
                       WHERE o.account_id=%s""",(account,))
        foreign,active_closed=cur.fetchone()
        cur.execute("""SELECT count(*) FROM position_events e JOIN positions p USING(position_id)
                       WHERE e.account_id=%s AND e.account_id<>p.account_id""",(account,))
        foreign_events=cur.fetchone()[0]
        cur.execute("""SELECT count(*) FROM execution_reports e JOIN orders o USING(order_id)
                       WHERE e.account_id=%s AND e.account_id<>o.account_id""",(account,))
        foreign_exec=cur.fetchone()[0]
        links_ok=not any((foreign,active_closed,foreign_events,foreign_exec))
        emit("ledger_order_ownership",account,"pass" if links_ok else "fail",
             cross_account_orders=foreign,active_orders_on_closed_positions=active_closed,
             cross_account_events=foreign_events,cross_account_executions=foreign_exec)
        return balance_ok and links_ok

def equity_window(account,days):
    with strategy_read_budget(22):
        api=read_equity_window(account,600,days)
    items=api["items"]; w=api["window"]; s=api["summary"]
    if not items:
        emit("raw_equity_window",account,"not_exercised",range_days=days,reason="no snapshots")
        return False
    end=datetime.fromisoformat(items[-1]["recorded_at"].replace("Z","+00:00"))
    end_id=items[-1]["snapshot_id"]
    start=end-timedelta(days=days)
    with snapshot() as cur:
        # Independent exact raw-window check anchored to the returned last
        # observation. Excludes new snapshots at the same timestamp by id.
        cur.execute("""
          WITH raw AS (
            SELECT id,recorded_at,equity,max(equity) OVER
                 (ORDER BY recorded_at,id ROWS UNBOUNDED PRECEDING) AS peak
            FROM evaluator_equity_history WHERE account_id=%s
              AND recorded_at>=%s AND (recorded_at,id)<=(%s,%s)
          )
          SELECT count(*),min(equity),max(equity),
                 max(greatest(peak-equity,0)),
                 max(CASE WHEN peak>0 THEN greatest(peak-equity,0)/peak*100 ELSE 0 END)
          FROM raw""",(account,start,end,end_id))
        count,low,high,dd,dd_pct=cur.fetchone()
        cur.execute("""SELECT id,recorded_at,equity FROM evaluator_equity_history
                       WHERE account_id=%s AND recorded_at>=%s AND (recorded_at,id)<=(%s,%s)
                       ORDER BY recorded_at,id LIMIT 1""",(account,start,end,end_id))
        first=cur.fetchone()
    if count!=w["raw_count"] or count==0:
        emit("raw_equity_window",account,"inconclusive",range_days=days,reported=w["raw_count"],actual=count,
             reason="snapshot count changed between independent reads"); return False
    okay=(len(items)<=600 and items[0]["snapshot_id"]==first[0] and near(items[0]["equity"],first[2])
          and near(min(i["equity"] for i in items),low) and near(max(i["equity"] for i in items),high)
          and near(s["max_drawdown_value"],dd) and near(s["max_drawdown_pct"],dd_pct,0.000051))
    emit("raw_equity_window",account,"pass" if okay else "fail",range_days=days,
         raw_rows=count,sampled=len(items),global_extrema_and_drawdown_match=okay)
    return okay

def daily_equity(account):
    with snapshot() as cur:
        if not tables(cur,"dp2_rollup_seed","dp2_rollup_dirty","dp2_equity_day_rollups"):
            emit("daily_equity_parity",account,"not_exercised",reason="history rollups not installed"); return False
        cur.execute("""SELECT complete AND NOT invalidated FROM dp2_rollup_seed WHERE kind='equity'""")
        state=cur.fetchone()
        cur.execute("""SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE
                       tgrelid='public.evaluator_equity_history'::regclass AND tgname='dp2_equity_dirty'
                       AND tgenabled IN ('O','A'))""")
        if not state or not state[0] or not cur.fetchone()[0]:
            emit("daily_equity_parity",account,"not_exercised",reason="seed incomplete or tracking inactive"); return False
        cur.execute("SELECT min(recorded_at),max(recorded_at) FROM evaluator_equity_history WHERE account_id=%s",(account,))
        first,last=cur.fetchone()
        if not last:
            emit("daily_equity_parity",account,"not_exercised",reason="no history"); return False
        # Select recent elapsed UTC days and the earliest historical day;
        # check even absent rollup rows. Skip dirty (not yet refreshed).
        last_day=last.astimezone(timezone.utc).date()
        days=sorted({first.astimezone(timezone.utc).date(), *[last_day-timedelta(days=i) for i in range(1,8)]})
    checked=skipped=failed=0
    for day in days:
        start=datetime(day.year,day.month,day.day,tzinfo=timezone.utc)
        with snapshot() as cur:
            cur.execute("""SELECT EXISTS (SELECT 1 FROM dp2_rollup_dirty
                 WHERE kind='equity' AND account_id=%s AND bucket_id=(%s::date-DATE '1970-01-01'))""",(account,day))
            if cur.fetchone()[0]:
                skipped+=1; continue
            cur.execute("""SELECT raw_count,first_snapshot_id,last_snapshot_id,first_recorded_at,last_recorded_at,
                             open_equity,close_equity,min_equity,max_equity,max_intraday_drawdown_value,max_intraday_drawdown_pct
                         FROM dp2_equity_day_rollups WHERE account_id=%s AND day=%s""",(account,day))
            model=cur.fetchone()
            cur.execute("""SELECT id,recorded_at,equity FROM evaluator_equity_history
                      WHERE account_id=%s AND recorded_at>=%s AND recorded_at<%s
                      ORDER BY recorded_at,id LIMIT 50001""",(account,start,start+timedelta(days=1)))
            rows=cur.fetchall()
            if len(rows)>50000:
                skipped+=1; continue
            if not rows:
                if model is None or model[0]==0: continue
                failed+=1; emit("daily_equity_day",account,"fail",day=day,reason="nonempty model without raw rows"); continue
            checked+=1
            peak=rows[0][2]; low=high=peak; dd=Decimal(0); pct=Decimal(0)
            for _,_,eq in rows:
                low=min(low,eq); high=max(high,eq); peak=max(peak,eq)
                depth=max(peak-eq,0); dd=max(dd,depth)
                if peak>0: pct=max(pct,depth/peak*100)
            expected=(len(rows),rows[0][0],rows[-1][0],rows[0][1],rows[-1][1],
                      rows[0][2],rows[-1][2],low,high,dd)
            okay=model is not None and model[:10]==expected and near(model[10],pct,1e-10)
            if not okay:
                failed+=1; emit("daily_equity_day",account,"fail",day=day,reason="missing or mismatched daily summary")
    okay=checked>0 and failed==0 and skipped==0
    emit("daily_equity_parity",account,"pass" if okay else ("fail" if failed else "not_exercised"),
         checked_days=checked,dirty_or_capacity_skipped=skipped,mismatched_days=failed,
         note="sampled clean days only; not a cross-day or arbitrary cutoff activation gate")
    return okay

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--accounts",type=int,nargs="+",default=[1,2])
    p.add_argument("--long-window",action="store_true",help="also independently verify 365-day raw window (quiet staging only)")
    args=p.parse_args()
    if not 1<=len(args.accounts)<=4 or len(set(args.accounts))!=len(args.accounts) or any(not 1<=a<=2147483647 for a in args.accounts):
        p.error("1-4 distinct positive accounts")
    full=True
    for a in args.accounts:
        steps=[compare_positions,compare_decisions,check_balance_and_links,lambda acc:equity_window(acc,30),daily_equity]
        if args.long_window: steps.append(lambda acc:equity_window(acc,365))
        for step in steps:
            try:
                full=step(a) and full
            except Exception as exc:
                emit(step.__name__,a,"error",error=str(exc)[:250])
                # Halt on DB/time-budget issues rather than hammering staging.
                return 1
            time.sleep(.5)
    emit("overall",None,"pass" if full else "review_required",
         note="only exercised checks; no production writes or activation")
    return 0 if full else 2

if __name__=="__main__":
    sys.exit(main())
