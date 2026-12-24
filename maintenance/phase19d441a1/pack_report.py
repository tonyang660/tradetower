"""Host re-derives every output from raw 4h panel; no DB calls."""
import argparse,hashlib,json,math,pathlib,os,tempfile,zipfile
import study as S
DIR=pathlib.Path(__file__).resolve().parent
NAMES=("frozen_macro.py","baseline_a.py","study.py")
KEYS=("raw_4h","states","daily","summary","forecasts")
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
    req(r["source_hashes"]=={n:sha((DIR/n).read_bytes()) for n in NAMES},"source hashes")
    req(all(r["source_hashes"][n]==v for n,v in p["frozen_source_hashes"].items()),"ancestor source")
    runtime=r["runtime"]
    if runtime["provenance"]=="staging_native_read":
        req(runtime["read_only_session_verified"] is True,"read-only")
    elif runtime["provenance"]=="offline_predecessor_archive":
        req(runtime["read_only_session_verified"] is False and len(runtime["source_archive_sha256"])==64,"offline provenance")
    else:raise ValueError("unrecognized provenance")
    if not r["ok"]:
        req(not any(k in r for k in KEYS),"blocked results leaked")
        ref=p["ancestor"]["reference_macro"]
        if r["benchmark_status"]=="blocked_reference_data_changed":
            req(r["reference_changes"]==[s for s in ref if r["integrity"].get(s)!=ref[s]] and bool(r["reference_changes"]),"missing data diff")
        elif r["benchmark_status"]=="blocked_legacy_replay_mismatch":
            req(r["integrity"]==ref and any(p["ancestor"]["legacy_d2_reference"][k]!=v for k,v in r["legacy_parity"].items()),"missing legacy diff")
        else:raise ValueError("unknown blocked status")
        return
    full=S.derive(p,r["raw_4h"])
    req(full["ok"] and full["benchmark_status"]==r["benchmark_status"],"reconstruction status")
    for k in (*KEYS,"integrity","legacy_parity","limitations","reference_changes"):
        req(equivalent(full[k],r[k]),"independent replay mismatch "+k)
    for h,targets in r["forecasts"].items():
        for k,rows in targets.items():
            for x in rows:
                if k.endswith("_continuous"):req(x["latest_training_end"]<=x["t"],"continuous lookahead")
    # Adversarial-independent maturity/coverage check for all target forecasts.
    for h,targets in r["forecasts"].items():
        for k,rows in targets.items():
            for x in rows:
                n=sum(v["t"]<x["t"] and v["t"]+int(h)*3600<=x["t"] for v in r["daily"])
                req(n==x["training_n"],"matured sample count")
    req(all(len(v["direction"])==262 for v in r["forecasts"].values()),"evaluation coverage")

