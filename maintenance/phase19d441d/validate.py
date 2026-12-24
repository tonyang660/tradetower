"""Offline replay; staging export and research scoring are deliberately separate."""
import argparse,hashlib,json,math,os,pathlib,random,statistics,tempfile,zipfile
from datetime import datetime,timezone
from collections import defaultdict
from ridge import Ridge
DIR=pathlib.Path(__file__).resolve().parent
P=json.loads((DIR/"protocol.json").read_bytes())
H=3600;DAY=86400
MODELS=("mean","fast24","slow6d","blend","ridge")
def req(c,m):
    if not c:raise ValueError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,separators=(",",":"),allow_nan=False).encode()
def digest(v):return sha(enc(v))
def epoch(s):return int(datetime.fromisoformat(s).timestamp())
def iso(t):return datetime.fromtimestamp(t,timezone.utc).isoformat()
def q(v,x):
    v=sorted(v);k=(len(v)-1)*x;i=int(k);return v[i]+(v[math.ceil(k)]-v[i])*(k-i)
def code_hashes():
    return {n:sha((DIR/n).read_bytes()) for n in ("capture.py","validate.py","ridge.py","run_staging.sh")}
def good(v):return all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in v)
def readzip(path,source=None):
    if source: req(sha(pathlib.Path(path).read_bytes())==P["source_archive_sha256"][source],"ancestor archive hash "+source)
    with zipfile.ZipFile(path) as z:
        req(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),"archive integrity")
        m=json.loads(z.read("manifest.json"))
        req(m["ok"] is True,"archive status")
        keys=m["member_sha256"];req(set(z.namelist())==set(keys)|{"manifest.json"},"member set")
        for name,v in keys.items():req(sha(z.read(name))==v,"member SHA "+name)
        return m,{name:json.loads(z.read(name)) for name in keys if name.endswith(".json")}
def writezip(path,entries,manifest):
    path=pathlib.Path(path);req(not path.exists() and not path.is_symlink() and path.parent.is_dir(),"new output required")
    m=dict(manifest,ok=True,member_sha256={k:sha(v) for k,v in entries.items()});entries["manifest.json"]=enc(m)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".phase19d441d-",suffix=".zip");os.close(fd)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for k,v in entries.items():z.writestr(k,v)
        readzip(tmp)
        os.link(tmp,path)
    finally:os.unlink(tmp)
    print(f"Verified {path} ({path.stat().st_size:,} bytes)")
