"""Reconcile directional observations, frozen reference and summary; atomic ZIP."""
import argparse,hashlib,json,math,pathlib,os,tempfile,zipfile,statistics
from collections import Counter,defaultdict
import study as S
import data_contract as D
import event_engine as E

DIR=pathlib.Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def check(c,msg):E.require(c,msg)
def close(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)
def table(r,k,cols):
    t=r[k];check(t["columns"]==cols,"schema mismatch "+k)
    check(all(len(row)==len(cols) for row in t["rows"]),"truncated "+k)
    return t["rows"]
def equivalent(a,b):
    if isinstance(a,dict):return isinstance(b,dict) and a.keys()==b.keys() and all(equivalent(v,b[k]) for k,v in a.items())
    if isinstance(a,list):return isinstance(b,list) and len(a)==len(b) and all(equivalent(x,y) for x,y in zip(a,b))
    if type(a)==float:return type(b) in (float,int) and close(a,b)
    return type(a)==type(b) and a==b

def verify(r):
    p=json.loads((DIR/"protocol.json").read_bytes());S.require_protocol(p)
    check(r["protocol"]==p and r["version"]==S.VERSION,"protocol mismatch")
    names=("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","v1_study.py","v2_study.py","study.py")
    check(r["source_hashes"]=={n:sha((DIR/n).read_bytes()) for n in names},"source mismatch")
    check(r["runtime"]["read_only_session_verified"] is True,"read-only not verified")
    a=r["audit"];start,end=E.epoch(p["start"]),E.epoch(p["end"]);last=end-86400
    symbols=p["symbols"];ref=p["reference"]["data"];ref2=p["reference_v2"]
    keys=("samples","paths","market_panel","signal_reference","summary")
    check(set(a["by_symbol"])==set(symbols),"incomplete audit")
    blocked=bool(a["counts"]["symbols_invalid"] or a["counts"]["field_mismatches"]["close"] or a["counts"]["cross_4h_close_mismatches"])
    if blocked:
        check(not r["ok"] and r["benchmark_status"]=="blocked_data_audit" and a["status"]=="blocked" and not any(k in r for k in keys),"blocked output leaked")
        return
    if r["benchmark_status"] in ("blocked_reference_data_changed","blocked_reference_replay_mismatch"):
        check(not r["ok"] and not any(k in r for k in keys),"blocked output leaked")
        if r["benchmark_status"]=="blocked_reference_data_changed":check(bool(r["reference_data_changes"]),"missing reference differences")
        else:check(any(ref2[k]!=v for k,v in r["reference_replay"].items()),"no replay difference")
        return
    check(r["ok"] is True,"invalid result")
    check(r["benchmark_status"]==("provisional_review" if a["counts"]["candles_disagree"] else "complete"),"unacknowledged discrepancy")
    check(a["status"]==("provisional_ohl_review" if a["counts"]["candles_disagree"] else "matched"),"audit status mismatch")
    check(r["integrity"]["macro"]==ref["macro"],"macro source changed")
    n5=(end-start+p["warmup_hours"]*3600)//300
    check(a["counts"]["candles_compared"]==len(symbols)*n5//3 and a["counts"]["cross_4h_close_checks"]==len(symbols)*((end-start)//14400+1),"incomplete audit counts")
    for s,b in a["by_symbol"].items():
        local=r["integrity"]["local"][s]
        check(b["status"]=="checked" and b["five_rows"]==n5 and b["derived_15m_rows"]==n5//3 and b["ohlc_15m"]["checked"]==n5//3,"incomplete symbol audit")
        check(all(b[k]==local[k]==ref["local"][s][k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")),"data fingerprint "+s)
    parity=r["reference_replay"]
    check(set(parity)==set(ref2)-{"protocol_sha256"} and all(ref2[k]==v for k,v in parity.items()),"reference mismatch")
    signals=table(r,"signal_reference",S.SIGNAL_COLS)
    check(len(signals)==ref2["signal_rows"] and S.digest(signals)==ref2["signal_rows_sha256"],"signal fingerprint")
    check(S.digest([s[0] for s in signals])==p["reference"]["opportunity_ids_sha256"],"formation fingerprint")
    expected=set();excluded=Counter()
    for oid,regime,*times in signals:
        sym,ft=oid.split(":");ft=int(ft)
        check(sym in symbols and start<=ft<=last and ft%900==0 and regime in ("uptrend","downtrend","chop","transition"),"invalid formation")
        for sig,t in zip(S.B.SIGNALS,times):
            if t is None:continue
            check(ft<=t and t%300==0 and t+12*3600<=ft+86400,"invalid signal clock")
            if t>last:excluded[sig]+=1
            else:expected.add((sig,sym,t,oid,regime))
    fixed_expected={(s,t) for s in symbols for t in range(start,last+1,p["fixed_step_seconds"])}
    samples=table(r,"samples",S.SAMPLE_COLS);seen_fixed=set();seen_event=set();sc=Counter();hour={};market={};fixed_rows={}
    for i,row in enumerate(samples):
        x=dict(zip(S.SAMPLE_COLS,row));sid,src,s,t,oid,reg=row[:6]
        check(sid==i and s in symbols and src in S.SOURCES and start<=t<=last and t%300==0,"invalid sample")
        check(x["hour_asof"]==t//3600*3600 and x["market_asof"]==t//14400*14400,"as-of clock mismatch")
        check(x["hour_state"] in ("uptrend","downtrend","chop","transition") and 0<=x["hour_er"]<=1+1e-12,"invalid hourly state")
        check(type(x["leader"]) is bool and type(x["rank"]) is int and 1<=x["rank"]<=len(symbols),"invalid rank")
        hk=(s,x["hour_asof"]);hv=(x["hour_state"],x["hour_er"])
        check(hour.setdefault(hk,hv)==hv,"inconsistent same-hour state")
        mk=(s,x["market_asof"]);mv=tuple(row[10:])
        check(market.setdefault(mk,mv)==mv,"inconsistent same-clock market features")
        if src=="fixed":
            k=(s,t);check(k in fixed_expected and k not in seen_fixed and oid is None and reg is None,"invalid fixed sample")
            seen_fixed.add(k);fixed_rows[k]=x
        else:
            k=(src,s,t,oid,reg);check(k in expected and k not in seen_event,"invalid event sample");seen_event.add(k)
        sc[src]+=1
    check(seen_fixed==fixed_expected and seen_event==expected,"incomplete sample coverage")
    for t in range(start,last+1,p["fixed_step_seconds"]):
        vals={s:fixed_rows[s,t]["past24_pct"] for s in symbols}
        order=sorted(symbols,key=lambda s:(-vals[s],s))
        macros=set()
        for rank,s in enumerate(order,1):
            x=fixed_rows[s,t];prev,recent=x["past_prev12_pct"],x["past_recent12_pct"];v=vals[s]
            check(all(math.isfinite(z) and z>-100 for z in (prev,recent,v)),"invalid trailing returns")
            peer=statistics.fmean(vals[z] for z in symbols if z!=s)
            check(close(v,100*((1+prev/100)*(1+recent/100)-1)) and close(peer,x["peer_past24_pct"]),"trailing return arithmetic")
            check(x["maturity"]==S.maturity(prev,recent) and x["rank"]==rank and x["leader"]==(rank<=p["leader_count"] and v>0 and v>peer),"maturity/leadership mismatch")
            macros.add(x["macro"])
        check(len(macros)==1,"macro not synchronized")
    clocks={row[3] for row in samples};hours=p["directional_hours"]
    panel=table(r,"market_panel",["decision_t","hours"]+symbols);mp={}
    for t,h,*v in panel:
        check(t in clocks and h in hours and (t,h) not in mp and all(math.isfinite(z) and z>-100 for z in v),"invalid market panel")
        mp[t,h]=v
    check(len(mp)==len(clocks)*len(hours),"incomplete market panel")
    paths=table(r,"paths",S.PATH_COLS);common=[];prev={}
    check(len(paths)==len(samples)*len(hours),"incomplete path count")
    idx={s:i for i,s in enumerate(symbols)}
    for i,row in enumerate(paths):
        sid,h,ref0,c,hi,lo,barrier,obs=row
        check(sid==i//len(hours) and h==hours[i%len(hours)],"path ordering/coverage")
        x=dict(zip(S.SAMPLE_COLS,samples[sid]));t=x["decision_t"];s=x["symbol"]
        check(all(math.isfinite(v) for v in (ref0,c,hi,lo)) and 0<lo<=min(c,ref0)<=max(c,ref0)<=hi,"invalid path prices")
        check(close(100*(c/ref0-1),mp[t,h][idx[s]]),"subject/panel mismatch")
        up=ref0*(1+p["barrier_pct"]/100);down=ref0*(1-p["barrier_pct"]/100)
        if barrier=="none":check(obs is None and hi<up and lo>down,"missed barrier")
        else:
            check(barrier in ("up_first","down_first","ambiguous") and type(obs)==int and t<obs<=t+h*3600 and obs%300==0,"barrier clock")
            check((barrier=="down_first" or hi>=up) and (barrier=="up_first" or lo<=down),"barrier price")
        if sid in prev:
            old=prev[sid];check(ref0==old[2] and hi>=old[4] and lo<=old[5],"nonmonotonic path")
            if old[6]!="none":check((barrier,obs)==tuple(old[6:]),"changed first barrier")
            elif obs is not None:check(obs>t+old[1]*3600,"retroactive barrier")
        prev[sid]=row
        if x["source"]!="fixed" and h in (3,6,12):common.append(S.prior_diag_row(x,row,p))
    check(len(common)==ref2["common_diagnostics_rows"] and S.digest(common)==ref2["common_diagnostics_sha256"],"prior diagnostic fingerprint mismatch")
    check(r["counts"]==dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),source_counts=dict(sc),excluded_tail_signals=dict(excluded),distinct_clocks=len(clocks)),"count mismatch")
    check(equivalent(S.summarize(samples,paths,panel,p),r["summary"]),"summary reconciliation failed")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def summary_md(r):
    out=["# Phase 19D.4.1C — Directional opportunity research","",f"Status: **{r['benchmark_status']}**. 2025 development only, not strategy admission.","",
         "## Source audit","",json.dumps(r["audit"]["counts"],sort_keys=True),"",
         f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(out+["Data/reference gate blocked comparison. Inspect manifest.json and audit.json before rerunning."])
    su=r["summary"];out+=["## Coverage","",json.dumps(r["counts"],sort_keys=True),"",
       "Frozen signal and overlapping path fingerprints match D4.1B.","",
       "## Fixed-clock primary comparison (12h)","","| Cohort | N | Gross % | Base net % | Stress net % | Peer excess pp | Own-week excess pp | Net %/opportunity |",
       "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k,v in su["cohorts"]["fixed"]["12"].items():
        if k=="formation_uptrend":continue
        out.append(f"| {k} | {v['n']} | {fmt(v['mean_gross_pct'])} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_net_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {fmt(v['mean_own_week_excess_gross_pct'])} | {fmt(v['base_net_pct_per_opportunity'])} |")
    out+=["","## Forward behavior (not executed trades)","","| Source / cohort | Hours | N | Base net % | Median base net % | Peer excess pp | Median MFE % | Median MAE % | Up / Down / Ambiguous / None |","|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for src,g in su["cohorts"].items():
        for h,group in g.items():
            for k in ("primary","formation_uptrend") if src!="fixed" else ("all","uptrend","primary"):
                v=group[k];b=v["barrier_counts"]
                out.append(f"| {src}/{k} | {h} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['median_base_net_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {fmt(v['median_mfe_pct'])} | {fmt(v['median_mae_pct'])} | "+"/".join(str(b.get(x,0)) for x in ("up_first","down_first","ambiguous","none"))+" |")
    out+=["","## 12h weekly cluster intervals (descriptive)","","| Source / measure | N | Weeks | Mean | 2.5% | 97.5% |","|---|---:|---:|---:|---:|---:|"]
    for src,g in su["weekly_bootstrap_12h"].items():
        for k,v in g.items():out.append(f"| {src}/{k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    v=su["fixed_same_clock_primary_minus_nonprimary_gross_pct"]
    out.append(f"| fixed/same-clock primary minus nonprimary gross | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    out+=["","## 12h primary robustness","","| Source / quarter | N | Base net % | Stress net % | Peer excess pp |","|---|---:|---:|---:|---:|"]
    for src,d in su["dispersion_12h"].items():
        for q,v in d["primary_quarter"].items():out.append(f"| {src}/{q} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_net_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
        out.append(f"| {src}/top 1% removed (all quarters) | {d['primary_trim_top_1pct_n']} | {fmt(d['primary_trim_top_1pct_mean_base_pct'])} | n/a | n/a |")
    out+=["","Full symbol, macro, maturity and rank-tercile breakdowns: summary.json.","","## Limitations",""]
    return "\n".join(out+["- "+x for x in r["limitations"]])+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True)
    args=ap.parse_args();dest=pathlib.Path(args.output)
    check(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"destination must be new")
    r=json.loads(pathlib.Path(args.input).read_bytes());verify(r)
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text(),"audit.json":json.dumps(r.pop("audit"),separators=(",",":"),allow_nan=False)}
    for k in ("summary","samples","paths","market_panel","signal_reference"):
        if k in r:entries[k+".json"]=json.dumps(r.pop(k),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head;r["verification"]="passed_local_report_reconciliation"
    r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d41c-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(tmp,dest)
    finally:os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