def f(x):return "n/a" if x is None else f"{x:+.5f}"
def ci(q):return f"[{f(q['p025'])}, {f(q['p975'])}]"
def summary_md(r):
    x=["# TradeTower 19D.4.4.1A.1 — Macro horizon follow-up","",
       f"Status: **{r['benchmark_status']}**. Development only, not a validated strategy.","",
       f"Provenance: **{r['runtime']['provenance']}**. Replay elapsed: {r['runtime']['elapsed_seconds']:.2f}s; peak RSS {r['runtime']['peak_rss_mib']:.1f} MiB.",""]
    if not r["ok"]:return "\n".join(x+["Blocked — no outcomes emitted.",str(r.get("reference_changes") or r.get("legacy_parity"))])+"\n"
    s=r["summary"]
    x+=["Exact native OHLC and predecessor/D2 parity verified. "+json.dumps(s["counts"],sort_keys=True),"",
       "Primary contrasts 24h and 168h, sensitivities 12h, 72h, 336h; identical date cohort. No horizon ranking for deployment.","",
       "## Direction probability gains (scaled target; fixed target sensitivity in JSON)","",
       "Brier gain vs expanding unconditional: positive better. 28-day block interval descriptive.","",
       "| Horizon h | Model | N | Brier gain | 28d interval | Log-loss gain |","|---:|---|---:|---:|---|---:|"]
    for h,v in s["horizons"].items():
        for m,d in v["direction"]["models"].items():x.append(f"| {h} | {m} | {v['direction']['n']} | {f(d['brier_gain']['mean'])} | {ci(d['brier_gain_28d'])} | {f(d['logloss_gain']['mean'])} |")
    x+=["","## Directional hypothetical terminal price marks (Q2-Q4 only; overlapping)","",
       "Base = gross minus 0.18%; stress = gross minus 0.24% and assumed adverse 0.05% per started 8h; no actual fills or funding. Four-hour close path adverse p90 is not portfolio drawdown.",
       "| Horizon h | Model | Calls | Gross % per call | Base % | 28d base interval | Stress+carry % | Adverse p90 % |","|---:|---|---:|---:|---:|---|---:|---:|"]
    for h,v in s["horizons"].items():
        for m,d in v["marks_evaluation"].items():x.append(f"| {h} | {m} | {d['directional_n']} | {f(d['gross']['mean'])} | {f(d['base_mark']['mean'])} | {ci(d['base_mark'])} | {f(d['stress_carry_mark']['mean'])} | {f(d['adverse_p90'])} |")
    x+=["","## Volatility probability gain — shared reference versus frozen Q1 tertiles","",
       "| Hours | Relative Brier gain | Independent Brier gain | Independent 28d interval | Fixed low/high RMS % |","|---:|---:|---:|---|---|"]
    for h,v in s["horizons"].items():
        a=v["vol_relative"]["models"]["vol24"];b=v["vol_independent"]["models"]["vol24"];t=v["vol_frozen_tertiles"]
        x.append(f"| {h} | {f(a['brier_gain']['mean'])} | {f(b['brier_gain']['mean'])} | {ci(b['brier_gain_28d'])} | {f(t['low'])} / {f(t['high'])} |")
    x+=["","## Continuous forecast accuracy (MAE; lower better)","","| Hours | Target | Model | MAE | RMSE | Gain vs comparator | 28d gain interval | Gain vs expanding mean |","|---:|---|---|---:|---:|---:|---|---:|"]
    for h,v in s["horizons"].items():
        for k in ("vol_continuous","direction_continuous"):
            for m,d in v[k]["models"].items():x.append(f"| {h} | {k} | {m} | {f(d['mae'])} | {f(d['rmse'])} | {f(d['mae_gain_28d']['mean'])} | {ci(d['mae_gain_28d'])} | {f(d['mae_gain_vs_expanding_28d']['mean'])} |")
    x+=["","## Shock (24h primary; 12/72h sensitivities)","","| Hours | Model | Brier gain | 28d interval |","|---:|---|---:|---|"]
    for h,v in s["horizons"].items():
        if "shock" not in v:continue
        for m,d in v["shock"]["models"].items():x.append(f"| {h} | {m} | {f(d['brier_gain']['mean'])} | {ci(d['brier_gain_28d'])} |")
    x+=["","Full conditional stress statistics, calibration bins, quarter gains, state episodes, raw outcomes and predictions in JSON.","","## Limitations",""]+["- "+v for v in r["limitations"]]
    return "\n".join(x)+"\n"

def main():
    ap=argparse.ArgumentParser();ap.add_argument("input");ap.add_argument("output");ap.add_argument("--git-head",required=True);args=ap.parse_args()
    dest=pathlib.Path(args.output);req(not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),"new output required")
    r=json.loads(pathlib.Path(args.input).read_bytes());verify(r)
    entries={"summary.md":summary_md(r),"protocol.json":(DIR/"protocol.json").read_text()}
    for k in KEYS:
        if k in r:entries[k+".json"]=json.dumps(r.pop(k),separators=(",",":"),allow_nan=False)
    r.update(git_head=args.git_head,verification="passed_independent_native_reconstruction_and_forecast_replay",member_sha256={k:sha(v.encode()) for k,v in entries.items()})
    entries["manifest.json"]=json.dumps(r,indent=2,allow_nan=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".phase19d441a1-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        with zipfile.ZipFile(tmp) as z:req(z.testzip() is None,"ZIP CRC")
        os.link(tmp,dest)
    finally:os.unlink(tmp)
    print(f"{r['benchmark_status']}: verified {dest} ({dest.stat().st_size:,} bytes)")
if __name__=="__main__":main()
