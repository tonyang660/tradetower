"""Macro context evidence checkpoint: no trade signals, execution or strategy changes."""
from collections import Counter,defaultdict
from types import SimpleNamespace
import hashlib,json,math,statistics,random,sys
import frozen_macro as M

VERSION="phase19d441a_macro_context_v1"
STEP=M.STEP;DAY=M.DAY
DIR=("bullish","bearish","mixed")
VOL=("compression","normal","expansion")
SHOCK=("down_shock","up_shock","other")
MODELS={
 "direction":("btc_7d","btc_30d","legacy_btc7_breadth7","broad7","broad24"),
 "volatility":("vol24",),
 "shock":("shock24","vol24","broad7"),
}
LABELS={"direction":DIR,"volatility":VOL,"shock":SHOCK}
EPS=1e-15

def require(p,synthetic=False):
    M.require(p["schema"]==VERSION and p["role"]=="reused_2025_development_only" and p["dataset_id"]==1,"protocol identity")
    M.require(len(p["symbols"])==18 and len(set(p["symbols"]))==18 and p["symbols"][0]==M.BTC,"universe")
    if not synthetic:
        M.require((p["start"],p["end"],p["evaluation_start"])==("2025-01-01T00:00:00+00:00","2026-01-01T00:00:00+00:00","2025-04-01T00:00:00+00:00"),"window")
    expected=dict(native_step_seconds=14400,decision_step_seconds=86400,horizons_hours=[12,24,72],
        primary_hours=24,btc_warmup_days=30,alt_warmup_days=7,context_days=7,recent_hours=24,
        breadth_fraction=2/3,broad7_min_pct=1.,broad24_min_pct=.5,future_direction_min_pct=.5,shock_pct=2.,
        low_vol_ratio=2/3,high_vol_ratio=1.5,rms_floor_pct=1e-8,training_min_dates=60,
        conditional_prior_weight=20,prior_pseudocount=1,weekly_seed=190441,weekly_draws=2000)
    M.require(all(p[k]==v for k,v in expected.items()),"locked parameter changed")
    M.require(set(p["reference_macro"])==set(p["symbols"]),"reference scope")

def read(dataset,symbol,first,last):
    from datasets.local_dataset import load_candles
    return load_candles(dataset_id=dataset,symbol=symbol,timeframe="4h",start_time=M.utc(first),end_time=M.utc(last))

