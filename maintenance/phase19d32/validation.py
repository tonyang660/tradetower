#!/usr/bin/env python3
"""Frozen D3.2 classifier pass-forward; no strategy replay, writes, tuning or cache."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import bisect,hashlib,json,math,random,statistics,sys,types

VERSION="phase19d32_validation_v1"
EXPECTED={"frozen_local.py":"b3968c8a61439bdb989d29a42882b542e6d407960360bc76a6992c3817ff18e9",
          "frozen_macro.py":"53826449ebae788e38ba2cd21bd7a911c7da2d4bada6939c1cb33346f46d96f7"}
def req(ok,msg):
    if not ok:raise ValueError(msg)
def utc(t):return datetime.fromtimestamp(t,timezone.utc)
def iso(t):return utc(t).isoformat()
def ep(x):
    d=x if isinstance(x,datetime) else datetime.fromisoformat(x.replace("Z","+00:00"))
    req(d.tzinfo is not None and d.microsecond==0,"invalid timestamp")
    return int(d.timestamp())
def avg(v):return statistics.fmean(v) if v else None
def med(v):return statistics.median(v) if v else None
def ratio(a,b):return a/b if b else None
def week(t):return utc(t).isocalendar()[:2]
def sha(b):return hashlib.sha256(b).hexdigest()
def quantile(v,p):
    if not v:return None
    a=sorted(v);i=(len(a)-1)*p;lo=int(i);hi=math.ceil(i)
    return a[lo]+(a[hi]-a[lo])*(i-lo)

def load_frozen(payload):
    modules={}
    for filename,digest in EXPECTED.items():
        source=payload["sources"][filename]
        req(sha(source.encode("utf-8"))==digest,"frozen source hash differs: "+filename)
        name=filename.removesuffix(".py");module=types.ModuleType(name)
        # Never execute the archived standalone entrypoint; import pure functions.
        exec(compile(source,filename,"exec"),module.__dict__)
        modules[name]=module
    return modules["frozen_local"],modules["frozen_macro"]

def get_catalog():
    from db import get_conn
    with get_conn() as conn,conn.cursor() as cur:
        cur.execute("SHOW transaction_read_only")
        req(cur.fetchone()[0]=="on","require read-only PostgreSQL session")
        cur.execute("SELECT run_id,status,start_time,end_time FROM backtest_runs ORDER BY run_id")
        return [dict(run_id=a,status=b,start_time=c,end_time=d) for a,b,c,d in cur.fetchall()]

def catalog_check(protocol,rows):
    start=ep(protocol["start"]);end=ep(protocol["end"])
    prior=set(protocol["prior_catalog_run_ids"]);ambiguous=[];overlap=[]
    def convert(x):
        if x is None:return None
        d=x if isinstance(x,datetime) else datetime.fromisoformat(x.replace("Z","+00:00"))
        return int((d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)).timestamp())
    for x in rows:
        a,b=convert(x["start_time"]),convert(x["end_time"])
        if a is not None and b is not None and b>a:
            if a<end and b>start:overlap.append(x["run_id"])
        else:
            # Unknown prior intervals are not inferred to be unseen. New
            # ambiguities whose start is in the proposed window block the run.
            if a is None or a<end:
                ambiguous.append({"run_id":x["run_id"],"new_since_inventory":x["run_id"] not in prior,"start":iso(a) if a is not None else None,"end":iso(b) if b is not None else None})
                if a is not None and start<=a<end:overlap.append(x["run_id"])
    req(not overlap,f"catalog now contains overlapping/ambiguous in-window requested runs: {overlap}; stop and review provenance")
    return {"catalog_rows":len(rows),"overlapping_run_ids":overlap,"ambiguous_intervals_before_window_end":ambiguous,
            "known_limitation":"Deleted/external runs and unknown end intervals cannot be ruled out; operator reports no recollection, not proof pristine."}

def geometry_cell(row,protocol):
    if row["state"]=="unavailable" or not row["width_ok"] or row["edge"] not in ("lower","upper"):return None
    w=row["high"]-row["low"];req(w>0,"eligible range width nonpositive")
    frac=(row["close"]-row["low"])/w if row["edge"]=="lower" else (row["high"]-row["close"])/w
    req(-1e-10<=frac<=.2+1e-10,"eligible edge distance outside expected outer 20%")
    frac=min(.2,max(0.,frac));width=row["range_width_atr"]
    req(width>=3-1e-10,"range width below frozen floor")
    loc=min(3,bisect.bisect_right(protocol["geometry"]["location_edges"],frac)-1)
    wb=bisect.bisect_right(protocol["geometry"]["width_atr_edges"][1:-1],width)
    return frac,f"L{loc}_W{wb}"

def geometry_groups(rows,h,protocol):
    cells=defaultdict(lambda:{"range":[],"other":[]})
    for r in rows:
        if r["geometry_cell"] is None:continue
        e=r["edge"];cell=r["geometry_cell"]
        cells[(e,cell)]["range" if r["state"]=="range" else "other"].append(r)
    result={}
    for edge in ("lower","upper"):
        entries={};den=0.;matched=0;ns=0;counter_n=0;raw_edge=[]
        for (e,k),g in sorted(cells.items()):
            if e!=edge:continue
            a,b=g["range"],g["other"];ns+=len(a); raw_edge+=a
            def summary(group):
                n=len(group);hits=sum(r["forward"][str(h)]["edge_result"]=="midpoint_first" for r in group)
                return {"n":n,"hits":hits,"rate":ratio(hits,n),"weeks":len({week(r["t"]) for r in group}),
                        "median_width_atr":med([r["range_width_atr"] for r in group]),
                        "median_width_pct":med([r["range_width_pct"] for r in group]),
                        "median_edge_fraction":med([r["edge_distance"] for r in group])}
            sa,sb=summary(a),summary(b);support=bool(a and len(b)>=protocol["geometry"]["min_controls_per_cell"])
            entries[k]={"range":sa,"other":sb,"supported":support}
            if support:
                matched+=len(a);counter_n+=len(b);den+=len(a)*(sa["rate"]-sb["rate"])
        supported={k for k,v in entries.items() if v["supported"]}
        matched_range=[r for r in raw_edge if r["geometry_cell"] in supported]
        coverage=ratio(matched,ns);mw=len({week(r["t"]) for r in matched_range})
        result[edge]={"cells":entries,"range_edge_n":ns,"matched_range_n":matched,"matched_range_weeks":mw,
                      "eligible_control_n":counter_n,"matched_coverage":coverage,"standardized_increment_fraction":ratio(den,matched),
                      "coverage_review_sufficient":bool(ns>=protocol["geometry"]["min_range_edge_n"] and coverage is not None and coverage>=protocol["geometry"]["min_matched_coverage"] and mw>=protocol["geometry"]["min_observed_weeks"])}
    return result

def directional(rows,h,model):
    result={}
    for label,d in (("uptrend",1),("downtrend",-1)):
        g=[r for r in rows if r[model]==label and r["forward"][str(h)]["return_atr"] is not None]
        v=[d*r["forward"][str(h)]["return_pct"] for r in g];a=[d*r["forward"][str(h)]["return_atr"] for r in g]
        peers=[d*r["peers"][str(h)] for r in g]
        result[label]={"n":len(g),"weeks":len({week(r["t"]) for r in g}),"mean_signed_atr":avg(a),
            "mean_signed_pct":avg(v),"mean_same_time_peer_signed_pct":avg(peers),
            "mean_peer_increment_pp":avg([x-y for x,y in zip(v,peers)]),
            "unconditional_same_side_mean_pct":avg([d*r["forward"][str(h)]["return_pct"] for r in rows])}
    return result

def resample(rows,geometry,protocol):
    """UTC calendar-week clusters; primary 6h, all symbols in each block."""
    blocks=defaultdict(lambda:defaultdict(lambda:[0.,0.,0.,0.]))
    eb=defaultdict(lambda:defaultdict(lambda:[0,0,0,0]))
    for r in rows:
        w=week(r["t"]);a=blocks[w];eb[w]
        for model in ("state","reference"):
            label=r[model];d=1 if label=="uptrend" else -1 if label=="downtrend" else 0
            v=r["forward"]["6"]
            if d and v["return_atr"] is not None:
                q=a[(model,label)];q[0]+=1;q[1]+=d*v["return_atr"];q[2]+=d*v["return_pct"];q[3]+=d*(v["return_pct"]-r["peers"]["6"])
        if r["geometry_cell"] is not None:
            q=eb[w][(r["edge"],r["geometry_cell"])];idx=0 if r["state"]=="range" else 2
            q[idx]+=1;q[idx+1]+=int(r["forward"]["6"]["edge_result"]=="midpoint_first")
    weeks=sorted(blocks);rng=random.Random(protocol["uncertainty"]["seed"]);ntrial=protocol["uncertainty"]["resamples"]
    draws=defaultdict(list);cov=defaultdict(list)
    supported={s:{k for k,v in geometry[s]["cells"].items() if v["supported"]} for s in ("lower","upper")}
    all_cells={s:sorted(geometry[s]["cells"]) for s in ("lower","upper")}
    for _ in range(ntrial):
        selected=rng.choices(weeks,k=len(weeks))
        for model in ("state","reference"):
            for label in ("uptrend","downtrend"):
                q=[blocks[w].get((model,label),(0.,0.,0.,0.)) for w in selected];n=sum(x[0] for x in q)
                if n:
                    for j,metric in ((1,"signed_atr"),(2,"signed_pct"),(3,"peer_increment_pp")):
                        draws[f"{model}_{label}_{metric}"].append(sum(x[j] for x in q)/n)
        for s in ("lower","upper"):
            total=matched=0;delta=0.
            for k in all_cells[s]:
                q=[eb[w].get((s,k),(0,0,0,0)) for w in selected]
                a,ah,b,bh=[sum(x[j] for x in q) for j in range(4)];total+=a
                # Original support locked; replicate with no controls omits cell.
                if k in supported[s] and a and b:
                    matched+=a;delta+=a*(ah/a-bh/b)
            coverage=ratio(matched,total)
            if coverage is not None:cov[s].append(coverage)
            if matched and coverage>=protocol["geometry"]["min_matched_coverage"]:
                draws[s+"_standardized_increment_fraction"].append(delta/matched)
    result={}
    for model in ("state","reference"):
        for label in ("uptrend","downtrend"):
            for metric in ("signed_atr","signed_pct","peer_increment_pp"):
                k=f"{model}_{label}_{metric}";v=draws[k]
                result[k]={"valid":len(v),"p025":quantile(v,.025),"p975":quantile(v,.975)}
    for s in ("lower","upper"):
        k=s+"_standardized_increment_fraction";v=draws[k]
        result[k]={"valid":len(v),"p025":quantile(v,.025),"p975":quantile(v,.975),
                   "valid_fraction":len(v)/ntrial,"median_replicate_coverage":med(cov[s]),
                   "resampling_support_sufficient":len(v)/ntrial>=protocol["geometry"]["min_valid_resamples_fraction"]}
    return {"weeks":len(weeks),"draws":ntrial,"seed":protocol["uncertainty"]["seed"],"intervals":result,
            "note":"Exploratory validation diagnostics frozen before window read; weekly dependent descriptive ranges, not independent observations or formal significance."}

def analyze(protocol,local,macro,catalog,read15=None,read4=None):
    req(protocol["schema"]=="phase19d32_protocol_v1" and protocol["classifier_sha256"]==EXPECTED,"unexpected protocol")
    req(local.SPEC==protocol["classifier_spec"],"classifier specification changed")
    start,end=ep(protocol["start"]),ep(protocol["end"]);symbols=protocol["symbols"]
    req((protocol["start"],protocol["end"])==("2026-04-01T00:00:00+00:00","2026-07-01T00:00:00+00:00"),"fixed window required")
    req(len(symbols)==len(set(symbols))==18 and macro.BTC in symbols and protocol["dataset_id"]==1,"fixed dataset/cohort")
    lineage=catalog_check(protocol,catalog)
    read15=read15 or local.loader;read4=read4 or macro.read_rows
    # Recreate D2 labels with the same frozen function; BTC30 separately diagnostic.
    prices={};integrity4={}
    for s in symbols:
        first=start-(macro.SLOW if s==macro.BTC else macro.FAST)-macro.STEP;last=end-macro.STEP
        print("Reading 4h context",s,file=sys.stderr,flush=True)
        prices[s],digest=macro.market_series(read4(1,s,first,last),first,last)
        integrity4[s]={"rows":len(prices[s]),"first_close":iso(min(prices[s])),"last_close":iso(max(prices[s])),"ohlc_sha256":digest}
    context={}
    for t in range(start,end,macro.STEP):
        context[t]=macro.classify({s:prices[s][t] for s in symbols},
                                  {s:prices[s][t-macro.FAST] for s in symbols},prices[macro.BTC][t-macro.SLOW])
    rows=[];timeline={};integrity15={};cross_n=0
    first=start-(local.LOOKBACK+1)*local.STEP;last=end-local.STEP;primary=set(range(start,end-max(local.HORIZONS)*3600+1,local.SAMPLE))
    for s in symbols:
        print("Reading and classifying 15m",s,file=sys.stderr,flush=True)
        bars,digest=local.market_series(read15(1,s,first,last),first,last)
        def idx(t):return (t-first)//local.STEP-1
        n=0
        for t in range(start,end+1,macro.STEP):
            req(math.isclose(bars[idx(t)][3],prices[s][t],rel_tol=1e-9,abs_tol=1e-12),f"15m / 4h close mismatch {s} {iso(t)}")
            n+=1
        cross_n+=n;integrity15[s]={"rows":len(bars),"first_open":iso(first),"last_open":iso(last),"ohlc_sha256":digest,"4h_close_cross_checks":n}
        counts=Counter();reasons=Counter();months=defaultdict(Counter);episodes=defaultdict(list);last_label=None;duration=0
        for t in range(start,end,local.STEP):
            i=idx(t);f=local.classify(bars[i-local.LOOKBACK:i+1]);label=f["state"]
            counts[label]+=1;reasons[f["reason"]]+=1;months[utc(t).strftime("%Y-%m")][label]+=1
            if label!=last_label:
                if last_label is not None:episodes[last_label].append(duration)
                last_label=label;duration=1
            else:duration+=1
            if t not in primary:continue
            close=bars[i][3];m=context[t//macro.STEP*macro.STEP]
            row={"symbol":s,"t":t,"macro":m["btc7_breadth7"],"close":close,**f}
            cell=geometry_cell(row,protocol)
            row["edge_distance"],row["geometry_cell"]=cell if cell else (None,None)
            row["forward"]={str(h):local.outcome(close,f,bars[i+1:i+1+h*4]) for h in local.HORIZONS}
            rows.append(row)
        if last_label is not None:episodes[last_label].append(duration)
        timeline[s]={"counts":dict(counts),"reasons":dict(reasons),"episodes":{k:{"n":len(v),"median_hours":med(v)*.25,"max_hours":max(v)*.25} for k,v in episodes.items()},
                     "transitions":sum(map(len,episodes.values()))-1,"months":{k:dict(v) for k,v in months.items()}}
    req(len(rows)==protocol["sample"]["n_rows"] and len(primary)==protocol["sample"]["n_times"],"primary grid mismatch")
    req(cross_n==protocol["sample"]["n_4h_cross_checks"] and len(context)==protocol["sample"]["n_4h_context_states"],"context coverage mismatch")
    req(sum(sum(x["counts"].values()) for x in timeline.values())==protocol["sample"]["n_15m_states"],"timeline count mismatch")
    bytime=defaultdict(list)
    for r in rows:bytime[r["t"]].append(r)
    for t,g in bytime.items():
        req(len(g)==len(symbols) and set(r["symbol"] for r in g)==set(symbols),"peer sample incomplete")
        for r in g:r["peers"]={str(h):avg([x["forward"][str(h)]["return_pct"] for x in g if x["symbol"]!=r["symbol"]]) for h in local.HORIZONS}
    report={}
    for h in local.HORIZONS:
        report[str(h)]={"all":local.compare(rows,h),"directional_candidate":directional(rows,h,"state"),
                        "directional_reference":directional(rows,h,"reference"),"geometry_matched":geometry_groups(rows,h,protocol)}
    detail=local.compact_observations(rows)
    extra=["close","edge_distance","geometry_cell"]+[str(h)+".peer_mean_return_pct" for h in local.HORIZONS]
    detail["columns"]+=extra
    def concise(v):return float(format(v,".8g")) if isinstance(v,float) else v
    for out,r in zip(detail["rows"],rows):out.extend(concise(v) for v in [r["close"],r["edge_distance"],r["geometry_cell"]]+[r["peers"][str(h)] for h in local.HORIZONS])
    return {"ok":True,"version":VERSION,"protocol":protocol,"catalog_check":lineage,"integrity":{"15m":integrity15,"4h":integrity4,"cross_timeframe_closes":cross_n},
       "counts":{"primary_rows":len(rows),"times":len(primary),"full_15m_states":sum(sum(x["counts"].values()) for x in timeline.values()),"4h_states":len(context)},
       "timeline":timeline,"macro_timeline":[{"asof":iso(t),**x} for t,x in sorted(context.items())],
       "market":report,"macro_6h":{m:local.compare([r for r in rows if r["macro"]==m],6) for m in ("bullish","bearish","neutral")},
       "monthly_6h":{m:local.compare([r for r in rows if utc(r["t"]).strftime("%Y-%m")==m],6) for m in ("2026-04","2026-05","2026-06")},
       "symbols_6h":{s:local.compare([r for r in rows if r["symbol"]==s],6) for s in symbols},
       "frozen_weekly_resampling_6h":local.weekly_intervals(rows),
       "validation_weekly_resampling_6h":resample(rows,report["6"]["geometry_matched"],protocol),
       "observations":detail,
       "limitations":["2026 Q2 is proposed first pass-forward validation, not final holdout or verified never viewed. Prior catalog and operator memory establish limited provenance. No historical strategy/legacy label comparison in 2026.",
         "Frozen D3.1 local function and D2 macro function, no tuning, no macro gating, no entries or portfolio replay. Directional and range outcomes before fees, no fills/funding/market impact; ATR units not trade R.",
         "Raw 15m and 4h sample fingerprints and close parity checks; cross-timeframe checks not independent historical archive anchors. Missing/invalid grid fails.",
         "Peer comparator is descriptive same-time equal-weight 17 other asset price returns, signed same side, not a matched simulated strategy.",
         "Geometry comparison controls location and ATR-normalized width only via frozen bins. Other cohorts may differ in volatility, width percent, ticker/month and context; not causal. Unsupported cells excluded with explicit coverage. Ambiguous/unresolved count as non-success. No geometry retuning.",
         "Calendar-week cluster resampling retains within-week asset dependence but dependence across weeks remains; 3 months may be sparse. 12/24h overlap. No activation criteria or proof of tradable edge. Final holdout must remain untouched."]}

if __name__=="__main__":
    try:
        payload=json.load(sys.stdin);local,macro=load_frozen(payload)
        result=analyze(payload["protocol"],local,macro,get_catalog())
        json.dump(result,sys.stdout,separators=(",",":"),allow_nan=False);print()
    except Exception as exc:
        print("VALIDATION FAILED:",exc,file=sys.stderr);sys.exit(2)
