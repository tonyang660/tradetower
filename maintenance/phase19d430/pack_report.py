"""Independent range clock/label replay from compact close grid; atomic ZIP."""
import argparse,hashlib,json,math,pathlib,os,tempfile,zipfile
from collections import Counter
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
    a=r["audit"];start,end=E.epoch(p["start"]),E.epoch(p["end"]);last=end-86400;first=start-p["warmup_hours"]*3600
    symbols=p["symbols"];reference=p["reference"]["data"];ref3=p["reference_d41c"]
    keys=("samples","paths","market_panel","summary","close_grid")
    check(set(a["by_symbol"])==set(symbols),"incomplete audit")
    blocked=bool(a["counts"]["symbols_invalid"] or a["counts"]["field_mismatches"]["close"] or a["counts"]["cross_4h_close_mismatches"])
    if blocked:
        check(not r["ok"] and r["benchmark_status"]=="blocked_data_audit" and a["status"]=="blocked" and not any(k in r for k in keys),"blocked output leaked");return
    if r["benchmark_status"] in ("blocked_reference_data_changed","blocked_reference_replay_mismatch"):
        check(not r["ok"] and not any(k in r for k in keys),"blocked output leaked")
        if r["benchmark_status"]=="blocked_reference_data_changed":check(bool(r["reference_data_changes"]),"missing reference differences")
        else:check(any(ref3[k]!=v for k,v in r["reference_replay"].items()),"no replay difference")
        return
    check(r["ok"] is True,"invalid result")
    check(r["benchmark_status"]==("provisional_review" if a["counts"]["candles_disagree"] else "complete"),"unacknowledged discrepancy")
    check(a["status"]==("provisional_ohl_review" if a["counts"]["candles_disagree"] else "matched"),"audit status mismatch")
    check(r["integrity"]["macro"]==reference["macro"],"macro source changed")
    n5=(end-first)//300
    check(a["counts"]["candles_compared"]==len(symbols)*n5//3 and a["counts"]["cross_4h_close_checks"]==len(symbols)*((end-start)//14400+1),"incomplete audit counts")
    for s,b in a["by_symbol"].items():
        local=r["integrity"]["local"][s]
        check(b["status"]=="checked" and b["five_rows"]==n5 and b["derived_15m_rows"]==n5//3 and b["ohlc_15m"]["checked"]==n5//3,"incomplete symbol audit")
        check(all(b[k]==local[k]==reference["local"][s][k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")),"data fingerprint "+s)
    parity=r["reference_replay"]
    check(set(parity)==set(ref3)-{"protocol_sha256"} and all(ref3[k]==v for k,v in parity.items()),"reference mismatch")
    grid=r["close_grid"];grids=grid["by_symbol"]
    check(grid["first_open"]==first and grid["step"]==900 and set(grids)==set(symbols) and set(grid["close_grid_sha256"])==set(symbols),"invalid close grid")
    for s,v in grids.items():
        check(len(v)==n5//3 and all(math.isfinite(x) and x>0 for x in v) and S.digest(v)==grid["close_grid_sha256"][s],"invalid close sequence "+s)
    # Independently reconstruct the entire hourly scan and exact retained sample set.
    expected=[];scans={};ncore=len(S.C.SAMPLE_COLS)
    for s in symbols:
        scan=Counter()
        for t in range(start,last+1,p["range_step_seconds"]):
            rr=S.range_features(p,grids[s],first,t)
            scan["examined"]+=1;scan["state/"+rr[1]]+=1;scan["location/"+rr[-1]]+=1
            if (t-start)%p["fixed_step_seconds"]==0:src="fixed"
            elif rr[-1] in ("lower","upper"):src="edge_extra"
            else:continue
            scan[src]+=1;expected.append((s,t,src,rr))
        scans[s]=dict(scan)
    check(scans==r["counts"]["range_scan_by_symbol"],"hourly range scan mismatch")
    samples=table(r,"samples",S.SAMPLE_COLS)
    check(len(samples)==len(expected),"incomplete range sample set")
    fixed_rows={};fixed_core=[];sc=Counter()
    for i,(row,ex) in enumerate(zip(samples,expected)):
        x=dict(zip(S.SAMPLE_COLS,row));sid,src,s,t,oid,reg=row[:6];sym,clock,kind,rr=ex
        check(sid==i and (s,t,src)==(sym,clock,kind) and oid is None and reg is None,"invalid or missing sample")
        check(equivalent(row[ncore:],rr),"range label/geometry replay mismatch")
        check(x["hour_asof"]==t and x["market_asof"]==t//14400*14400 and x["hour_state"] in ("uptrend","downtrend","chop","transition") and 0<=x["hour_er"]<=1+1e-12,"invalid feature clock")
        if src=="fixed":fixed_rows[s,t]=x;fixed_core.append(row[1:ncore])
        sc[src]+=1
    check(len(fixed_core)==ref3["fixed_samples"] and S.digest(fixed_core)==ref3["fixed_samples_sha256"],"fixed reference sample mismatch")
    for row in samples:
        x=dict(zip(S.SAMPLE_COLS,row));v=fixed_rows[x["symbol"],x["market_asof"]]
        check(all(x[k]==v[k] for k in S.C.SAMPLE_COLS[9:]),"market snapshot mismatch")
    clocks={r[3] for r in samples};hours=p["directional_hours"]
    panel=table(r,"market_panel",["decision_t","hours"]+symbols);mp={}
    for t,h,*v in panel:
        check(t in clocks and h in hours and (t,h) not in mp and all(math.isfinite(z) and z>-100 for z in v),"invalid panel")
        mp[t,h]=v
    check(len(mp)==len(clocks)*len(hours),"incomplete panel")
    paths=table(r,"paths",S.PATH_COLS);fixed_paths=[];prev={};idx={s:i for i,s in enumerate(symbols)}
    check(len(paths)==len(samples)*len(hours),"incomplete path count")
    for i,row in enumerate(paths):
        sid,h,ref,c,hi,lo,barrier,obs=row[:8];ce,be,op,order=row[8:]
        check(sid==i//len(hours) and h==hours[i%len(hours)],"path ordering/coverage")
        x=dict(zip(S.SAMPLE_COLS,samples[sid]));t=x["decision_t"];s=x["symbol"]
        check(all(math.isfinite(v) for v in (ref,c,hi,lo)) and 0<lo<=min(c,ref)<=max(c,ref)<=hi,"invalid path prices")
        check(c==grids[s][(t+h*3600-first)//900-1],"terminal close not on canonical 15m close grid")
        check(close(100*(c/ref-1),mp[t,h][idx[s]]),"subject/panel mismatch")
        for side in S.SIDES:
            sign=1 if side=="long" else -1;gross,base,stress,carry=S.net_returns(ref,c,h,p,side)
            check(close(gross,sign*mp[t,h][idx[s]]),"direction sign mismatch")
            for net,scen in ((base,"base"),(stress,"stress")):
                fee=p["costs"][scen]["fee_bps"]/10000;sl=p["costs"][scen]["slip_bps"]/10000
                entry=ref*(1+sign*sl);exit=c*(1-sign*sl)
                check(close(net,100*(sign*(exit-entry)-fee*(entry+exit))/ref),"net ledger mismatch")
            check(close(carry,stress-p["carry_stress_bps_per_started_8h"]*math.ceil(h/8)/100),"carry mismatch")
        up=ref*(1+p["barrier_pct"]/100);down=ref*(1-p["barrier_pct"]/100)
        if barrier=="none":check(obs is None and hi<up and lo>down,"missed barrier")
        else:
            check(barrier in ("up_first","down_first","ambiguous") and type(obs)==int and t<obs<=t+h*3600 and obs%300==0,"barrier clock")
            check((barrier=="down_first" or hi>=up) and (barrier=="up_first" or lo<=down),"barrier price")
        side=S.side_for(x)
        if side is None:check(ce is be is op is order is None,"nonedge includes target evidence")
        else:
            lower,upper,mid=x["lower"],x["upper"],x["midpoint"]
            c_hit,b_hit,o_hit=(hi>=mid,lo<lower,hi>=upper) if side=="long" else (lo<=mid,hi>upper,lo<=lower)
            for tm,hit in ((ce,c_hit),(be,b_hit),(op,o_hit)):
                check((tm is not None)==hit and (tm is None or type(tm)==int and t<tm<=t+h*3600 and tm%300==0),"invalid boundary touch")
            if op is not None:check(ce is not None and ce<=op,"opposite before center")
            exp="none" if ce is be is None else "center_first" if be is None or (ce is not None and ce<be) else "breach_first" if ce is None or be<ce else None
            check(order==exp if exp is not None else order in ("center_first","breach_first","ambiguous"),"invalid center/breach ordering")
            oc=ref>=mid if side=="long" else ref<=mid;ob=ref<lower if side=="long" else ref>upper
            if oc:check(ce==t+300 and order=="center_first","entry gap center precedence")
            if ob:check(be==t+300 and order=="breach_first","entry gap breach precedence")
        if sid in prev:
            old=prev[sid];check(ref==old[2] and hi>=old[4] and lo<=old[5],"nonmonotonic path")
            if old[6]!="none":check((barrier,obs)==tuple(old[6:8]),"changed first price barrier")
            elif obs is not None:check(obs>t+old[1]*3600,"retroactive price barrier")
            for tm0,tm in zip(old[8:11],row[8:11]):
                if tm0 is not None:check(tm==tm0,"changed first boundary touch")
                elif tm is not None:check(tm>t+old[1]*3600,"retroactive boundary touch")
            if old[11] not in (None,"none"):check(old[11]==order,"changed first center/breach order")
        prev[sid]=row
        if x["source"]=="fixed":fixed_paths.append([s,t]+row[1:8])
    fp=[row for row in panel if (row[0]-start)%p["fixed_step_seconds"]==0]
    check(len(fixed_paths)==ref3["fixed_paths"] and S.digest(fixed_paths)==ref3["fixed_paths_sha256"],"fixed price path mismatch")
    check(len(fp)==ref3["fixed_panel_rows"] and S.digest(fp)==ref3["fixed_panel_sha256"],"fixed panel mismatch")
    check(r["counts"]==dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),source_counts=dict(sc),range_scan_by_symbol=scans),"count mismatch")
    check(equivalent(S.summarize(samples,paths,panel,p),r["summary"]),"summary reconciliation failed")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"
def summary_md(r):
    out=["# Phase 19D.4.3.0 — Range structure and boundary opportunity","",
         f"Status: **{r['benchmark_status']}**. Reused 2025 development only, no strategy admission.","",
         "## Data audit","",json.dumps(r["audit"]["counts"],sort_keys=True),"",
         f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(out+["Data/reference gate blocked comparison. Review manifest.json and audit.json before rerunning."])
    su=r["summary"];counts=r["counts"]
    agg=Counter()
    for v in counts["range_scan_by_symbol"].values():agg.update(v)
    out+=["## Coverage","",json.dumps({k:v for k,v in counts.items() if k!="range_scan_by_symbol"},sort_keys=True),"",
        "Full hourly range classifications and locations (includes unretained clocks):", "",json.dumps(dict(agg),sort_keys=True),"",
        "Prior fixed sample, raw path and synchronized panel fingerprints matched.","",
        "## Predeclared 6h comparison","","| Side / population / cohort | N | Gross % | Base net % | Stress+carry % | Median net % | Peer excess pp | Own-week pp | Net %/opportunity |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for side,d in su["cohorts"].items():
        for src,g in d.items():
            for k,v in g["6"].items():
                out.append(f"| {side}/{src}/{k} | {v['n']} | {fmt(v['mean_gross_pct'])} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['median_base_net_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {fmt(v['mean_own_week_excess_gross_pct'])} | {fmt(v['base_net_pct_per_opportunity'])} |")
    out+=["","## Forward marks and frozen boundary paths","","| Side/cohort | Hours | N | Base net % | Stress+carry % | Positive net | Center first | Breach first | Ambiguous | Neither | Opposite touch |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for side,d in su["cohorts"].items():
        for h,g in d["boundary"].items():
            for k,v in g.items():
                b=v["center_order_counts"]
                out.append(f"| {side}/{k} | {h} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {pct(v['positive_base_fraction'])} | {b.get('center_first',0)} | {b.get('breach_first',0)} | {b.get('ambiguous',0)} | {b.get('none',0)} | {v['opposite_touch_n']} |")
    out+=["","## Primary 6h boundary geometry (signed distances from next open)","","| Side | N | Next open same edge | Median center distance % | Median breach distance % | Median MFE % | Median MAE % |","|---|---:|---:|---:|---:|---:|---:|"]
    for side,d in su["cohorts"].items():
        v=d["boundary"]["6"]["structured"];z="lower" if side=="long" else "upper"
        out.append(f"| {side} | {v['n']} | {v['open_zone_counts'].get(z,0)} | {fmt(v['median_center_distance_pct'])} | {fmt(v['median_breach_distance_pct'])} | {fmt(v['median_mfe_pct'])} | {fmt(v['median_mae_pct'])} |")
    out+=["","## Weekly cluster intervals (descriptive; 12h secondary)","","| Measure | N | Weeks | Mean | 2.5% | 97.5% |","|---|---:|---:|---:|---:|---:|"]
    for tag,g in su["weekly_bootstrap"].items():
        for k,v in g.items():out.append(f"| {tag}/{k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    for k,v in su["matched"].items():out.append(f"| {k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    out+=["","## Robustness of structured edges","","| Side/horizon/quarter or sensitivity | N | Base net % | Stress+carry % | Peer excess pp |","|---|---:|---:|---:|---:|"]
    for tag,d in su["dispersion"].items():
        for q,v in d["quarter"].items():out.append(f"| {tag}/{q} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
        out.append(f"| {tag}/trim top 1% | {d['trim_top_1pct_n']} | {fmt(d['trim_top_1pct_mean_base_pct'])} | n/a | n/a |")
        valid=[(s,v) for s,v in d["leave_one_symbol_out"].items() if v["mean_base_net_pct"] is not None]
        if valid:
            s,v=min(valid,key=lambda x:x[1]["mean_base_net_pct"])
            out.append(f"| {tag}/worst leave-one-out (omit {s}) | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
    out+=["","Symbol, macro, reason, gap/open-zone and distance/excursion breakdowns: summary.json.","","## Limitations",""]
    return "\n".join(out+["- "+x for x in r["limitations"]])+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True)
    args=ap.parse_args();dest=pathlib.Path(args.output)
    check(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"destination must be new")
    r=json.loads(pathlib.Path(args.input).read_bytes());verify(r)
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text(),"audit.json":json.dumps(r.pop("audit"),separators=(",",":"),allow_nan=False)}
    for k in ("summary","samples","paths","market_panel","close_grid"):
        if k in r:entries[k+".json"]=json.dumps(r.pop(k),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head;r["verification"]="passed_local_report_reconciliation"
    r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d430-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(tmp,dest)
    finally:
        os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
