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
    hashes={n:sha((DIR/n).read_bytes()) for n in ("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","study.py")}
    check(r["source_hashes"]==hashes,"source mismatch")
    check(r["runtime"]["read_only_session_verified"] is True,"read-only session not verified")
    audit=r["audit"];start,end=E.epoch(p["start"]),E.epoch(p["end"])
    check(set(audit["by_symbol"])==set(p["symbols"]),"incomplete data audit")
    blocked=bool(audit["counts"]["symbols_invalid"] or audit["counts"]["field_mismatches"]["close"]
                 or audit["counts"]["cross_4h_close_mismatches"])
    if blocked:
        check(not r["ok"] and r["benchmark_status"]=="blocked_data_audit" and audit["status"]=="blocked"
              and "events" not in r and "opportunities" not in r and "summary" not in r,"blocked audit leaked event results")
        return
    check(r["ok"] is True and r["benchmark_status"] in ("complete","provisional_review"),"invalid benchmark status")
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
        check(op["random_delay_bars"]==S.random_delay(p,s,t),"random clock mismatch")
        pb=op["pullback_t"]
        if pb is not None:
            check(t<pb<=t+p["pullback_window_bars"]*300 and pb%300==0 and op["pullback_status"]=="pullback_observed","pullback clock mismatch")
            check(close(op["stop"],op["pullback_low"]-p["stop_buffer_atr"]*op["setup_atr"]) and op["target"]==op["swing_high"],"frozen structure mismatch")
        for key in ("reclaim_t","random_t"):
            if op[key] is not None:
                check(pb is not None and pb<op[key]<=pb+p["continuation_window_bars"]*300 and op[key]%300==0,"trigger clock mismatch")
        if op["random_t"] is not None:check(op["random_t"]==pb+300*op["random_delay_bars"],"random trigger mismatch")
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
        expected={"impulse_immediate":op["setup_t"],"pullback_immediate":op["pullback_t"],
                  "pullback_random":op["random_t"],"reclaim_all":op["reclaim_t"],
                  "trend_reclaim":op["reclaim_t"] if op["regime"]=="uptrend" else None}[arm]
        check(dt==expected,"decision not bound to setup clock")
        if dt is not None:check(op["setup_t"]<=dt<op["deadline"],"decision outside observation")
        if et is not None:check(et==dt and et<ev["exit_observed_by"]<=op["deadline"],"entry/exit clock mismatch")
        for sc in S.SCENARIOS:
            status=ev[sc+".status"] or ev["status"]
            count=totals[arm,sc];count[0][status]+=1
            if status in D.CLOSED|{"right_censored"}:
                check(et is not None and ev["entry_reference"]>ev["stop"]>0 and ev["target"]>ev["entry_reference"],"invalid executed bracket")
                if arm!="impulse_immediate":
                    check(ev["stop"]==op["stop"] and ev["target"]==op["target"],"changed structural bracket")
                    for ref in (ev["decision_reference"],ev["entry_reference"]):
                        check(S.geometry(p,ref,ev["stop"],ev["target"])[0] is None,"geometry gate bypass")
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
        a,b=pair["reclaim_all"],pair["trend_reclaim"]
        if ops[oid]["regime"]=="uptrend":
            check(all(a[k]==b[k] for k in a if k!="arm"),"regime gate changed a qualified event")
        else:
            check(b["status"]=="regime_ineligible" and b["entry_t"] is None,"unqualified event executed")
    for arm in S.ARMS:
        for sc in S.SCENARIOS:
            count,marked,closed,filled=totals[arm,sc]
            m=r["summary"]["arms"][arm]["scenarios"][sc]
            check(m["status_counts"]==dict(count) and m["filled"]==filled and m["n"]==len(ops)
                  and close(m["closed_sum_net_r"],closed)
                  and (close(m["opportunity_mean_marked_net_r"],marked/len(ops)) if ops else m["opportunity_mean_marked_net_r"] is None),"summary mismatch")
    for name,v in r["summary"]["paired"].items():
        scope,comp,sc=name.split("/");a,b=comp.split("_minus_")
        g=[pair for oid,pair in pairs.items() if scope=="all" or ops[oid]["regime"]=="uptrend"]
        diffs=[(pair[a][sc+".net_r"] or 0)-(pair[b][sc+".net_r"] or 0) for pair in g]
        check(v["n"]==len(diffs) and (close(v["mean"],sum(diffs)/len(diffs)) if diffs else v["mean"] is None),"paired mean mismatch")

