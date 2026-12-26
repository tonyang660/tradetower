#!/usr/bin/env python3
"""Small read-only report for completed frozen comparison runs. No export/MC required."""
import argparse,json,math,statistics
from collections import defaultdict
from datetime import timedelta
from start_run import call,require,utc,cycles,CASES,differences

def mapping(x):
    return json.loads(x) if isinstance(x,str) else x or {}
def n(x):
    y=float(x);require(math.isfinite(y),"nonfinite metric");return y
def initial_risk(p):
    # Identical reference to robustness_analytics._initial_risk:
    m=mapping(p.get("metadata_json"))
    e=p.get("entry_price")
    if e is None:e=m.get("entry")
    stop=m.get("original_stop")
    if stop is None:stop=m.get("initial_stop")
    if stop is None:stop=p.get("stop_price")
    q=m.get("original_qty")
    if q is None:q=p.get("size")
    if None in (e,stop,q):return None
    r=abs(n(e)-n(stop))*abs(n(q))
    return r if r>1e-12 else None
def pf(vals):
    wins=math.fsum(v for v in vals if v>0);losses=-math.fsum(v for v in vals if v<0)
    return wins/losses if losses else None
def collect(rid):
    base="/backtests/run/"
    run=call(base+"summary?run_id="+str(rid))["run"]
    require(run.get("status")=="completed" and int(run["run_id"])==rid,f"run {rid} is not completed")
    cfg=mapping(run["config_json"])
    candidates=[k for k,v in CASES.items() if not differences(v,cfg)]
    require(len(candidates)==1,f"run {rid} does not exactly match a frozen case. Review config; do not compare mismatched runs.")
    case=candidates[0]
    positions=[];seen=set();total=None
    while True:
        # Small page: position rows only, no logs, orders, exit legs, or full equity curve.
        page=call(base+f"positions?run_id={rid}&limit=100&offset={len(positions)}")
        require(page.get("ok") and page.get("run_id")==rid and page["offset"]==len(positions),"position page mismatch")
        total=page["total"] if total is None else total
        require(total==page["total"] and page["count"]==len(page["positions"]),"position page count changed")
        for p in page["positions"]:
            k=p["position_id"];require(k not in seen,"duplicate position");seen.add(k)
            positions.append(p)
        if not page["has_more"]:break
        require(page["positions"],"empty nonterminal page")
    require(len(positions)==total,"incomplete positions")
    reasons=[];nets=[];fees=[];rs=[];quarters=defaultdict(list)
    for p in positions:
        require(p.get("status")=="closed",f"nonclosed position {p['position_id']}")
        m=mapping(p.get("metadata_json"));v=mapping(mapping(m.get("debug")).get("v2"))
        require(p.get("side")=="long" and v.get("sleeve")=="trend_long" and mapping(v.get("regime_model")).get("active_state")=="trend_up",
                f"position {p['position_id']} outside intended sleeve/regime")
        require(mapping(v.get("trend_long_research")).get("mode")==cfg["v21_trend_long_mode"],"position mode mismatch")
        if cfg["v21_trend_long_mode"]=="channel_break_24h_expansion":
            require(mapping(mapping(v.get("trend_long_research")).get("volatility_gate")).get("outcome")=="passed","expansion position lacks passed gate")
        net=n(p["realized_pnl"]);fee=abs(n(p["fees"]));risk=initial_risk(p)
        nets.append(net);fees.append(fee)
        if risk:rs.append(net/risk)
        t=utc(v["decision_time"]);q=f"{t.year}-Q{(t.month-1)//3+1}"
        quarters[q].append(net)
    pnl=math.fsum(nets);fee=math.fsum(fees)
    start,end=utc(cfg["start_time"]),utc(cfg["end_time"])
    first=call(base+f"equity-curve?run_id={rid}&limit=1&offset=0")
    points=first["total"];require(points>=2 and len(first["equity_curve"])==1,"equity data missing")
    last=call(base+f"equity-curve?run_id={rid}&limit=2&offset={points-2}")
    require(last["total"]==points and len(last["equity_curve"])==2,"equity endpoint mismatch")
    first_ts=utc(first["equity_curve"][0]["timestamp"]);last_regular=utc(last["equity_curve"][0]["timestamp"]);last_ts=utc(last["equity_curve"][1]["timestamp"])
    full=(points==cycles(cfg)+1 and first_ts==start+timedelta(minutes=5) and last_regular==end+timedelta(minutes=5) and last_ts==last_regular+timedelta(microseconds=1))
    reconciled=(abs(pnl-n(run["net_pnl"]))<=.01 and abs(pnl+fee-n(run["gross_pnl"]))<=.01 and
        abs(n(last["equity_curve"][1]["equity"])-n(run["final_equity"]))<=.01 and abs(n(run["starting_capital"])+pnl-n(run["final_equity"]))<=.01)
    return dict(case=case,run_id=rid,status=run["status"],start=start.isoformat(),end_inclusive=end.isoformat(),
        expected_cycles=cycles(cfg),equity_points=points,window_check=full,ledger_check=reconciled,
        positions=len(positions),exit_legs=run["total_trades"],return_pct=round(100*pnl/n(run["starting_capital"]),4),
        net_pnl=round(pnl,2),gross_pnl=round(pnl+fee,2),fees=round(fee,2),
        position_pf=round(pf(nets),5) if pf(nets) is not None else None,
        position_win_pct=round(100*sum(v>0 for v in nets)/len(nets),3) if nets else None,
        avg_net_r=round(statistics.fmean(rs),5) if rs else None,r_samples=len(rs),
        max_drawdown_pct=round(n(run["max_drawdown_pct"]),4),
        quarters_by_decision={q:dict(positions=len(v),net=round(math.fsum(v),2)) for q,v in sorted(quarters.items())},
        config_matches_frozen_case=True,
        note="Whole-position net PF; undefined (null) if no losing positions. Counts/endpoints check is not a full per-bar gap or model digest audit. No funding adjustment beyond simulator's recorded PnL.")
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("run_ids",type=int,nargs="+");a=p.parse_args()
    require(len(set(a.run_ids))==len(a.run_ids),"duplicate run IDs")
    for rid in a.run_ids:print(json.dumps(collect(rid),allow_nan=False,separators=(",",":")),flush=True)
if __name__=="__main__":main()
