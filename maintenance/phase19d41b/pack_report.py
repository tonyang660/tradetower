"""Validate actual event ledgers and create an atomic compact research report."""
import argparse, hashlib, json, math, pathlib, os, tempfile, zipfile
from collections import Counter,defaultdict
import study as S
import event_engine as E
import data_contract as D

DIR=pathlib.Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def check(condition,message):E.require(condition,message)
def close(x,y):return math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-9)
def rows(table,cols):
    check(table["columns"]==cols,"unexpected detail schema")
    for row in table["rows"]:
        check(len(row)==len(cols),"truncated detail row")
        yield dict(zip(cols,row))

def verify(r):
    p=json.loads((DIR/"protocol.json").read_bytes())
    check(r["protocol"]==p and r["version"]==S.VERSION,"unexpected protocol/version")
    hashes={n:sha((DIR/n).read_bytes()) for n in ("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","v1_study.py","study.py")}
    check(r["source_hashes"]==hashes,"source mismatch")
    check(r["runtime"]["read_only_session_verified"] is True,"read-only session not verified")
    audit=r["audit"];start,end=E.epoch(p["start"]),E.epoch(p["end"])
    check(set(audit["by_symbol"])==set(p["symbols"]),"incomplete data audit")
    blocked=bool(audit["counts"]["symbols_invalid"] or audit["counts"]["field_mismatches"]["close"]
                 or audit["counts"]["cross_4h_close_mismatches"])
    if blocked:
        check(not r["ok"] and r["benchmark_status"]=="blocked_data_audit" and audit["status"]=="blocked"
              and not any(k in r for k in ("events","opportunities","diagnostics","summary")),"blocked audit leaked event results")
        return
    if r["benchmark_status"] in ("blocked_reference_data_changed","blocked_reference_replay_mismatch"):
        check(not r["ok"] and not any(k in r for k in ("events","opportunities","diagnostics","summary")),"blocked comparison leaked output")
        if r["benchmark_status"]=="blocked_reference_data_changed":
            check(bool(r["reference_data_changes"]),"missing changed reference data")
        else:
            check(any(r["reference_replay"][k]!=p["reference"][k] for k in r["reference_replay"]),"reference replay did not differ")
        return
    check(r["ok"] is True and r["benchmark_status"] in ("complete","provisional_review"),"invalid benchmark status")
    check(set(r["reference_replay"])=={"opportunity_ids_sha256","v1_primary_rows_sha256","opportunities"}
          and all(r["reference_replay"][k]==p["reference"][k] for k in r["reference_replay"]),"reference replay mismatch")
    check(r["integrity"]["macro"]==p["reference"]["data"]["macro"],"reference macro mismatch")
    check(audit["status"]==("provisional_ohl_review" if audit["counts"]["candles_disagree"] else "matched"),"audit status mismatch")
    check(r["benchmark_status"]==("provisional_review" if audit["counts"]["candles_disagree"] else "complete"),"unacknowledged discrepancies")
    expected_5=(end-start+p["warmup_hours"]*3600)//300
    expected_15=expected_5//3
    check(audit["counts"]["candles_compared"]==len(p["symbols"])*expected_15
          and audit["counts"]["cross_4h_close_checks"]==len(p["symbols"])*((end-start)//14400+1),"incomplete audit counts")
    for symbol,a in audit["by_symbol"].items():
        b=r["integrity"]["local"][symbol]
        check(a["status"]=="checked" and a["five_rows"]==expected_5 and a["derived_15m_rows"]==expected_15
              and a["ohlc_15m"]["checked"]==expected_15 and a["five_sha256"]==b["five_sha256"]
              and a["derived_15m_sha256"]==b["derived_15m_sha256"] and a["native_15m_sha256"]==b["native_15m_sha256"],"audit replay mismatch "+symbol)
        check(all(a[k]==p["reference"]["data"]["local"][symbol][k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")),"reference source mismatch "+symbol)
    ops={};last={};formed=Counter()
    for op in rows(r["opportunities"],S.OP_COLS):
        oid=op["opportunity_id"];t=op["setup_t"];s=op["symbol"]
        check(oid==f"{s}:{t}" and oid not in ops and s in p["symbols"],"duplicate/invalid opportunity")
        check(start<=t<=end-p["observation_hours"]*3600 and t%900==0 and op["deadline"]==t+p["observation_hours"]*3600,
              "invalid setup timestamp")
        check(t-last.get(s,t-p["formation_cooldown_hours"]*3600)>=p["formation_cooldown_hours"]*3600,"cooldown violation")
        last[s]=t;formed[s]+=1
        check(op["regime_asof"]==(t-900)//3600*3600 and op["macro_asof"]==t//14400*14400,"regime lookahead")
        check(op["regime"] in ("uptrend","downtrend","chop","transition") and 0<=op["hourly_er"]<=1+1e-12,"invalid qualifier")
        check(op["random_delay_bars"]==S.random_delay(p,op),"random clock mismatch")
        check(op["impulse_high"]>=op["swing_high"] and t<=op["impulse_high_t"]<=t+p["pullback_window_bars"]*300,"developing impulse mismatch")
        pb=op["pullback_t"];st=op["stabilize_t"]
        if pb is not None:
            check(t<pb<=t+p["pullback_window_bars"]*300 and pb%300==0 and op["pullback_status"]=="pullback_observed"
                  and op["impulse_high_t"]<=pb,"pullback clock mismatch")
            frac=(op["impulse_high"]-op["pullback_close"])/(op["impulse_high"]-op["swing_low"])
            check(p["pullback_min_fraction"]-1e-12<=frac<=p["pullback_max_fraction"]+1e-12,"pullback band mismatch")
        if st is not None:
            check(pb is not None and pb<st<=pb+p["stabilization_window_bars"]*300 and st%300==0 and op["stabilize_status"]=="stabilized","stabilization clock mismatch")
            check(op["stabilized_low"]>op["swing_low"] and close(op["stop"],op["stabilized_low"]-p["stop_buffer_atr"]*op["setup_atr"])
                  and op["retest_target"]==op["impulse_high"],"frozen bracket mismatch")
            proj=op["stabilized_low"]+p["projection_leg_multiple"]*(op["impulse_high"]-op["swing_low"])
            levels=[x for x in op["prior_hour_highs"] if op["impulse_high"]<x<proj]
            cap=min(levels) if levels else None
            check(close(op["projection_raw"],proj) and op["resistance_cap"]==cap
                  and close(op["projection_target"],cap if cap is not None else proj),"projection mismatch")
        for key in ("reclaim_t","random_t"):
            if op[key] is not None:
                check(st is not None and st<op[key]<=st+p["continuation_window_bars"]*300 and op[key]%300==0,"trigger clock mismatch")
        if op["random_t"] is not None:check(op["random_t"]==st+300*op["random_delay_bars"],"random trigger mismatch")
        ops[oid]=op
    for s,scan in r["counts"]["by_symbol"].items():
        check(formed[s]==scan.get("formed",0)
              and scan.get("rising_edge",0)==scan.get("formed",0)+scan.get("cooldown_suppressed",0),"formation count mismatch")
    pairs=defaultdict(dict);totals=defaultdict(lambda:[Counter(),0.,0.,0])
    evcols=S.EV_COLS+[sc+"."+k for sc in S.SCENARIOS for k in S.LEDGER_COLS]
    for ev in rows(r["events"],evcols):
        oid=ev["opportunity_id"]; arm=ev["arm"];op=ops[oid]
        check(arm in S.ARMS and arm not in pairs[oid],"duplicate/invalid arm")
        pairs[oid][arm]=ev
        dt=ev["decision_t"];et=ev["entry_t"]
        expected,stop,target=S.decisions(op)[arm]
        if dt is not None:
            check(ev["stop"]==stop and ev["target"]==target,"bracket not bound to decision")
            reason,rr,cr=S.V.geometry(p,ev["decision_reference"],stop,target)
            check((rr is None and ev["planned_reward_r"] is None or rr is not None and close(rr,ev["planned_reward_r"]))
                  and (cr is None and ev["planned_cost_r"] is None or cr is not None and close(cr,ev["planned_cost_r"])),"decision geometry mismatch")
            if reason:check(ev["status"]=="decision_"+reason and et is None,"rejected decision executed")
            else:
                reason,rr,cr=S.V.geometry(p,ev["entry_reference"],stop,target)
                check((rr is None and ev["open_reward_r"] is None or rr is not None and close(rr,ev["open_reward_r"]))
                      and (cr is None and ev["open_cost_r"] is None or cr is not None and close(cr,ev["open_cost_r"])),"open geometry mismatch")
                if reason:check(ev["status"]=="open_"+reason and et is None,"rejected open executed")
                else:check(et==dt,"valid quote not replayed")
        check(dt==expected,"decision not bound to setup clock")
        if dt is not None:check(op["setup_t"]<=dt<op["deadline"],"decision outside observation")
        if et is not None:check(et==dt and et<ev["exit_observed_by"]<=op["deadline"],"entry/exit clock mismatch")
        for sc in S.SCENARIOS:
            status=ev[sc+".status"] or ev["status"]
            count=totals[arm,sc];count[0][status]+=1
            if status in D.CLOSED|{"right_censored"}:
                check(et is not None and ev["entry_reference"]>ev["stop"]>0 and ev["target"]>ev["entry_reference"],"invalid executed bracket")
                check(ev["stop"]==stop and ev["target"]==target,"changed structural bracket")
                for ref in (ev["decision_reference"],ev["entry_reference"]):
                    check(S.V.geometry(p,ref,ev["stop"],ev["target"])[0] is None,"geometry gate bypass")
                risk=ev["entry_reference"]-ev["stop"]
                check(close(risk,ev["nominal_risk_price"]),"risk mismatch")
                if status=="right_censored":check(ev["exit_observed_by"]==op["deadline"] and ev["exit_bar_open"] is None,"censor misrepresented")
                else:check(ev["exit_bar_open"]+300==ev["exit_observed_by"] and ev["exit_bar_open"]>=et,"invalid exit bar")
                ledger=E.price_ledger(ev["entry_reference"],ev["raw_exit"],1,risk,p["costs"][sc])
                for k,x in ledger.items():check(close(ev[sc+"."+k],x),"ledger mismatch "+k)
                count[1]+=ledger["net_r"];count[3]+=1
                if status in D.CLOSED:count[2]+=ledger["net_r"]
            else:
                check(ev[sc+".net_r"] is None,"non-fill has net R")
    check(len(ops)==r["counts"]["opportunities"]==len(pairs)
          and len(r["events"]["rows"])==r["counts"]["events"]==len(ops)*len(S.ARMS),"detail count mismatch")
    for oid,pair in pairs.items():
        check(set(pair)==set(S.ARMS),"missing control")
        a,b=pair["stabilize_projection"],pair[S.PRIMARY]
        if ops[oid]["regime"]=="uptrend":
            check(all(a[k]==b[k] for k in a if k!="arm"),"regime gate changed a qualified event")
        else:
            check(b["status"]=="regime_ineligible" and b["entry_t"] is None,"unqualified event executed")
    check(S.digest(list(ops))==p["reference"]["opportunity_ids_sha256"],"detail opportunity fingerprint mismatch")
    old_rows=[]
    for row in r["events"]["rows"]:
        if row[evcols.index("arm")]=="v1_trend_reclaim":
            row=list(row);row[evcols.index("arm")]="trend_reclaim";old_rows.append(row)
    check(S.digest(old_rows)==p["reference"]["v1_primary_rows_sha256"],"old event fingerprint mismatch")
    expected_diag={(oid,sig,h) for oid,o in ops.items() for sig in S.SIGNALS if o[sig+"_t"] is not None for h in p["forward_hours"]}
    seen=set()
    for d in rows(r["diagnostics"],S.DIAG_COLS):
        oid,sig,h=d["opportunity_id"],d["signal"],d["hours"];key=(oid,sig,h)
        check(key in expected_diag and key not in seen,"diagnostic duplicate or unexpected signal");seen.add(key)
        op=ops[oid];t=d["decision_t"];ref=d["reference_open"];c=d["terminal_close"];hi=d["max_high"];lo=d["min_low"]
        check(t==op[sig+"_t"] and t+h*3600<=op["deadline"] and 0<lo<=min(c,ref)<=max(c,ref)<=hi,"diagnostic clock/price mismatch")
        check(close(d["gross_return_pct"],100*(c/ref-1)) and close(d["net_base_return_pct"],100*E.price_ledger(ref,c,1,ref,p["costs"]["base"])["net_r"])
              and close(d["mfe_pct"],100*(hi/ref-1)) and close(d["mae_pct"],100*(1-lo/ref)),"diagnostic arithmetic mismatch")
    check(seen==expected_diag and len(seen)==r["counts"]["diagnostics"],"missing diagnostic records")
    for arm in S.ARMS:
        for sc in S.SCENARIOS:
            count,marked,closed,filled=totals[arm,sc]
            m=r["summary"]["arms"][arm]["scenarios"][sc]
            check(m["status_counts"]==dict(count) and m["filled"]==filled and m["n"]==len(ops)
                  and close(m["closed_sum_net_r"],closed)
                  and (close(m["opportunity_mean_marked_net_r"],marked/len(ops)) if ops else m["opportunity_mean_marked_net_r"] is None),"summary mismatch")
    for arm in S.ARMS:
        for scope in ("scenarios","qualified_subset"):
            group=[pair[arm] for oid,pair in pairs.items() if scope=="scenarios" or ops[oid]["regime"]=="uptrend"]
            for sc in S.SCENARIOS:
                closed=[e[sc+".net_r"] for e in group if e[sc+".status"] in D.CLOSED]
                wins=sum(v>0 for v in closed);loss=-sum(v for v in closed if v<0)
                m=r["summary"]["arms"][arm][scope][sc]
                expect=dict(closed=len(closed),closed_mean_net_r=sum(closed)/len(closed) if closed else None,
                            closed_win_rate=wins/len(closed) if closed else None,
                            closed_profit_factor=sum(v for v in closed if v>0)/loss if loss else None)
                check(m["n"]==len(group),"cohort summary size mismatch")
                for k,v in expect.items():
                    check(m[k] is None if v is None else m[k] is not None and close(m[k],v),"closed metric mismatch "+k)
    # Independently reconcile path diagnostic group means and counts.
    grouped=defaultdict(list)
    for d in r["diagnostics"]["rows"]:
        for scope in ("all",ops[d[0]]["regime"]):grouped[f"{scope}/{d[1]}/{d[3]}h"].append(d)
    check(set(grouped)==set(r["summary"]["forward"]),"forward group coverage mismatch")
    for k,g in grouped.items():
        m=r["summary"]["forward"][k]
        check(m["n"]==len(g) and close(m["mean_gross_pct"],sum(d[8] for d in g)/len(g))
              and close(m["mean_net_base_pct"],sum(d[9] for d in g)/len(g))
              and close(m["positive_net_fraction"],sum(d[9]>0 for d in g)/len(g)),"forward aggregate mismatch")
    for name,v in r["summary"]["paired"].items():
        scope,comp,sc=name.split("/");a,b=comp.split("_minus_")
        g=[pair for oid,pair in pairs.items() if scope=="all" or ops[oid]["regime"]=="uptrend"]
        diffs=[(pair[a][sc+".net_r"] or 0)-(pair[b][sc+".net_r"] or 0) for pair in g]
        check(v["n"]==len(diffs) and (close(v["mean"],sum(diffs)/len(diffs)) if diffs else v["mean"] is None),"paired mean mismatch")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"
def summary_md(r):
    out=["# Phase 19D.4.1B — Structural Trend Long development study","",
         f"Status: **{r['benchmark_status']}**. This is not strategy admission or validation.","",
         "## Source audit","",json.dumps(r["audit"]["counts"],sort_keys=True),"",
         f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(out+["Data/reference gate blocked comparison. Inspect manifest.json and audit.json; review before rerunning."])
    su=r["summary"]
    out+=["## All formation opportunities (2025 development)","",
          f"Formations: {r['counts']['opportunities']:,}. Arms: {r['counts']['events']:,}.",
          "No-fill=0; censored positions use hypothetical marks, not realized exits.","",
          "| Arm | Filled | Closed | Censored | Base R/op | Closed base R/trade | Closed stress R/trade | Net PF | Win % |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for arm,g in su["arms"].items():
        b=g["scenarios"]["base"];st=g["scenarios"]["stress"];fr=g["scenarios"]["frictionless"]
        out.append(f"| {arm} | {b['filled']} | {b['closed']} | {b['censored']} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(b['closed_mean_net_r'])} | {fmt(st['closed_mean_net_r'])} | {fmt(b['closed_profit_factor'])} | {pct(b['closed_win_rate'])} |")
    out+=["","## Prior-uptrend subset (pre-entry, same opportunity set)","",
          "| Arm | Opportunities | Closed | Base R/op | Closed base R/trade | Closed stress R/trade | Net PF |","|---|---:|---:|---:|---:|---:|---:|"]
    for arm,g in su["arms"].items():
        b=g["qualified_subset"]["base"];st=g["qualified_subset"]["stress"]
        out.append(f"| {arm} | {b['n']} | {b['closed']} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(b['closed_mean_net_r'])} | {fmt(st['closed_mean_net_r'])} | {fmt(b['closed_profit_factor'])} |")
    out+=["","## Primary arm by quarter","","| Quarter | Opportunities | Closed | Base R/op | Stress R/op |","|---|---:|---:|---:|---:|"]
    for q,g in su["arms"][S.PRIMARY]["quarter"].items():
        b=g["base"]
        out.append(f"| {q} | {b['n']} | {b['closed']} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(g['stress']['opportunity_mean_marked_net_r'])} |")
    out+=["","## Matched differences, base costs","","Weekly bootstrap intervals are descriptive, not significance tests.","",
          "| Scope/comparison | N | Mean R/op difference | 2.5% | 97.5% |","|---|---:|---:|---:|---:|"]
    for name,v in su["paired"].items():
        if name.endswith("/base"):out.append(f"| {name.removesuffix('/base')} | {v['n']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
    out+=["","## Geometry at all decisions (prior-uptrend cohort)","","| Arm | Decisions | Valid bracket | Median reward R | Median cost R | Gate counts |","|---|---:|---:|---:|---:|---|"]
    for arm,g in su["arms"].items():
        x=g["qualified_geometry"]
        out.append(f"| {arm} | {x['decisions']} | {x['valid_bracket']} | {fmt(x['median_reward_r'])} | {fmt(x['median_cost_r'])} | {json.dumps(x['independent_gate_counts'],sort_keys=True)} |")
    out+=["","## Forward path diagnostics, prior-uptrend (not actual trades)","","| Signal/horizon | N | Mean gross % | Mean base net % | Median MFE % | Median MAE % |","|---|---:|---:|---:|---:|---:|"]
    for k,x in sorted(su["forward"].items()):
        if k.startswith("uptrend/"):out.append(f"| {k} | {x['n']} | {fmt(x['mean_gross_pct'])} | {fmt(x['mean_net_base_pct'])} | {fmt(x['median_mfe_pct'])} | {fmt(x['median_mae_pct'])} |")
    out+=["","## Formation funnel","",json.dumps(su["formation_funnel"],sort_keys=True),"","## Limitations",""]
    return "\n".join(out+["- "+x for x in r["limitations"]])+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True)
    args=ap.parse_args();dest=pathlib.Path(args.output)
    check(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"destination must be new")
    r=json.loads(pathlib.Path(args.input).read_bytes())
    verify(r)
    # No duplicated verbose report. Columnar ledger and full grouped summary
    # stay in separately named members, independently readable after unzip.
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text(),
             "audit.json":json.dumps(r.pop("audit"),separators=(",",":"),allow_nan=False)}
    for key in ("opportunities","events","summary","diagnostics"):
        if key in r:entries[key+".json"]=json.dumps(r.pop(key),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head
    r["verification"]="passed_local_report_reconciliation"
    r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,temp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d41b-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(temp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(temp,dest) # no clobber if another process created dest
    finally:
        os.unlink(temp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