def fmt(v):return "n/a" if v is None else f"{v:+.4f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"
def summary_md(r):
    out=["# Phase 19D.4.1 — Trend Long development study","",
         f"Status: **{r['benchmark_status']}**. This is not strategy admission or validation.","",
         "## Source audit","",json.dumps(r["audit"]["counts"],sort_keys=True),"",
         f"Elapsed: {r['runtime']['elapsed_seconds']:.1f}s; peak RSS: {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(out+["Data gate blocked replay. Inspect audit.json; do not relax it to manufacture results."])
    su=r["summary"]
    out+=["## All formation opportunities (2025 development)","",
          f"Formations: {r['counts']['opportunities']:,}. Arms: {r['counts']['events']:,}.",
          "No-fill=0; censored positions use hypothetical marks, not realized exits.","",
          "| Arm | Filled | Closed | Censored | Fill % | Base R/op | Stress R/op | Frictionless R/op | Closed base R/trade |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for arm,g in su["arms"].items():
        b=g["scenarios"]["base"];st=g["scenarios"]["stress"];fr=g["scenarios"]["frictionless"]
        out.append(f"| {arm} | {b['filled']} | {b['closed']} | {b['censored']} | {pct(b['fill_rate'])} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(st['opportunity_mean_marked_net_r'])} | {fmt(fr['opportunity_mean_marked_net_r'])} | {fmt(b['closed_mean_net_r'])} |")
    out+=["","## Prior-uptrend subset (pre-entry, same opportunity set)","",
          "| Arm | Opportunities | Filled | Base R/op | Stress R/op | Closed base R/trade |","|---|---:|---:|---:|---:|---:|"]
    for arm,g in su["arms"].items():
        b=g["qualified_subset"]["base"];st=g["qualified_subset"]["stress"]
        out.append(f"| {arm} | {b['n']} | {b['filled']} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(st['opportunity_mean_marked_net_r'])} | {fmt(b['closed_mean_net_r'])} |")
    out+=["","## Primary arm by quarter","","| Quarter | Opportunities | Closed | Base R/op | Stress R/op |","|---|---:|---:|---:|---:|"]
    for q,g in su["arms"]["trend_reclaim"]["quarter"].items():
        b=g["base"]
        out.append(f"| {q} | {b['n']} | {b['closed']} | {fmt(b['opportunity_mean_marked_net_r'])} | {fmt(g['stress']['opportunity_mean_marked_net_r'])} |")
    out+=["","## Matched differences, base costs","","Weekly bootstrap intervals are descriptive, not significance tests.","",
          "| Scope/comparison | N | Mean R/op difference | 2.5% | 97.5% |","|---|---:|---:|---:|---:|"]
    for name,v in su["paired"].items():
        if name.endswith("/base"):out.append(f"| {name.removesuffix('/base')} | {v['n']} | {fmt(v['mean'])} | {fmt(v['p025'])} | {fmt(v['p975'])} |")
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
    for key in ("opportunities","events","summary"):
        if key in r:entries[key+".json"]=json.dumps(r.pop(key),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head
    r["verification"]="passed_local_report_reconciliation"
    r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,temp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d41-report-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(temp) as z:check(z.testzip() is None,"ZIP check failed")
        os.link(temp,dest) # no clobber if another process created dest
    finally:
        os.unlink(temp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
