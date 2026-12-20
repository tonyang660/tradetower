"""Fail closed on schema/ledger/count discrepancies; compact JSON in ZIP."""
import argparse,collections,hashlib,json,math,os,pathlib,statistics,tempfile,zipfile
D=pathlib.Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def fmt(v,n=3):return "—" if v is None else f"{v:+.{n}f}"
def pct(v):return "—" if v is None else f"{100*v:.1f}%"
def verify(r):
    p=json.loads((D/"protocol.json").read_bytes())
    require(r["ok"] is True and r["version"]=="phase19d40_event_contract_v1" and r["protocol"]==p,
            "unexpected result/protocol")
    require(r["source_hashes"]=={n:sha((D/n).read_bytes()) for n in ("event_engine.py","study.py","frozen_local.py","frozen_macro.py")},
            "reported source hashes mismatch")
    require(r["runtime"]["read_only_session_verified"] is True,"read-only session not verified")
    expected={"anchor_times":357,"symbol_time_anchors":6426,"side_opportunities":12852,"event_rows":38556,
              "macro_states":540,"cross_15m_ohlc":18*(90*96+33),"cross_4h_closes":18*(90*6+1)}
    require(r["counts"]==expected,f"unexpected coverage {r['counts']}")
    cols=r["detail"]["columns"];rows=r["detail"]["rows"]
    require(len(rows)==expected["event_rows"] and len(cols)==len(set(cols)),"detail shape mismatch")
    ids=set();groups=collections.defaultdict(list);pairs=collections.defaultdict(set)
    for raw in rows:
        require(len(raw)==len(cols),"detail row width mismatch")
        x=dict(zip(cols,raw));eid=x["event_id"]
        require(eid not in ids,"duplicate event id");ids.add(eid)
        require(x["side"] in ("long","short") and x["arm"] in ("immediate","random_delay","breakout_control"),"invalid arm")
        require(x["deadline"]-x["setup_t"]==86400 and x["macro_asof"]<=x["setup_t"] and x["setup_t"]-x["macro_asof"]<14400,"asof/deadline mismatch")
        t=x["entry_t"];s=x["setup_t"];d=x["deadline"]
        if t is not None:
            require(s<=t<d and (t-s)%300==0 and t-s<=3600,"entry time invalid")
            require(x["exit_observed_by"] is None or t<x["exit_observed_by"]<=d,"exit time invalid")
        if x["arm"]=="immediate":require(t==s,"immediate clock")
        if x["arm"]=="random_delay":require(t==s+300*x["random_delay_bars"],"random clock")
        if x["arm"]=="breakout_control":require(t==x["trigger_t"] and (t is None or t>s),"trigger clock")
        for sc in ("base","stress","frictionless"):
            net=x[sc+".net_r"]
            if net is not None:
                require(all(math.isfinite(x[sc+"."+k]) for k in ("net_r","gross_r","slip_r","fee_r")),"nonfinite ledger")
                require(math.isclose(net,x[sc+".gross_r"]-x[sc+".slip_r"]-x[sc+".fee_r"],rel_tol=1e-9,abs_tol=1e-9),"ledger mismatch")
                require(x[sc+".slip_r"]>=0 and x[sc+".fee_r"]>=0,"negative costs")
                require(x[sc+".status"] in ("stop","stop_gap","target","target_gap","right_censored"),"invalid ledger status")
        pairs[x["opportunity_id"]].add(x["arm"]);groups[x["side"],x["arm"]].append(x)
    require(len(pairs)==expected["side_opportunities"] and all(len(a)==3 for a in pairs.values()),"arm pairing mismatch")
    for (side,arm),g in groups.items():
        require(len(g)==expected["symbol_time_anchors"],"arm size")
        for sc in ("base","stress","frictionless"):
            v=r["groups"][side][arm]["scenarios"][sc]
            vals=[x[sc+".net_r"] if x[sc+".net_r"] is not None else 0. for x in g]
            counts=collections.Counter(x[sc+".status"] or x["status"] for x in g)
            require(v["n"]==len(g) and v["status_counts"]==dict(counts),"summary counts mismatch")
            require(math.isclose(statistics.fmean(vals),v["opportunity_mean_marked_net_r"],rel_tol=1e-10,abs_tol=1e-10),"summary mean mismatch")
    return p

