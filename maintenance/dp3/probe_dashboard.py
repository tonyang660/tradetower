#!/usr/bin/env python3
"""Bounded, read-only staging observations; stdlib only, no load generator."""
import argparse
import calendar
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from http.client import HTTPConnection
import json
import math
import sys
import time
from urllib.parse import urlencode

MAX_BYTES = 4 * 1024 * 1024
GW, EV = 8112, 8108
PERF = "/dashboard/v2/performance-page"
STRATEGY = "/dashboard/v2/strategy-analytics-page"
CALENDAR = "/dashboard/v2/performance-calendar"

def emit(record):
    print(json.dumps(record, separators=(",", ":"), default=str), flush=True)

def dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def close(a, b, tol=1e-7):
    return math.isclose(float(a), float(b), rel_tol=0, abs_tol=tol)

def require(condition, name):
    if not condition:
        raise ValueError(name)

def fetch(port, path, params):
    conn = HTTPConnection("127.0.0.1", port, timeout=32)
    start = time.monotonic()
    try:
        conn.request("GET", path + ("?" + urlencode(params) if params else ""),
                     headers={"Accept": "application/json", "Connection":"close"})
        r = conn.getresponse()
        headers = time.monotonic()-start
        body = r.read(MAX_BYTES+1)
        require(len(body)<=MAX_BYTES, "response_above_4MiB_guard")
        payload = json.loads(body)
        return r.status, payload, {"headers_s":round(headers,4),
                                  "total_s":round(time.monotonic()-start,4),"bytes":len(body)}
    finally:
        conn.close()

def require_success(status, p, account=None):
    require(isinstance(p, dict), "invalid_payload")
    require(status==200 and p.get("ok") is True and not p.get("partial") and not p.get("errors"),
            f"not_complete: HTTP {status}, {str(p.get('errors') or p.get('error'))[:250]}")
    if account is not None:
        require(p.get("account_id")==account,"account_scope_mismatch")

def balance(p, account):
    b=p["account_balance_pnl"]
    require(b["account_id"]==account and b["source"]=="account_balances",
            "balance_owner_or_scope")
    require(close(b["gross_realized_pnl"]-b["fees_paid_total"],b["net_realized_pnl"]),
            "balance_gross_minus_fees")
    return b

def check_performance(p, account, range_days):
    require(p["performance_page_v2_version"]=="dp1c_compact_performance_page","performance_contract")
    require(all(p["sections"].get(k) is True for k in ("account_balance","equity_window","position_outcomes")),
            "performance_sections")
    b=balance(p,account)
    s=p["summary"]
    require(close(s["gross_pnl"],b["gross_realized_pnl"]) and close(s["net_pnl"],b["net_realized_pnl"])
            and close(s["total_fees_paid"],b["fees_paid_total"]),"summary_balance_mismatch")
    pts=p["chart_points"]; w=p["equity_window"]; sample=p["position_sample"]
    require(w["range_days"]==range_days and 0<=len(pts)==w["returned_count"]<=600
            and w["raw_count"]>=len(pts),"point_cap_or_window")
    require(sample["limit"]==500 and 0<=sample["closed_count"]<=sample["count"]<=500
            and s["total_trades"]==sample["closed_count"],"position_sample_scope")
    keys=[(dt(x["recorded_at"]),x["snapshot_id"]) for x in pts]
    require(keys==sorted(keys) and len(keys)==len(set(keys)),"chart_order_or_duplicate")
    if pts:
        require(keys[0][0]==dt(w["first_recorded_at"]) and keys[-1][0]==dt(w["last_recorded_at"])
                and keys[-1][0]-keys[0][0]<=timedelta(days=range_days),"chart_window_bounds")
        require(close(max(-x["drawdown_value"] for x in pts),s["max_drawdown_value"],1e-7)
                and close(max(-x["drawdown_pct"] for x in pts),s["max_drawdown_pct"],0.000051),
                "chart_drawdown_reconciliation")
    else:
        require(w["raw_count"]==0 and s["max_drawdown_value"] is None,"false_empty_equity")
    return {"raw_equity_rows":w["raw_count"],"chart_points":len(pts),
            "position_count":sample["count"],"position_model":sample.get("read_model"),
            "balance_updated_at":b["updated_at"],"last_equity_at":w["last_recorded_at"]}

