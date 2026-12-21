"""Host independently reconstructs native fingerprints, causal features, forecasts and summary."""
import argparse,hashlib,json,math,pathlib,os,tempfile,zipfile
import study as S
DIR=pathlib.Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def req(c,m):S.M.require(c,m)
def equivalent(a,b):
    if isinstance(a,dict):return isinstance(b,dict) and a.keys()==b.keys() and all(equivalent(v,b[k]) for k,v in a.items())
    if isinstance(a,list):return isinstance(b,list) and len(a)==len(b) and all(equivalent(x,y) for x,y in zip(a,b))
    if type(a)==float:return type(b) in (float,int) and math.isclose(a,b,abs_tol=1e-10,rel_tol=1e-10)
    return type(a)==type(b) and a==b

def verify(r):
    p=json.loads((DIR/"protocol.json").read_bytes());S.require(p)
    req(r["version"]==S.VERSION and r["protocol"]==p,"protocol")
    req(r["source_hashes"]=={n:sha((DIR/n).read_bytes()) for n in ("frozen_macro.py","study.py")},"source hash")
    req(all(r["source_hashes"][n]==v for n,v in p["frozen_source_hashes"].items()),"frozen source")
    req(r["runtime"]["read_only_session_verified"] is True,"read-only")
    keys=("raw_4h","states","daily","summary","forecasts")
    if not r["ok"]:
        req(not any(k in r for k in keys),"blocked results leaked")
        if r["benchmark_status"]=="blocked_reference_data_changed":
            req(r["reference_changes"]==[s for s in p["symbols"] if r["integrity"].get(s)!=p["reference_macro"][s]] and bool(r["reference_changes"]),"missing data difference")
        elif r["benchmark_status"]=="blocked_legacy_replay_mismatch":
            req(r["integrity"]==p["reference_macro"] and any(p["legacy_d2_reference"][k]!=v for k,v in r["legacy_parity"].items()),"missing legacy difference")
        else:raise ValueError("unknown blocked status")
        return
    req(r["benchmark_status"]=="provisional_development_review","status")
    prices,info=S.reconstruct(p,r["raw_4h"])
    req(info==r["integrity"]==p["reference_macro"],"native reference fingerprint mismatch")
    full,rows=S.observations(p,prices)
    req(len(full)==(S.M.epoch(p["end"])-S.M.epoch(p["start"]))//S.STEP,"4h coverage")
    parity=S.legacy_fingerprint(p,full,rows)
    req(parity==r["legacy_parity"] and all(p["legacy_d2_reference"][k]==v for k,v in parity.items()),"legacy parity")
    req(equivalent(full,r["states"]) and equivalent(rows,r["daily"]),"causal feature or outcome replay mismatch")
    summary,forecasts=S.summarize(p,full,rows)
    req(equivalent(summary,r["summary"]) and equivalent(forecasts,r["forecasts"]),"forecast/summary replay mismatch")

def fmt(v):return "n/a" if v is None else f"{v:+.5f}"
def pct(v):return "n/a" if v is None else f"{v:.1%}"
def summary_md(r):
    x=["# TradeTower 19D.4.4.1A — Macro context foundation","",f"Status: **{r['benchmark_status']}**. Reused 2025 development, not a strategy or holdout.","",
       f"Replay elapsed: {r['runtime']['elapsed_seconds']:.2f}s; peak RSS {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:
        return "\n".join(x+["Blocked: no outcome or forecast results emitted.",str(r.get("reference_changes") or r.get("legacy_parity"))])+"\n"
    s=r["summary"];p=r["protocol"]
    x+=["## Coverage and reference parity","",json.dumps(s["counts"],sort_keys=True),"","Exact native 4h OHLC and D2 legacy state/outcome fingerprints matched. Prior 5m/native audit inherited; 27 OHL discrepancies remain provisional.","",
      "## Primary 24h direction diagnostics (all development dates)","",
      "| Model | Directional N | Gross signed mean % (all dates) | 95% week interval | Direction hit | Strict broad precision | Conditional confirmed direction accuracy |",
      "|---|---:|---:|---|---:|---:|---:|"]
    z=s["horizons"]["24"]
    for m,d in z["direction"]["scores"].items():
        q=d["signed_pct_all"]
        x.append(f"| {m} | {d['directional_n']} | {fmt(q['mean'])} | [{fmt(q['p025'])}, {fmt(q['p975'])}] | {pct(d['sign_hit'])} | {pct(d['strict_precision'])} | {pct(d['conditional_direction_accuracy'])} |")
    x+=["","## Sequential forecasts: primary 24h","",
       "Brier gain = expanding unconditional baseline loss minus conditional model loss. Positive is better; log-loss gain similarly. Q2–Q4 are predeclared causal replay, not untouched validation. No trades or PnL.","",
       "| Target / model | N dates | Baseline Brier | Model Brier | Gain | Weekly 95% interval | Log-loss gain |",
       "|---|---:|---:|---:|---:|---|---:|"]
    for tar,models in S.MODELS.items():
        wf=z[tar]["walk_forward"]
        for m,v in wf["models"].items():
            b=v["brier_gain"];l=v["logloss_gain"]
            x.append(f"| {tar}/{m} | {wf['n']} | {fmt(wf['baseline_brier'])} | {fmt(v['brier'])} | {fmt(b['mean'])} | [{fmt(b['p025'])}, {fmt(b['p975'])}] | {fmt(l['mean'])} |")
    x+=["","## Conditional market behavior, 24h (descriptive)","",
       "| Target / model / past state | N | Future outcome counts | Mean basket return % | Mean future RMS % | Mean future cross-sectional dispersion % |",
       "|---|---:|---|---:|---:|---:|"]
    for tar in S.MODELS:
        for m,st in z[tar]["descriptive"].items():
            for k,v in st.items():
                x.append(f"| {tar}/{m}/{k} | {v['n']} | "+", ".join(f"{y}:{n}" for y,n in sorted(v["future_labels"].items()))+f" | {fmt(v['mean_alt_return_pct'])} | {fmt(v['mean_basket_rms_pct'])} | {fmt(v['mean_dispersion_pct'])} |")
    x+=["","## Continuous volatility baseline comparison","",
       "| Hours | Dates | Prior 6d log-RMS MAE | Recent 24h log-RMS MAE | Gain | 95% interval |",
       "|---|---:|---:|---:|---:|---|"]
    for h,v in s["horizons"].items():
        a=v["volatility"]["continuous_log_rms_mae"];g=a["recent_vs_prior_gain"]
        x.append(f"| {h} | {a['n']} | {fmt(a['prior6d_mae'])} | {fmt(a['recent24h_mae'])} | {fmt(g['mean'])} | [{fmt(g['p025'])}, {fmt(g['p975'])}] |")
    x+=["","## 4h state episodes (descriptive; boundary episodes truncated)","",
       "| Model / state | Observations | Episodes | Median hours | Max hours |","|---|---:|---:|---:|---:|"]
    for m,st in s["states"].items():
        for k,a in st.items():x.append(f"| {m}/{k} | {a['observations']} | {a['episodes']} | {a['median_hours']} | {a['max_hours']} |")
    x+=["","Per-quarter scores, calibration bins, full probability rows, 12h/72h sensitivities, raw inputs and exact parity are included in JSON members.","","## Limitations",""]+["- "+v for v in r["limitations"]]
    return "\n".join(x)+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True)
    args=ap.parse_args();dest=pathlib.Path(args.output);req(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"new output required")
    r=json.loads(pathlib.Path(args.input).read_bytes());verify(r)
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text()}
    for k in ("raw_4h","states","daily","summary","forecasts"):
        if k in r:entries[k+".json"]=json.dumps(r.pop(k),separators=(",",":"),allow_nan=False)
    r["git_head"]=args.git_head;r["verification"]="passed_independent_native_reconstruction_and_forecast_replay";r["member_sha256"]={k:sha(v.encode()) for k,v in entries.items()}
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d441a-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:req(z.testzip() is None,"ZIP CRC")
        os.link(tmp,dest)
    finally:os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