def reconstruct(p,raw):
    start,end=M.epoch(p["start"]),M.epoch(p["end"]);prices={};info={}
    M.require(set(raw)==set(p["symbols"]),"raw cohort")
    for s in p["symbols"]:
        first=start-(p["btc_warmup_days"] if s==M.BTC else p["alt_warmup_days"])*DAY-STEP
        x=raw[s];rows=x["rows"]
        M.require(x["first_open"]==first and x["step"]==STEP and len(rows)==(end-first)//STEP,"raw row coverage "+s)
        M.require(all(len(b)==4 and all(type(v) in (float,int) and not isinstance(v,bool) for v in b) for b in rows),"raw schema "+s)
        records=(SimpleNamespace(timestamp=M.utc(first+i*STEP),open=b[0],high=b[1],low=b[2],close=b[3]) for i,b in enumerate(rows))
        q,digest=M.market_series(records,first,end-STEP)
        prices[s]=q;info[s]=dict(rows=len(q),first_close=M.iso(min(q)),last_close=M.iso(max(q)),ohlc_sha256=digest)
    return prices,info

def capture(p,reader=read):
    start,end=M.epoch(p["start"]),M.epoch(p["end"]);raw={}
    for s in p["symbols"]:
        first=start-(p["btc_warmup_days"] if s==M.BTC else p["alt_warmup_days"])*DAY-STEP
        print("Reading native 4h "+s,file=sys.stderr,flush=True)
        rows=[]
        for i,r in enumerate(reader(p["dataset_id"],s,first,end-STEP)):
            M.require(M.epoch(r.timestamp)==first+i*STEP,"unordered or missing 4h "+s)
            rows.append([float(r.open),float(r.high),float(r.low),float(r.close)])
        raw[s]=dict(first_open=first,step=STEP,rows=rows)
    return raw

def mean(x):return statistics.fmean(x) if x else None
def median(x):return statistics.median(x) if x else None
def pct(a,b):return 100*(a/b-1)
def broad(p,values,threshold):
    n=len(values);m=mean(values);up=sum(x>0 for x in values);down=sum(x<0 for x in values)
    state="bullish" if m>=threshold and up/n>=p["breadth_fraction"] else "bearish" if m<=-threshold and down/n>=p["breadth_fraction"] else "mixed"
    return dict(state=state,mean_pct=m,median_pct=median(values),up_n=up,down_n=down,flat_n=n-up-down,
                dispersion_pct=statistics.pstdev(values))
def shock(p,values):
    b=broad(p,values,p["shock_pct"])
    return "down_shock" if b["state"]=="bearish" else "up_shock" if b["state"]=="bullish" else "other"
def vol(p,ratio):return "expansion" if ratio>=p["high_vol_ratio"] else "compression" if ratio<=p["low_vol_ratio"] else "normal"
def rms(xs):return math.sqrt(math.fsum(x*x for x in xs)/len(xs))
def price_returns(prices,alts,a,b):return [pct(prices[s][b],prices[s][a]) for s in alts]

def basket_log_returns(prices,alts):
    first=max(min(prices[s]) for s in alts);end=min(max(prices[s]) for s in alts)
    return {t:100*mean([math.log(prices[s][t]/prices[s][t-STEP]) for s in alts]) for t in range(first+STEP,end+1,STEP)}
def block(p,series,a,b):
    x=[series[t] for t in range(a+STEP,b+1,STEP)]
    return max(p["rms_floor_pct"],rms(x))

def features(p,prices,series,alts,t):
    last24=t-DAY;lag7=t-7*DAY
    legacy=M.classify({s:prices[s][t] for s in p["symbols"]},{s:prices[s][lag7] for s in p["symbols"]},prices[M.BTC][t-30*DAY])
    a=price_returns(prices,alts,lag7,t);b=price_returns(prices,alts,last24,t)
    base=block(p,series,lag7,last24);recent=block(p,series,last24,t);ratio=recent/base
    b7=broad(p,a,p["broad7_min_pct"]);b24=broad(p,b,p["broad24_min_pct"])
    return dict(t=t,btc_7d=legacy["btc_7d"].replace("neutral","mixed"),btc_30d=legacy["btc_30d"].replace("neutral","mixed"),
        legacy_btc7_breadth7=legacy["btc7_breadth7"].replace("neutral","mixed"),btc7_pct=legacy["btc_return_7d_pct"],btc30_pct=legacy["btc_return_30d_pct"],
        broad7=b7["state"],broad24=b24["state"],past7=b7,past24=b24,shock24=shock(p,b),vol24=vol(p,ratio),
        prior6d_rms_pct=base,recent24h_rms_pct=recent,vol_ratio=ratio)

def observations(p,prices):
    start,end=M.epoch(p["start"]),M.epoch(p["end"]);alts=p["symbols"][1:]
    series=basket_log_returns(prices,alts)
    full=[features(p,prices,series,alts,t) for t in range(start,end,STEP)]
    last=end-max(p["horizons_hours"])*3600
    rows=[]
    for r in full:
        t=r["t"]
        if t%DAY or t>last:continue
        y={}
        for h in p["horizons_hours"]:
            u=t+h*3600;v=price_returns(prices,alts,t,u)
            b=broad(p,v,p["future_direction_min_pct"]);f=block(p,series,t,u)
            y[str(h)]=dict(direction=b["state"],volatility=vol(p,f/r["prior6d_rms_pct"]),shock=shock(p,v),
                alt_mean_pct=b["mean_pct"],alt_median_pct=b["median_pct"],alt_up_n=b["up_n"],alt_down_n=b["down_n"],
                dispersion_pct=b["dispersion_pct"],btc_pct=pct(prices[M.BTC][u],prices[M.BTC][t]),
                rms_pct=f,vol_ratio=f/r["prior6d_rms_pct"])
        rows.append(dict(r,forward=y))
    return full,rows

def legacy_fingerprint(p,full,rows):
    def base(x):
        b=x["past7"]
        return [x["t"],x["btc_7d"],x["btc_30d"],x["legacy_btc7_breadth7"],x["btc7_pct"],x["btc30_pct"],b["up_n"],b["down_n"],b["mean_pct"],b["median_pct"]]
    def dig(x):return hashlib.sha256(json.dumps(x,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    tl=[base(x) for x in full]
    daily=[[base(x),[[h,x["forward"][str(h)]["alt_mean_pct"],x["forward"][str(h)]["alt_median_pct"],x["forward"][str(h)]["alt_up_n"]/17,x["forward"][str(h)]["btc_pct"]] for h in p["horizons_hours"]]] for x in rows]
    return dict(timeline_n=len(tl),timeline_sha256=dig(tl),daily_n=len(daily),daily_sha256=dig(daily))

def week(t):return tuple(M.utc(t).isocalendar()[:2])
def interval(p,pairs):
    groups=defaultdict(list)
    for t,value in pairs:groups[week(t)].append(value)
    a=[(len(v),math.fsum(v)) for k,v in sorted(groups.items())]
    if not a:return dict(n=0,weeks=0,mean=None,p025=None,p975=None)
    n=sum(x[0] for x in a);total=math.fsum(x[1] for x in a);rng=random.Random(p["weekly_seed"]);draws=[]
    for _ in range(p["weekly_draws"]):
        xs=rng.choices(a,k=len(a));draws.append(math.fsum(x[1] for x in xs)/sum(x[0] for x in xs))
    return dict(n=n,weeks=len(a),mean=total/n,p025=M.quantile(draws,.025),p975=M.quantile(draws,.975))

def scores(prob,y,labels):
    return math.fsum((prob[i]-int(y==x))**2 for i,x in enumerate(labels)),-math.log(max(EPS,prob[labels.index(y)]))
def expanding(p,rows,h,target,models):
    """At t only use labels whose complete horizon ends at or before t.
    Fixed shrinkage to expanding unconditional prior; no parameter fitting."""
    labels=LABELS[target];counts=Counter();cond={m:defaultdict(Counter) for m in models};out=[];j=0
    for i,r in enumerate(rows):
        t=r["t"]
        while j<i and rows[j]["t"]+h*3600<=t:
            old=rows[j];y=old["forward"][str(h)][target];counts[y]+=1
            for m in models:cond[m][old[m]][y]+=1
            j+=1
        if t<M.epoch(p["evaluation_start"]) or j<p["training_min_dates"]:continue
        a=p["prior_pseudocount"];w=p["conditional_prior_weight"]
        prior=[(counts[x]+a)/(j+a*len(labels)) for x in labels]
        y=r["forward"][str(h)][target];bb,bl=scores(prior,y,labels)
        mdata={}
        for m in models:
            local=cond[m][r[m]];n=sum(local.values());prob=[(local[x]+w*prior[k])/(n+w) for k,x in enumerate(labels)]
            mb,ml=scores(prob,y,labels)
            mdata[m]=dict(state=r[m],training_state_n=n,prob=prob,brier=mb,logloss=ml,brier_gain=bb-mb,logloss_gain=bl-ml)
        out.append(dict(t=t,target=y,training_n=j,baseline_prob=prior,baseline_brier=bb,baseline_logloss=bl,models=mdata))
    return out

def summarize_prob(p,rows,h,target,models):
    pred=expanding(p,rows,h,target,models)
    result=dict(n=len(pred),state_counts=dict(Counter(x["target"] for x in pred)),baseline_brier=mean([x["baseline_brier"] for x in pred]),
        baseline_logloss=mean([x["baseline_logloss"] for x in pred]),models={})
    for m in models:
        v=[(x["t"],x["models"][m]) for x in pred]
        quarters=defaultdict(list)
        for t,z in v:quarters[M.period(t)].append(z)
        cal={}
        for lab_i,lab in enumerate(LABELS[target]):
            bins=defaultdict(list)
            for x in pred:
                prob=x["models"][m]["prob"][lab_i];bins[min(4,int(prob*5))].append((prob,int(x["target"]==lab)))
            cal[lab]={str(k):dict(n=len(b),mean_predicted=mean([q[0] for q in b]),observed_fraction=mean([q[1] for q in b])) for k,b in sorted(bins.items())}
        result["models"][m]=dict(brier=mean([z["brier"] for _,z in v]),logloss=mean([z["logloss"] for _,z in v]),
            brier_gain=interval(p,[(t,z["brier_gain"]) for t,z in v]),logloss_gain=interval(p,[(t,z["logloss_gain"]) for t,z in v]),
            quarters={k:dict(n=len(z),brier_gain=mean([q["brier_gain"] for q in z]),logloss_gain=mean([q["logloss_gain"] for q in z])) for k,z in sorted(quarters.items())},
            min_training_state_n=min((z["training_state_n"] for _,z in v),default=None),calibration=cal)
    return result,pred

def episodes(full,key):
    out=defaultdict(list);prior=None;n=0
    for r in full:
        s=r[key]
        if s!=prior:
            if n:out[prior].append(n*4)
            prior=s;n=0
        n+=1
    if n:out[prior].append(n*4)
    return {k:dict(episodes=len(v),median_hours=median(v),max_hours=max(v),observations=sum(v)//4) for k,v in out.items()}

def descriptive(rows,h,target,model):
    a=defaultdict(list)
    for r in rows:a[r[model]].append(r["forward"][str(h)])
    return {k:dict(n=len(v),future_labels=dict(Counter(x[target] for x in v)),
           mean_alt_return_pct=mean([x["alt_mean_pct"] for x in v]),median_alt_return_pct=median([x["alt_mean_pct"] for x in v]),
           mean_basket_rms_pct=mean([x["rms_pct"] for x in v]),mean_dispersion_pct=mean([x["dispersion_pct"] for x in v]),
           mean_forward_up_fraction=mean([x["alt_up_n"]/17 for x in v])) for k,v in sorted(a.items())}
def direction_scores(p,rows,h,model):
    pairs=[];dirs=[]
    for r in rows:
        d=1 if r[model]=="bullish" else -1 if r[model]=="bearish" else 0
        y=r["forward"][str(h)];pairs.append((r["t"],d*y["alt_mean_pct"]))
        if d:dirs.append((r["t"],d*y["alt_mean_pct"],r[model]==y["direction"],y["direction"]!="mixed"))
    return dict(n=len(rows),directional_n=len(dirs),signed_pct_all=interval(p,pairs),signed_pct_directional=interval(p,[(t,v) for t,v,_,_ in dirs]),
        sign_hit=mean([v>0 for _,v,_,_ in dirs]),strict_precision=mean([ok for _,_,ok,_ in dirs]),
        conditional_direction_accuracy=mean([ok for _,_,ok,known in dirs if known]))

def summarize(p,full,rows):
    out=dict(counts=dict(native_states=len(full),daily_dates=len(rows),first=M.iso(rows[0]["t"]),last=M.iso(rows[-1]["t"])),states={},
        horizons={})
    for k in sorted({m for v in MODELS.values() for m in v}):
        out["states"][k]=episodes(full,k)
    forecasts={}
    for h in p["horizons_hours"]:
        hkey=str(h);y={};forecasts[hkey]={}
        for target,models in MODELS.items():
            pred,raw=summarize_prob(p,rows,h,target,models)
            y[target]=dict(realized_counts=dict(Counter(r["forward"][hkey][target] for r in rows)),
                descriptive={m:descriptive(rows,h,target,m) for m in models},walk_forward=pred)
            forecasts[hkey][target]=raw
        y["direction"]["scores"]={m:direction_scores(p,rows,h,m) for m in MODELS["direction"]}
        pp=[]
        for r in rows:
            t=r["t"]
            if t<M.epoch(p["evaluation_start"]):continue
            actual=math.log(r["forward"][hkey]["rms_pct"]);slow=abs(math.log(r["prior6d_rms_pct"])-actual);fast=abs(math.log(r["recent24h_rms_pct"])-actual)
            pp.append((t,slow,fast))
        y["volatility"]["continuous_log_rms_mae"]=dict(n=len(pp),prior6d_mae=mean([x[1] for x in pp]),recent24h_mae=mean([x[2] for x in pp]),recent_vs_prior_gain=interval(p,[(x[0],x[1]-x[2]) for x in pp]))
        out["horizons"][hkey]=y
    return out,forecasts

LIMITATIONS=[
 "2025 full calendar is repeatedly examined development data; sequential Q2-Q4 scores are time-causal, not untouched validation. No 2026 data read.",
 "Macro here means broad crypto-market context, not macroeconomic news, rates, equities, funding, order flow or sentiment. Equal-weight fixed ex-BTC basket, not an investable portfolio.",
 "Native 4h source independently matched previous OHLC hashes; prior 5m/native close audit inherited, not rerun. 27 prior native 15m OHL discrepancies remain provisional.",
 "Directional target combines abs mean return >=0.5% and >=2/3 same-direction asset participation; mixed is neither local chop nor no-move. Shock uses +/-2% mean and same breadth, not liquidation evidence.",
 "RMS of equal-weight 4h log-return basket is broad synchronized movement proxy; not individual asset volatility. Future vol state scaled by frozen prior six-day RMS, overlapping denominator may induce association. Continuous log-RMS MAE compares actual prediction to slow and fast levels.",
 "Full 4h states describe past data; daily evaluation (same common 363 dates all horizons) counts each market date once, not 18 independent observations. 72h labels overlap; weekly bootstrap is descriptive, dependencies can span weeks.",
 "Expanding probability calibration uses only completed outcomes, Q1 warmup and >=60 matured labels, prior pseudocount 1 and fixed conditional shrinkage 20; no PnL fitting. Positive Brier gain means improved forecast vs expanding unconditional probabilities; signed returns are gross directional diagnostics, not orders, fees or portfolio PnL.",
 "No trade-side mandate, strategy activation, thresholds optimized after outcomes, or changes to production."
]

def run(p,reader=read):
    require(p);raw=capture(p,reader);prices,info=reconstruct(p,raw)
    changes=[s for s in p["symbols"] if info[s]!=p["reference_macro"][s]]
    r=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_reference_data_changed",reference_changes=changes,integrity=info,limitations=LIMITATIONS)
    if changes:return r
    full,rows=observations(p,prices)
    parity=legacy_fingerprint(p,full,rows);r["legacy_parity"]=parity
    if any(p["legacy_d2_reference"][k]!=v for k,v in parity.items()):
        r["benchmark_status"]="blocked_legacy_replay_mismatch";return r
    summary,forecasts=summarize(p,full,rows)
    r.update(ok=True,benchmark_status="provisional_development_review",raw_4h=raw,states=full,daily=rows,summary=summary,forecasts=forecasts)
    return r