def check_strategy(p, account):
    require(p["strategy_analytics_page_v2_version"]=="dp1b_bounded_strategy_page","strategy_contract")
    require(all(p["sections"].get(k) is True for k in ("position_outcomes","score_attribution","account_balance","decision_analytics","cycle_analytics")),
            "strategy_sections")
    # DP1B strategy balance has a different legacy field shape; ownership
    # is enforced by the top-level account and evaluator’s scoped query.
    b=p["account_balance_pnl"]; summary=p["summary"]
    require(b["source"]=="account_balances" and close(b["gross_pnl"]-b["total_fees"],b["net_pnl"])
            and all(close(summary[k],b[k]) for k in ("gross_pnl","net_pnl","total_fees")),
            "strategy_balance_reconciliation")
    s=p["sample"]; a=p["score_attribution"]
    require(s["decision_limit"]==500 and s["position_limit"]==500 and s["cycle_limit"]==100
            and s["decision_rows"]<=500 and s["cycle_rows"]<=100,"strategy_sample_cap")
    require(a["error"] is None and a["positions_matched"]+a["positions_unknown"]==a["positions_requested"]
            and a["positions_requested"]<=500,"attribution_scope")
    return {"decision_sample":s["decision_rows"],"cycle_sample":s["cycle_rows"],
            "matched":a["positions_matched"],"unknown":a["positions_unknown"]}

def check_calendar(p, month):
    require(p["calendar_version"]=="dp2_monthly_closed_position_calendar" and p["month"]==month and p["timezone"]=="UTC",
            "calendar_scope")
    days=p["days"]; weeks=p["weeks"]; s=p["summary"]
    asof=dt(p["as_of"]).astimezone(timezone.utc).date()
    y,m=map(int,month.split("-")); start=date(y,m,1); end=date(y,m,calendar.monthrange(y,m)[1])
    cutoff=min(asof,end)
    expected=[(start+timedelta(days=i)).isoformat() for i in range((cutoff-start).days+1)]
    require([x["date"] for x in days]==expected and len(days)==s["elapsed_days"],"calendar_dates")
    by_week=defaultdict(lambda:[Decimal(0),0])
    for x in days:
        day=date.fromisoformat(x["date"])
        bucket=by_week[(day-timedelta(days=day.weekday())).isoformat()]
        bucket[0]+=Decimal(str(x["pnl"])); bucket[1]+=x["trades"]
        require(x["trades"]>=0 and (x["trades"]>0 or x["pnl"]==0),"calendar_no_trade_pnl")
    require(len(weeks)==len(by_week) and [w["week_start"] for w in weeks]==sorted(by_week),"calendar_weeks")
    for w in weeks:
        v,n=by_week[w["week_start"]]
        require(close(w["pnl"],v) and w["trades"]==n,"weekly_reconciliation")
    require(close(s["pnl"],sum(v[0] for v in by_week.values())) and
            s["closed_trades"]==sum(x["trades"] for x in days),"monthly_reconciliation")
    actual=[x["pnl"] for x in days if x["trades"]>0]
    require(s["no_closed_trade_days"]==len(days)-len(actual) and
            s["winning_days"]==sum(x>0 for x in actual) and s["losing_days"]==sum(x<0 for x in actual) and
            s["zero_net_with_closures_days"]==sum(x==0 for x in actual),"calendar_day_counts")
    require(s["best_day"]==(max(actual) if actual else None) and
            s["worst_day"]==(min(actual) if actual else None),"calendar_best_worst")
    return {"days":len(days),"closed_positions":s["closed_trades"],"read_model":p["read_model"]}

