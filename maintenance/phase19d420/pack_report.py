"""Reconcile source, raw fixed reference, short direction and summaries; atomic ZIP."""
import argparse,hashlib,json,math,pathlib,os,tempfile,zipfile,statistics
from collections import Counter,defaultdict
import study as S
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
    names=("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","v1_study.py","v2_study.py","v3_study.py","study.py")
    check(r["source_hashes"]=={n:sha((DIR/n).read_bytes()) for n in names},"source mismatch")
    check(all(r["source_hashes"][k]==v for k,v in p["frozen_source_hashes"].items()),"frozen source mismatch")
    check(r["runtime"]["read_only_session_verified"] is True,"read-only not verified")
    a=r["audit"];start,end=E.epoch(p["start"]),E.epoch(p["end"]);last=end-86400
    symbols=p["symbols"];ref=p["reference"]["data"];ref3=p["reference_d41c"]
    keys=("samples","paths","market_panel","summary")
    check(set(a["by_symbol"])==set(symbols),"incomplete audit")
    blocked=bool(a["counts"]["symbols_invalid"] or a["counts"]["field_mismatches"]["close"] or a["counts"]["cross_4h_close_mismatches"])
    if blocked:
        check(not r["ok"] and r["benchmark_status"]=="blocked_data_audit" and a["status"]=="blocked" and not any(k in r for k in keys),"blocked output leaked")
        return
    if r["benchmark_status"] in ("blocked_reference_data_changed","blocked_reference_replay_mismatch"):
        check(not r["ok"] and not any(k in r for k in keys),"blocked output leaked")
        if r["benchmark_status"]=="blocked_reference_data_changed":check(bool(r["reference_data_changes"]),"missing reference differences")
        else:check(any(ref3[k]!=v for k,v in r["reference_replay"].items()),"no replay difference")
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
    check(set(parity)==set(ref3)-{"protocol_sha256"} and all(ref3[k]==v for k,v in parity.items()),"reference mismatch")
    fixed_expected={(s,t) for s in symbols for t in range(start,last+1,p["fixed_step_seconds"])}
    samples=table(r,"samples",S.SAMPLE_COLS);fixed_rows={};rebound=set();sc=Counter();hour={};market={};fixed_core=[];rebound_counts=defaultdict(Counter)
    ncore=len(S.C.SAMPLE_COLS)
    for i,row in enumerate(samples):
        x=dict(zip(S.SAMPLE_COLS,row));sid,src,s,t,oid,reg=row[:6]
        check(sid==i and s in symbols and src in S.SOURCES and start<=t<=last and t%3600==0 and oid is None and reg is None,"invalid sample")
        check(x["hour_asof"]==t and x["market_asof"]==t//14400*14400,"as-of clock mismatch")
        check(x["hour_state"] in ("uptrend","downtrend","chop","transition") and 0<=x["hour_er"]<=1+1e-12,"invalid hourly state")
        hk=(s,t);hv=(x["hour_state"],x["hour_er"])
        check(hour.setdefault(hk,hv)==hv,"inconsistent same-hour classification")
        mk=(s,x["market_asof"]);mv=tuple(row[10:ncore+3])
        check(market.setdefault(mk,mv)==mv,"inconsistent same-clock market features")
        if src=="fixed":
            check((s,t) in fixed_expected and (s,t) not in fixed_rows and all(v is None for v in row[ncore+3:]),"invalid fixed sample")
            fixed_rows[s,t]=x;fixed_core.append(row[1:ncore])
        else:
            check(t>=start+7200 and (s,t) not in rebound,"duplicate/invalid rebound clock")
            rebound.add((s,t));rebound_counts[s]["eligible"]+=1
            check(x["prior_asof"]==t-7200 and x["prior_market_asof"]==(t-7200)//14400*14400 and x["prior_hour_state"]=="downtrend" and 0<=x["prior_hour_er"]<=1+1e-12,"invalid prior downtrend")
            check(hour.setdefault((s,t-7200),(x["prior_hour_state"],x["prior_hour_er"]))==(x["prior_hour_state"],x["prior_hour_er"]),"prior/current hour mismatch")
            check(x["prior_past24_pct"]<0,"prior 24h not negative")
            o,h,l,c=x["rebound_open"],x["rebound_high"],x["rebound_low"],x["rebound_close"]
            check(all(math.isfinite(v) and v>0 for v in (o,h,l,c,x["prior_close"],x["rejection_close"])) and l<=min(o,c)<=max(o,c)<=h and c>o and c>x["prior_close"],"invalid relief candle")
            check(type(x["failed_rebound"]) is bool and x["failed_rebound"]==(x["rejection_close"]<l),"rejection classification mismatch")
            rebound_counts[s]["failed" if x["failed_rebound"] else "not_failed"]+=1
        sc[src]+=1
    check(set(fixed_rows)==fixed_expected,"incomplete fixed-clock coverage")
    scans=r["counts"]["rebound_scan_by_symbol"];check(set(scans)==set(symbols),"incomplete rebound scan")
    for s,v in scans.items():
        check(set(v)=={"examined","not_prior_downtrend","prior_24h_not_negative","no_relief_candle","eligible","failed","not_failed"} and all(type(n)==int and n>=0 for n in v.values()),"scan shape")
        check(v["examined"]==len(range(start+7200,last+1,p["rebound_step_seconds"]))==sum(v[k] for k in ("not_prior_downtrend","prior_24h_not_negative","no_relief_candle","eligible")) and v["eligible"]==v["failed"]+v["not_failed"],"scan funnel mismatch")
        check(all(v[k]==rebound_counts[s][k] for k in ("eligible","failed","not_failed")),"scan/sample mismatch")
    for t in range(start,last+1,p["fixed_step_seconds"]):
        vals={s:fixed_rows[s,t]["past24_pct"] for s in symbols}
        low=sorted(symbols,key=lambda s:(vals[s],s));high=sorted(symbols,key=lambda s:(-vals[s],s));macros=set()
        for rank,s in enumerate(low,1):
            x=fixed_rows[s,t];prev,recent=x["past_prev12_pct"],x["past_recent12_pct"];v=vals[s]
            check(all(math.isfinite(z) and z>-100 for z in (prev,recent,v)),"invalid trailing returns")
            peer=statistics.fmean(vals[z] for z in symbols if z!=s);hr=high.index(s)+1
            check(close(v,100*((1+prev/100)*(1+recent/100)-1)) and close(peer,x["peer_past24_pct"]),"trailing return arithmetic")
            check(type(x["relative_weak"]) is bool and type(x["downside_persistent"]) is bool and x["weak_rank"]==rank and x["relative_weak"]==(rank<=p["weak_count"] and v<0 and v<peer) and x["downside_persistent"]==(prev<0 and recent<0),"weakness/persistence mismatch")
            check(x["rank"]==hr and x["maturity"]==S.C.maturity(prev,recent) and x["leader"]==(hr<=p["leader_count"] and v>0 and v>peer),"predecessor core mismatch")
            macros.add(x["macro"])
        check(len(macros)==1 and next(iter(macros)) in ("bullish","bearish","neutral"),"macro not synchronized")
    for row in samples:
        x=dict(zip(S.SAMPLE_COLS,row));s=x["symbol"];m=x["market_asof"]
        refrow=fixed_rows[s,m]
        check(all(x[k]==refrow[k] for k in S.SAMPLE_COLS[10:ncore+3]) and x["macro"]==refrow["macro"],"market context mismatch")
        if x["source"]=="rebound":check(x["prior_past24_pct"]==fixed_rows[s,x["prior_market_asof"]]["past24_pct"],"prior return mismatch")
    clocks={r[3] for r in samples};hours=p["directional_hours"]
    panel=table(r,"market_panel",["decision_t","hours"]+symbols);mp={}
    for t,h,*v in panel:
        check(t in clocks and h in hours and (t,h) not in mp and all(math.isfinite(z) and z>-100 for z in v),"invalid panel")
        mp[t,h]=v
    check(len(mp)==len(clocks)*len(hours),"incomplete panel")
    paths=table(r,"paths",S.PATH_COLS);fixed_paths=[];prev={}
    check(len(paths)==len(samples)*len(hours),"incomplete path count")
    idx={s:i for i,s in enumerate(symbols)}
    for i,row in enumerate(paths):
        sid,h,ref0,c,hi,lo,barrier,obs=row
        check(sid==i//len(hours) and h==hours[i%len(hours)],"path ordering/coverage")
        x=dict(zip(S.SAMPLE_COLS,samples[sid]));t=x["decision_t"];s=x["symbol"]
        check(all(math.isfinite(v) for v in (ref0,c,hi,lo)) and 0<lo<=min(c,ref0)<=max(c,ref0)<=hi,"invalid path prices")
        check(close(100*(c/ref0-1),mp[t,h][idx[s]]),"subject/panel mismatch")
        # Independently verify the direction, costs, and adverse carry arithmetic.
        gross,base,stress,carry=S.short_returns(ref0,c,h,p)
        check(close(gross,-mp[t,h][idx[s]]),"short gross sign mismatch")
        for net,scen in ((base,"base"),(stress,"stress")):
            f=p["costs"][scen]["fee_bps"]/10000;sl=p["costs"][scen]["slip_bps"]/10000
            entry=ref0*(1-sl);exit=c*(1+sl)
            check(close(net,100*(entry-exit-f*(entry+exit))/ref0),"short ledger mismatch")
        check(close(carry,stress-p["carry_stress_bps_per_started_8h"]*math.ceil(h/8)/100),"carry mismatch")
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
        if x["source"]=="fixed":fixed_paths.append([s,t]+row[1:])
    fp=[row for row in panel if (row[0]-start)%p["fixed_step_seconds"]==0]
    check(len(fixed_core)==ref3["fixed_samples"] and S.digest(fixed_core)==ref3["fixed_samples_sha256"],"fixed sample fingerprint")
    check(len(fixed_paths)==ref3["fixed_paths"] and S.digest(fixed_paths)==ref3["fixed_paths_sha256"],"fixed path fingerprint")
    check(len(fp)==ref3["fixed_panel_rows"] and S.digest(fp)==ref3["fixed_panel_sha256"],"fixed panel fingerprint")
    check(r["counts"]==dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),source_counts=dict(sc),rebound_scan_by_symbol=scans),"count mismatch")
    check(equivalent(S.summarize(samples,paths,panel,p),r["summary"]),"summary reconciliation failed")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"
def summary_md(r):
    out=["# Phase 19D.4.2.0 — Independent Trend Short opportunity screen","",
         f"Status: **{r['benchmark_status']}**. Reused 2025 development only. Not strategy admission.","",
         "## Data audit","",json.dumps(r["audit"]["counts"],sort_keys=True),"",
         f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(out+["Data/reference gate blocked comparison. Review manifest.json and audit.json before rerunning."])
    su=r["summary"];counts=r["counts"]
    out+=["## Coverage","",json.dumps({k:v for k,v in counts.items() if k!="rebound_scan_by_symbol"},sort_keys=True),"",
          "D4.1C fixed sample, raw path and market panel fingerprints matched.","",
          "## Predeclared comparisons (12h)","","| Source/cohort | N | Gross % | Base net % | Stress net % | Stress+carry % | Median net % | Peer excess pp | Own-week pp | Net %/opportunity |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for src,g in su["cohorts"].items():
        for k,v in g["12"].items():
            out.append(f"| {src}/{k} | {v['n']} | {fmt(v['mean_gross_pct'])} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['median_base_net_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {fmt(v['mean_own_week_excess_gross_pct'])} | {fmt(v['base_net_pct_per_opportunity'])} |")
    out+=["","## Hypothetical forward paths","","| Source/cohort | Hours | N | Base net % | Stress+carry % | Peer excess pp | Positive net | Median favorable % | Median adverse % | Fav / Adv / Amb / None |","|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for src,g in su["cohorts"].items():
        for h,co in g.items():
            for k in ("all",S.PRIMARY[src],"downtrend_persistent_weak" if src=="fixed" else "not_failed"):
                v=co[k];b=v["barrier_counts"]
                out.append(f"| {src}/{k} | {h} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {pct(v['positive_base_fraction'])} | {fmt(v['median_mfe_pct'])} | {fmt(v['median_mae_pct'])} | "+"/".join(str(b[k]) for k in ("favorable_first","adverse_first","ambiguous","none"))+" |")
    out+=["","## Weekly cluster intervals (descriptive; 24h secondary)","","| Measure | N | Weeks | Mean | 2.5% | 97.5% |","|---|---:|---:|---:|---:|---:|"]
    for tag,g in su["weekly_bootstrap"].items():
        for k,v in g.items():out.append(f"| {tag}/{k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    for k in ("fixed_same_clock_primary_minus_nonprimary_gross_pct","rebound_failed_minus_nonfailed_same_symbol_week_base_pct"):
        v=su[k];out.append(f"| {k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    out+=["","## Robustness of primary cohorts","","| Source/horizon/quarter or sensitivity | N | Base net % | Stress+carry % | Peer excess pp |","|---|---:|---:|---:|---:|"]
    for tag,d in su["dispersion"].items():
        for q,v in d["quarter"].items():out.append(f"| {tag}/{q} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
        out.append(f"| {tag}/trim top 1% | {d['trim_top_1pct_n']} | {fmt(d['trim_top_1pct_mean_base_pct'])} | n/a | n/a |")
        valid=[(s,v) for s,v in d["leave_one_symbol_out"].items() if v["mean_base_net_pct"] is not None]
        if valid:
            s,v=min(valid,key=lambda x:x[1]["mean_base_net_pct"])
            out.append(f"| {tag}/worst leave-one-out (omit {s}) | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
    out+=["","Full leave-one-symbol-out, symbol, macro and downtrend context breakdowns: summary.json.","","## Limitations",""]
    return "\n".join(out+["- "+x for x in r["limitations"]])+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True)
    args=ap.parse_args();dest=pathlib.Path(args.output)
    check(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"destination must be new")
    r=json.loads(pathlib.Path(args.input).read_bytes());verify(r)
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text(),"audit.json":json.dumps(r.pop("audit"),separators=(",",":"),allow_nan=False)}
    for k in ("summary","samples","paths","market_panel"):
        if k in r:entries[k+".json"]=json.dumps(r.pop(k),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head;r["verification"]="passed_local_report_reconciliation"
    r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d420-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(tmp,dest)
    finally:
        os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