def verify_capture(r):
    req(r["ok"] is True and r["protocol"]==P,"capture protocol")
    rt=r["runtime"];req(rt["read_only_session_verified"] is True and rt["adapter_sha256"]==P["adapter_sha256"] and rt["adapter_version"]==P["adapter_version"],"capture provenance")
    req(set(r["windows"])=={w["id"] for w in P["windows"]},"window coverage")
    for w in P["windows"]:
        src=r["windows"][w["id"]];req(set(src)==set(w["symbols"]),"symbol coverage")
        n=(epoch(w["end"])-epoch(w["first_open"]))//H
        for s,d in src.items():
            v=d["hourly"];a=d["native_4h"]
            req(len(v)==n and len(a)==n//4 and d["native_15m_rows"]==n*4 and d["checks"]==n//4 and good(v) and good(a),"close coverage "+s)
            req(digest(v)==d["hourly_sha256"] and digest(a)==d["native_4h_sha256"],"close hashes")
            dif=max(abs(x-y)/y for x,y in zip(v[3::4],a))
            req(dif<=1e-9 and math.isclose(dif,d["max_relative_close_difference"],abs_tol=1e-15),"native 4h crosscheck")
def observations(w,prices):
    a,end,first=map(epoch,(w["first_open"],w["end"],w["first_anchor"]))
    times=list(range(first,end-max(P["horizons"])*H+1,DAY));req(first%DAY==0 and times,"observation clock")
    ret={}
    for s in w["symbols"]:
        v=prices[s];req(len(v)==(end-a)//H and good(v),"hourly coverage "+s)
        logs=[100*math.log(x) for x in v];prefix=[0.]
        for x,y in zip(logs,logs[1:]):prefix.append(prefix[-1]+(y-x)**2)
        def rms(i,j):
            req(0<=i<j<len(v),"RMS coverage")
            return math.log(max(P["rms_floor_pct"],math.sqrt(max(0.,prefix[j]-prefix[i])/(j-i))))
        rows=[]
        for t in times:
            i=(t-a)//H-1
            req(a+(i+1)*H==t,"hourly close alignment")
            rows.append([t,rms(i-24,i),rms(i-168,i-24),{str(h):rms(i,i+h) for h in P["horizons"]}])
        ret[s]=rows
    return ret
def forecast(w,obs,h,development=None):
    hs=str(h);cut=epoch(w["evaluation_start"]);frozen=w["fit"]=="frozen_2025";result={}
    for s,rows in obs.items():
        tr=Ridge(2);j=0
        history=development[s] if frozen else rows
        if frozen:
            # Fixed fit: all C development anchors with labels mature before Q2.
            while j<len(history) and history[j][0]+h*H<=epoch(P["development"]["end"]):
                old=history[j];tr.add(old[1:3],old[3][hs]);j+=1
        out=[]
        for i,r in enumerate(rows):
            t,fast,slow,ys=r
            if not frozen:
                while j<i and history[j][0]+h*H<=t:
                    old=history[j];tr.add(old[1:3],old[3][hs]);j+=1
            if t<cut:continue
            expected=sum(x[0]+h*H<=(epoch(P["development"]["end"]) if frozen else t) for x in history)
            req(j==tr.n==expected and j>=P["training_min"] and history[j-1][0]+h*H<=t,"matured training")
            y=ys[hs];pr=[tr.sy/j,fast,slow,(fast+slow)/2,tr.predict([fast,slow],[0,1],P["ridge_penalty"])]
            req(all(math.isfinite(x) for x in [y,*pr]),"invalid forecast")
            out.append([t,j,history[j-1][0]+h*H,y,*pr])
        result[s]=out
    return result
def metrics(w,f):
    cut=epoch(w["evaluation_start"]);rows=[(s,r) for s,v in f.items() for r in v]
    n=len(rows);req(n>0,"no forecast")
    sets={m:[] for m in MODELS}
    for s,r in rows:
        for m,yhat in zip(MODELS,r[4:]):sets[m].append(abs(yhat-r[3]))
    models={m:dict(mae=statistics.fmean(v),rmse=math.sqrt(statistics.fmean(x*x for x in v))) for m,v in sets.items()}
    def paired(ref,model):
        groups=defaultdict(list);symbols=defaultdict(list);quarters=defaultdict(list)
        gains=[x-y for x,y in zip(sets[ref],sets[model])]
        for (s,r),g in zip(rows,gains):
            t=r[0];dt=datetime.fromtimestamp(t,timezone.utc);groups[(t-cut)//(P["block_days"]*DAY)].append(g);symbols[s].append(g);quarters[f"{dt.year}-Q{(dt.month-1)//3+1}"].append(g)
        blocks=[(len(v),math.fsum(v)) for _,v in sorted(groups.items())];rng=random.Random(P["seed"]);draw=[]
        for _ in range(P["draws"]):
            z=rng.choices(blocks,k=len(blocks));draw.append(math.fsum(x[1] for x in z)/sum(x[0] for x in z))
        return dict(gain=statistics.fmean(gains),p025=q(draw,.025),p975=q(draw,.975),blocks=len(blocks),
            symbols={s:dict(n=len(v),gain=statistics.fmean(v)) for s,v in sorted(symbols.items())},
            quarters={s:dict(n=len(v),gain=statistics.fmean(v)) for s,v in sorted(quarters.items())})
    return dict(n=n,dates=len({r[0] for _,r in rows}),symbols=len(f),models=models,paired_gain={f"{a}_vs_{b}":paired(a,b) for a,b in (("mean","blend"),("mean","ridge"),("fast24","ridge"),("slow6d","ridge"),("blend","ridge"))})
def development(b,c):
    bm,bx=readzip(b,"b");cm,cx=readzip(c,"c")
    req(cm["source_hashes"]["study.py"]==P["source_study_sha256"],"C model identity")
    w=P["development"];g=bx["close_grid.json"];req(g["first_open"]==epoch(w["first_open"]) and g["step"]==900,"development close timestamps")
    req(bm["version"]=="phase19d441b_local_regime_v1" and cm["version"]=="phase19d441c_joint_context_v1","ancestor schema")
    prices={}
    for s in w["symbols"]:
        v=g["by_symbol"][s];req(digest(v)==g["close_grid_sha256"][s],"development close fingerprint")
        prices[s]=v[3::4]
    obs=observations(w,prices)
    aligned=cx["aligned.json"]["by_symbol"];ref=cx["forecasts.json"]["horizons"]
    same=lambda a,b: math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)
    summary={};pred={}
    for s,rows in obs.items():
        req(len(rows)==len(aligned[s]),"reference anchor count")
        for r,a in zip(rows,aligned[s]):
            req(r[0]==a[0] and same(r[1],a[1]) and same(r[2],a[2]) and all(same(r[3][str(h)],a[15][str(h)][3]) for h in P["horizons"]),"C observation parity")
    for h in P["horizons"]:
        hs=str(h);f=forecast(w,obs,h);pred[hs]=f
        for s,rows in f.items():
            original=ref[hs]["continuous"]["volatility"][s];req(len(rows)==len(original),"C forecast count")
            for r,v in zip(rows,original):
                expect=[*r[:5],r[7],r[8]]
                req(expect[:3]==v[:3] and all(same(x,y) for x,y in zip(expect[3:],v[3:7])),"C mean/blend/ridge parity")
        summary[hs]=dict(all18=metrics(w,f),common8=metrics(w,{s:f[s] for s in P["common_cohort"]}))
    return obs,summary,pred
def main():
    a=argparse.ArgumentParser();sub=a.add_subparsers(dest="cmd",required=True)
    pk=sub.add_parser("pack");pk.add_argument("capture");pk.add_argument("out");pk.add_argument("--git-head",required=True)
    for command in ("preflight","score"):
        s=sub.add_parser(command);s.add_argument("--b",required=True);s.add_argument("--c",required=True);s.add_argument("--out",required=True)
        if command=="score":s.add_argument("--data",required=True)
    args=a.parse_args()
    if args.cmd=="pack":
        r=json.loads(pathlib.Path(args.capture).read_bytes());verify_capture(r)
        writezip(args.out,{"capture.json":enc(r),"protocol.json":enc(P)},dict(version=P["schema"],kind="staging_data_only",git_head=args.git_head,source_hashes=code_hashes(),runtime=r["runtime"]))
        return
    obs,summary,preds=development(args.b,args.c)
    print("Verified exact 2025 C observation and mean/blend/ridge forecast parity for all 5 horizons, all 18 symbols.")
    result={"2025":summary};f={"2025":preds};provenance={"development":"verified exact B/C archives","new_data_scored":False}
    if args.cmd=="score":
        m,x=readzip(args.data);req(m["version"]==P["schema"] and m["kind"]=="staging_data_only" and x["protocol.json"]==P and m["source_hashes"]==code_hashes(),"export version/source mismatch")
        r=x["capture.json"];verify_capture(r);provenance.update(new_data_scored=True,data_sha256=sha(pathlib.Path(args.data).read_bytes()),git_head=m["git_head"])
        for w in P["windows"]:
            rows=observations(w,{s:d["hourly"] for s,d in r["windows"][w["id"]].items()})
            byh={};sums={}
            for h in P["horizons"]:
                hs=str(h);fo=forecast(w,rows,h,obs);byh[hs]=fo
                sums[hs]=dict(all=metrics(w,fo),common8=metrics(w,{s:fo[s] for s in P["common_cohort"]}))
            result[w["id"]]=sums;f[w["id"]]=byh
            print("Scored",w["id"],w["role"])
    status="transfer_scored_not_final_holdout" if provenance["new_data_scored"] else "development_parity_only_no_new_validation"
    writezip(args.out,{"protocol.json":enc(P),"summary.json":enc(result),"forecasts.json":enc(f)},dict(version=P["schema"],kind=status,source_hashes=code_hashes(),provenance=provenance))
if __name__=="__main__":main()
