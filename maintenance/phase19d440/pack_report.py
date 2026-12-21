"""Independent transition and future path replay from compact close grid; atomic ZIP."""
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
    # All references and new causal features replayed from full canonical close grid.
    clocks=list(range(start,last+1,p["fixed_step_seconds"]))
    extra={t:S.feature_grid(p,grids,first,t) for t in clocks}
    samples=table(r,"samples",S.SAMPLE_COLS);ncore=len(S.C.SAMPLE_COLS)
    check(len(samples)==len(symbols)*len(clocks),"fixed coverage")
    fixed=[]
    for i,row in enumerate(samples):
        sid,src,s,t,oid,reg=row[:6];exp_s=symbols[i//len(clocks)];exp_t=clocks[i%len(clocks)]
        check(sid==i and (src,s,t)==("fixed",exp_s,exp_t) and oid is None and reg is None,"invalid fixed sample")
        check(equivalent(row[ncore:],extra[t][s]),"transition feature/label replay mismatch")
        fixed.append(row[1:ncore])
    check(len(fixed)==ref3["fixed_samples"] and S.digest(fixed)==ref3["fixed_samples_sha256"],"reference sample mismatch")
    paths=table(r,"paths",S.PATH_COLS);panel=table(r,"market_panel",["decision_t","hours"]+symbols)
    hours=p["directional_hours"];check(len(paths)==len(samples)*len(hours),"path coverage")
    check(len(panel)==len(clocks)*len(hours),"panel coverage")
    mp={};ix={s:i for i,s in enumerate(symbols)}
    for i,row in enumerate(panel):
        t,h,*v=row
        check((t,h)==(clocks[i//len(hours)],hours[i%len(hours)]) and all(math.isfinite(z) and z>-100 for z in v),"invalid panel row")
        mp[t,h]=v
    fixed_paths=[];prev=None
    for i,row in enumerate(paths):
        sid,h,ref,c,hi,lo,barrier,obs=row
        check(sid==i//len(hours) and h==hours[i%len(hours)],"path order")
        s,t=samples[sid][2:4]
        check(all(math.isfinite(v) for v in (ref,c,hi,lo)) and 0<lo<=min(c,ref)<=max(c,ref)<=hi,"invalid path prices")
        check(c==S.get(grids[s],first,t+h*3600),"terminal close not canonical")
        check(close(100*(c/ref-1),mp[t,h][ix[s]]),"subject/panel mismatch")
        for side,sign in (("long",1),("short",-1)):
            gross,base,stress,carry=S.net_returns(ref,c,h,p,side)
            check(close(gross,sign*mp[t,h][ix[s]]),"gross sign mismatch")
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
        if prev and prev[0]==sid:
            check(ref==prev[2] and hi>=prev[4] and lo<=prev[5],"nonmonotonic path")
            if prev[6]!="none":check((barrier,obs)==tuple(prev[6:8]),"changed first barrier")
            elif obs is not None:check(obs>t+prev[1]*3600,"retroactive barrier")
        prev=row;fixed_paths.append([s,t]+row[1:])
    check(len(fixed_paths)==ref3["fixed_paths"] and S.digest(fixed_paths)==ref3["fixed_paths_sha256"],"reference path mismatch")
    check(len(panel)==ref3["fixed_panel_rows"] and S.digest(panel)==ref3["fixed_panel_sha256"],"reference panel mismatch")
    counts=dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),
        contexts=dict(Counter(row[S.SAMPLE_COLS.index("context_state")] for row in samples)),
        impulses=dict(Counter(row[S.SAMPLE_COLS.index("impulse_state")] for row in samples)),
        families=dict(Counter(row[S.SAMPLE_COLS.index("transition_family")] or "none" for row in samples)))
    check(counts==r["counts"],"counts mismatch")
    check(equivalent(S.summarize(samples,paths,panel,grids,first,p),r["summary"]),"summary reconciliation failed")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"

def summary_md(r):
    p=r["protocol"];a=r["audit"];x=["# Phase 19D.4.4.0 — Transition opportunity and classifier diagnostics","",
        f"Status: **{r['benchmark_status']}**. Reused 2025 development; no strategy admission.","","## Audit","",
        json.dumps(a["counts"],sort_keys=True),"",
        f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:
        x += ["Blocked: no strategy or classifier outcomes were emitted.",str(r.get("reference_data_changes",r.get("reference_replay","")))]
        return "\n".join(x)+"\n"
    x += ["## Coverage","",json.dumps(r["counts"],sort_keys=True),"","Prior fixed sample, raw path and synchronized panel fingerprints matched.","",
          "## Primary 12h opportunity comparisons","",
          "| Family / cohort | N | Gross % | Base net % | Stress+carry % | Median net % | Positive | Peer excess pp | Own-week pp |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    s=r["summary"]
    for f,hs in s["cohorts"].items():
        for k,v in hs["12"].items():
            x.append(f"| {f}/{k} | {v['n']} | {fmt(v['mean_gross_pct'])} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['median_base_net_pct'])} | {pct(v['positive_base_fraction'])} | {fmt(v['mean_peer_excess_gross_pct'])} | {fmt(v['mean_own_week_excess_gross_pct'])} |")
    x += ["","## Horizons and path geometry","",
          "| Family | Hours | N | Base net % | Stress+carry % | MFE median % | MAE median % | +/-1% favorable/adverse/ambiguous/none | Reference ahead/touched |",
          "|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for f,hs in s["cohorts"].items():
        for h,vv in hs.items():
            v=vv["selected"];b=v["barrier_counts"];rc=v["reference_counts"]
            x.append(f"| {f} | {h} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['median_mfe_pct'])} | {fmt(v['median_mae_pct'])} | "+"/".join(str(b.get(k,0)) for k in ("favorable_first","adverse_first","ambiguous","none"))+f" | {rc.get('touched',0)+rc.get('not_touched',0)}/{rc.get('touched',0)} |")
    x += ["","Reference = close at t-16h; contact is not an executed target. More detailed path/geometry metrics in summary.json.","",
          "## Predictive classifier screen","",
          "Realized future labels: >=1% absolute close-to-close displacement and hourly efficiency >=0.35, otherwise unresolved. Unresolved is not a verified range or chop. Directional precision counts unresolved outcomes as misses. Coverage/recall must accompany precision.","",
          "| Horizon | Model | N eligible | N directional | Coverage | Directional precision | Directional recall | Opposite direction |",
          "|---|---|---:|---:|---:|---:|---:|---:|"]
    c=s["classifier"]["future_path"]
    for h,v in c.items():
        for k,m in v["models"].items():
            x.append(f"| {h}h | {k} | {v['n']} | {m['directional_n']} | {pct(m['coverage'])} | {pct(m['directional_precision'])} | {pct(m['directional_recall'])} | {pct(m['opposite_fraction'])} |")
        x.append(f"| {h}h | realized up/down/unresolved | {v['n']} | {v['realized_counts'].get('up',0)}/{v['realized_counts'].get('down',0)}/{v['realized_counts'].get('unresolved',0)} | — | — | — | — |")
    x += ["","Confusion counts, existing state transitions and per-state future path behavior in summary.json.","",
          "## Weekly cluster intervals (descriptive, primary 12h)","",
          "| Measure | N | Weeks | Mean | 2.5% | 97.5% |","|---|---:|---:|---:|---:|---:|"]
    for k,vv in s["weekly_bootstrap"].items():
        for a0,v in vv.items():x.append(f"| {k}/{a0} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    for k,v in s["matched"].items():x.append(f"| {k} | {v['n']} | {v['weeks']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    x += ["","## Robustness (12h selected)","",
          "| Family / split | N | Base net % | Stress+carry % | Peer excess pp |","|---|---:|---:|---:|---:|"]
    for f,d in s["dispersion"].items():
        for k in ("quarter","macro","peer_breadth","hour_state"):
            for a0,v in d[k].items():x.append(f"| {f}/{k}/{a0} | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
        x.append(f"| {f}/trim top 1% | {d['trim_top_1pct_n']} | {fmt(d['trim_top_1pct_mean_base_pct'])} | n/a | n/a |")
        loo=[(v['mean_base_net_pct'],k,v) for k,v in d["leave_one_symbol_out"].items() if v["mean_base_net_pct"] is not None]
        if loo:
            _,k,v=min(loo,key=lambda a:a[0]);x.append(f"| {f}/worst leave-one-out (omit {k}) | {v['n']} | {fmt(v['mean_base_net_pct'])} | {fmt(v['mean_stress_carry_pct'])} | {fmt(v['mean_peer_excess_gross_pct'])} |")
    x += ["","## Limitations",""]+["- "+z for z in r["limitations"]]
    return "\n".join(x)+"\n"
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
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d440-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(tmp,dest)
    finally:
        os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