def check_items(p, account, lifecycle=False):
    rows=p["items"]
    require(all(x["account_id"]==account for x in rows),"row_ownership")
    if lifecycle:
        require(all(all(e["position_id"]==x["position_id"] for e in x["events"]) for x in rows),
                "lifecycle_event_ownership")
    return {"rows":len(rows)}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accounts",nargs="+",type=int,default=[1,2])
    parser.add_argument("--rounds",type=int,default=3)
    parser.add_argument("--month",default="2026-09",help="historical month; current month checked separately")
    parser.add_argument("--label",choices=["normal","backtest-active","growth-recheck"],default="normal")
    parser.add_argument("--overlap",action="store_true",help="one bounded deliberate overlap after normal probes")
    args=parser.parse_args()
    if not 1<=args.rounds<=20 or not 1<=len(args.accounts)<=4 or len(set(args.accounts))!=len(args.accounts) or any(not 1<=i<=2147483647 for i in args.accounts):
        parser.error("1-20 rounds and 1-4 distinct positive account IDs only")
    current=datetime.now(timezone.utc).strftime("%Y-%m")
    try:
        if len(args.month)!=7 or date.fromisoformat(args.month+"-01").strftime("%Y-%m")!=args.month or args.month>current:
            raise ValueError()
    except ValueError: parser.error("month must be a valid nonfuture YYYY-MM")
    timings=defaultdict(list)
    def probe(name,port,path,account,params,check=None,expected=200):
        params=dict(params)
        if account is not None: params["account_id"]=account
        status,p,metrics=fetch(port,path,params)
        emit({"probe":name,"account_id":account,"http":status,**metrics})
        if expected!=200:
            require(status==expected and p.get("ok") is False,"invalid_request_not_rejected")
            return
        require_success(status,p,account)
        extra=check(p) if check else {}
        emit({"check":name,"account_id":account,"result":"pass",**extra})
        timings[(name,account)].append(metrics["total_s"])
        time.sleep(.25)
        return p
    emit({"run":"DP3", "label":args.label,"started_utc":datetime.now(timezone.utc).isoformat(),
          "rounds":args.rounds,"warning":"first observed request is not a controlled cold cache"})
    try:
        health_before=probe("health-before",EV,"/health",None,{},lambda p:p["request_lanes"])
        for n in range(args.rounds):
            for account in args.accounts:
                probe("performance-30d",GW,PERF,account,{"limit":500,"equity_limit":600,"range_days":30},
                      lambda p:check_performance(p,account,30))
                probe("strategy",GW,STRATEGY,account,{"limit":500,"cycle_limit":100},lambda p:check_strategy(p,account))
                probe("calendar-current",GW,CALENDAR,account,{"month":current},lambda p:check_calendar(p,current))
                probe("decision-funnel",EV,"/analytics/decision-funnel",account,{},
                      lambda p:{"read_model":p["read_model"],"decision_rows":p["funnel"]["decision_rows"]})
        for account in args.accounts:
            for days in [7,90,180,365]:
                probe(f"performance-{days}d",GW,PERF,account,{"limit":500,"equity_limit":600,"range_days":days},
                      lambda p:check_performance(p,account,days))
            probe("calendar-historical",GW,CALENDAR,account,{"month":args.month},lambda p:check_calendar(p,args.month))
            for name,path,params,lifecycle in [
                ("open-orders","/orders/open",{},False),
                ("executed-orders","/orders/executed",{"limit":50},False),
                ("closed-history","/positions/recent",{"limit":20},False),
                ("lifecycle-previews","/positions/lifecycles/recent",{"limit":10},True),
            ]:
                probe(name,EV,path,account,params,lambda p:check_items(p,account,lifecycle))
        probe("reject-invalid-month",GW,CALENDAR,args.accounts[0],{"month":"2026-13"},expected=400)
        probe("reject-invalid-range",GW,PERF,args.accounts[0],{"range_days":1},expected=400)
        if args.overlap:
            account=args.accounts[0]
            # No repeated bursts. Two expensive reads plus health only.
            with ThreadPoolExecutor(max_workers=2) as pool:
                first=pool.submit(fetch,EV,"/performance/v2",{"account_id":account,"limit":500,"range_days":365,"equity_limit":600,"include_positions":"false"})
                time.sleep(.1)
                second=pool.submit(fetch,EV,"/strategy-analytics/v2",{"account_id":account,"limit":500,"cycle_limit":100})
                probe("health-during-overlap",EV,"/health",None,{},lambda p:p["request_lanes"])
                completed=0
                for idx,f in enumerate((first,second)):
                    status,p,metrics=f.result()
                    emit({"overlap_response":idx,"status":status,"complete":p.get("ok"),**metrics})
                    if status==429:
                        require(p.get("ok") is False and p.get("error")=="evaluator_read_busy","unexpected_busy_contract")
                    else:
                        require_success(status,p,account); completed+=1
                require(completed>=1,"no_successful_overlap_reader")
            time.sleep(1)
        health_after=probe("health-after",EV,"/health",None,{},lambda p:p["request_lanes"])
        for key in ("ingest_rejected","connection_rejected"):
            require(health_after["request_lanes"][key]==health_before["request_lanes"][key],f"new_{key}")
        emit({"result":"probe_checks_passed","acceptance":"review_latency_and_other_gates_separately"})
    except Exception as exc:
        emit({"result":"stopped_on_failure","error":str(exc)[:500]})
        return 1
    finally:
        for (name,account),times in sorted(timings.items(),key=lambda x:str(x[0])):
            ordered=sorted(times)
            emit({"timing":name,"account_id":account,"n":len(times),"first_s":times[0],
                  "min_s":ordered[0],"median_s":round(__import__("statistics").median(times),4),
                  "max_s":ordered[-1],"p95_observed_s":ordered[math.ceil(.95*len(times))-1],
                  "p95_note":"descriptive only; small samples are not a cold-cache distribution"})
    return 0

if __name__=="__main__":
    sys.exit(main())