def summary(r):
    lines=["# Phase 19D.4.0 — event harness contract benchmark","",
           "Q1 2025, DEVELOPMENT ONLY. All arms are controls; no strategy or portfolio admission.",
           "24h observation boundary; censored positions carry hypothetical liquidation marks, not realized exits.",
           "R is nominal reference-entry to planned stop risk before costs. Next-open market-style fills.",
           "",f"Coverage: {r['counts']}", "",
           "## Base cost (6 bps fee + 3 bps adverse slip per side)",
           "| Side | Arm | N | Filled | Closed | Censored | Ambiguous | Closed mean R | Filled marked mean R | All-opportunity marked mean R |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for s,arms in r["groups"].items():
        for a,g in arms.items():
            v=g["scenarios"]["base"]
            lines.append(f"| {s} | {a} | {v['n']} | {v['filled']} ({pct(v['fill_rate'])}) | {v['closed']} | {v['censored']} | {v['ambiguous']} | {fmt(v['closed_mean_net_r'])} | {fmt(v['filled_mean_marked_net_r'])} | {fmt(v['opportunity_mean_marked_net_r'])} |")
    lines+=["","## Cost sensitivity (all opportunities, censored hypothetical marks, no-fill zero)",
            "| Side | Arm | Frictionless R | Base R | Stress R | Gross 6h peer increment pp (base filled) |",
            "|---|---|---:|---:|---:|---:|"]
    for s,arms in r["groups"].items():
        for a,g in arms.items():
            v=g["scenarios"]
            lines.append(f"| {s} | {a} | {fmt(v['frictionless']['opportunity_mean_marked_net_r'])} | {fmt(v['base']['opportunity_mean_marked_net_r'])} | {fmt(v['stress']['opportunity_mean_marked_net_r'])} | {fmt(v['base']['mean_peer_6h_increment_pp'])} |")
    lines+=["","## Paired timing comparison (all opportunities, base)"]
    for s,g in r["paired"].items():
        for k in ("breakout_minus_immediate","breakout_minus_random_delay"):
            v=g[k]
            lines.append(f"- {s} {k}: {fmt(v['mean'])} R, calendar-week resampled range [{fmt(v['p025'])}, {fmt(v['p975'])}], {g['weeks']} weeks.")
    lines+=["","## Limitations"]+["- "+v for v in r["limitations"]]
    lines+=["",f"Runtime: {r['runtime']}",""]
    return "\n".join(lines).encode()

def main():
    a=argparse.ArgumentParser();a.add_argument("report");a.add_argument("out");a.add_argument("--git-head",required=True)
    args=a.parse_args();target=pathlib.Path(args.out)
    require(not target.exists() and not target.is_symlink(),"output already exists")
    raw=pathlib.Path(args.report).read_bytes();r=json.loads(raw);verify(r);s=summary(r)
    files={"report.json":raw,"summary.md":s}
    names=[l.split(None,1)[1].strip() for l in (D/"SHA256SUMS").read_text().splitlines() if l]
    manifest=dict(version="phase19d40_results_v1",status="complete",git_head=args.git_head,
                  protocol_hash=sha((D/"protocol.json").read_bytes()),
                  package_files={p:sha((D/p).read_bytes()) for p in names},
                  files=[dict(path=k,bytes=len(v),sha256=sha(v)) for k,v in files.items()])
    files["manifest.json"]=json.dumps(manifest,indent=2).encode()
    fd,temp=tempfile.mkstemp(dir=target.parent,prefix=".phase19d40_zip_");os.close(fd)
    try:
        with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in files.items():z.writestr(k,v)
        with zipfile.ZipFile(temp) as z:require(z.testzip() is None,"compressed output error")
        os.link(temp,target) # atomic, non-overwriting publication in same dir
    finally:os.unlink(temp)
    print(s.decode())
    print(f"Complete: {target} ({target.stat().st_size:,} bytes)")
if __name__=="__main__":main()
