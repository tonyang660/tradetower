#!/usr/bin/env python3
"""D3.1 local structure study: completed 15m OHLC only; no feature cache or orders."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib,json,math,random,statistics,struct,sys

VERSION="phase19d3_structure_v1"
STEP=900; DAY=86400; SAMPLE=21600
LOOKBACK=32; RANGE_BARS=24; HORIZONS=(6,12,24); PRIMARY=6
STATES=("uptrend","downtrend","range","chop","transition","unavailable")
SEED=190301; TRIALS=2000
SPEC={"lookback_bars":32,"atr_bars":14,"trend_efficiency_min":0.45,"trend_displacement_atr_min":2,
      "trend_half_extrema_change_atr_min":0.25,"range_efficiency_max":0.25,
      "range_bounds_training_bars":24,"range_validation_bars":8,"range_width_atr_min":3,
      "range_width_pct_min":0.72,"range_touch_band_fraction":0.15,"range_touch_min_each":2,
      "range_touch_min_separation_bars":4,"range_touch_rearm":"close at or beyond midpoint toward interior",
      "range_containment_tolerance_atr":0.1,"range_edge_fraction":0.20,
      "decision_clock":"completed UTC 15m bars","primary_sample_clock":"00/06/12/18 UTC, all 18 assets",
      "primary_horizon_hours":6,"sensitivity_hours":[12,24],"target":"price path; ATR units not trade R",
      "edge_invalidation":"strict break of frozen range bound; same-bar target and break ambiguous, not success",
      "resamples":TRIALS,"seed":SEED}
def req(ok,msg):
    if not ok:raise ValueError(msg)
def utc(t):return datetime.fromtimestamp(t,timezone.utc)
def iso(t):return utc(t).isoformat()
def epoch(s):
    d=s if isinstance(s,datetime) else datetime.fromisoformat(s.replace("Z","+00:00"))
    req(d.tzinfo is not None and d.microsecond==0,"invalid timestamp")
    return int(d.timestamp())
def avg(x):return statistics.fmean(x) if x else None
def med(x):return statistics.median(x) if x else None
def ratio(n,d):return n/d if d else None
def diff(a,b):return a-b if a is not None and b is not None else None
def direction(s):return 1 if s=="uptrend" else -1 if s=="downtrend" else 0
def efficiency(values):
    path=sum(abs(b-a) for a,b in zip(values,values[1:]))
    return abs(values[-1]-values[0])/path if path else 0.
def quarter(t):
    d=utc(t);return f"{d.year}-Q{(d.month-1)//3+1}"

def market_series(rows,first,last):
    """Open timestamps in original candles, index zero closes at first+STEP."""
    arr=[];digest=hashlib.sha256()
    for i,r in enumerate(rows):
        t=epoch(r.timestamp)
        req(t==first+i*STEP and t<=last,f"15m grid mismatch at row {i}: got {iso(t)}, expected {iso(first+i*STEP)}")
        b=tuple(map(float,(r.open,r.high,r.low,r.close)))
        o,h,l,c=b
        req(all(math.isfinite(v) and v>0 for v in b) and h>=max(o,l,c) and l<=min(o,h,c),f"invalid OHLC {iso(t)}")
        arr.append(b);digest.update(struct.pack("<qdddd",t,*b))
    req(len(arr)==(last-first)//STEP+1,f"missing 15m rows: {len(arr)} expected {(last-first)//STEP+1}")
    return arr,digest.hexdigest()

def loader(dataset,symbol,first,last):
    from datasets.local_dataset import load_candles
    return load_candles(dataset_id=dataset,symbol=symbol,timeframe="15m",start_time=utc(first),end_time=utc(last))

def classify(window):
    """33 fully closed bars, first is predecessor; no future data in this function."""
    req(len(window)==LOOKBACK+1,"bad lookback")
    w=window[1:]; closes=[b[3] for b in window];c=closes[-1]
    atr=sum(max(window[j][1]-window[j][2],abs(window[j][1]-window[j-1][3]),abs(window[j][2]-window[j-1][3])) for j in range(len(window)-14,len(window)))/14
    er=efficiency(closes);delta=c-closes[0]
    lower=min(b[2] for b in w[:RANGE_BARS]);upper=max(b[1] for b in w[:RANGE_BARS])
    width=upper-lower;mid=(lower+upper)/2
    out={"state":"unavailable","reference":"unavailable","reason":"ZERO_ATR","atr":atr,"er":er,"displacement_atr":None,
         "low":lower,"high":upper,"range_width_atr":None,"range_width_pct":width/c*100,
         "width_ok":False,"recent_contained":False,"low_touches":0,"high_touches":0,"edge":None}
    if atr<=0:return out
    d=delta/atr;out["displacement_atr"]=d
    trend="uptrend" if er>=.45 and d>=2 else "downtrend" if er>=.45 and d<=-2 else "nondirectional"
    out["reference"]=trend
    prior=w[:16];recent=w[16:];hh=(max(b[1] for b in recent)-max(b[1] for b in prior))/atr
    ll=(min(b[2] for b in recent)-min(b[2] for b in prior))/atr
    clean_up=trend=="uptrend" and hh>=.25 and ll>=.25
    clean_down=trend=="downtrend" and hh<=-.25 and ll<=-.25
    width_ok=width>=3*atr and out["range_width_pct"]>=.72
    contained=all(lower-.1*atr<=b[3]<=upper+.1*atr for b in w[RANGE_BARS:]) and lower<=c<=upper
    out.update(range_width_atr=width/atr,width_ok=width_ok,recent_contained=contained)
    if width>0 and lower<=c<=upper:
        if c<=lower+.2*width:out["edge"]="lower"
        elif c>=upper-.2*width:out["edge"]="upper"
    # Touches use frozen first-24-bar bounds, including all 32 bars. Require
    # a new approach after price has returned to at least the midpoint.
    low_n=high_n=0; low_ready=high_ready=True; low_last=high_last=-100
    if width_ok:
        for i,b in enumerate(w):
            if b[3]>=mid:low_ready=True
            if b[3]<=mid:high_ready=True
            if low_ready and i-low_last>=4 and b[2]<=lower+.15*width and b[3]<=mid:
                low_n+=1;low_last=i;low_ready=False
            if high_ready and i-high_last>=4 and b[1]>=upper-.15*width and b[3]>=mid:
                high_n+=1;high_last=i;high_ready=False
    out.update(low_touches=low_n,high_touches=high_n)
    if clean_up:out.update(state="uptrend",reason="EFFICIENT_RISING_EXTREMA")
    elif clean_down:out.update(state="downtrend",reason="EFFICIENT_FALLING_EXTREMA")
    elif er<=.25 and width_ok and contained and low_n>=2 and high_n>=2:out.update(state="range",reason="LOW_EFFICIENCY_REPEATED_BOUNDS")
    elif er<=.25 and contained:out.update(state="chop",reason="INEFFICIENT_NO_CONFIRMED_RANGE")
    else:out.update(state="transition",reason="RECENT_RANGE_BREAK" if not contained else "STRUCTURE_NOT_CONFIRMED")
    return out

def outcome(c,x,forward):
    atr=x["atr"];hs=[b[1] for b in forward];ls=[b[2] for b in forward];cs=[b[3] for b in forward]
    hi=max(hs);lo=min(ls);lower=x["low"];upper=x["high"]
    target=None
    if x["edge"] and x["width_ok"]:
        mid=(lower+upper)/2
        target="unresolved"
        for b in forward:
            hit=b[1]>=mid if x["edge"]=="lower" else b[2]<=mid
            broken=b[2]<lower if x["edge"]=="lower" else b[1]>upper
            if hit or broken:
                target="ambiguous" if hit and broken else "midpoint_first" if hit else "bound_break_first"
                break
    return {"return_pct":100*(cs[-1]/c-1),"return_atr":(cs[-1]-c)/atr if atr else None,
            "efficiency":efficiency([c]+cs),"up_excursion_atr":max(0,hi-c)/atr if atr else None,
            "down_excursion_atr":max(0,c-lo)/atr if atr else None,
            "closes_contained":all(lower<=v<=upper for v in cs),"extremes_contained":lo>=lower and hi<=upper,
            "final_close_outside":cs[-1]<lower or cs[-1]>upper,"edge_result":target}

def metrics(rows,h,model):
    x=[r["forward"][str(h)] for r in rows]
    signed=[];signed_pct=[];mfe=[];mae=[]
    for r,v in zip(rows,x):
        d=direction(r[model])
        if d and v["return_atr"] is not None:
            signed.append(d*v["return_atr"]);signed_pct.append(d*v["return_pct"])
            mfe.append(v["up_excursion_atr"] if d>0 else v["down_excursion_atr"]);mae.append(v["down_excursion_atr"] if d>0 else v["up_excursion_atr"])
    edge=Counter(v["edge_result"] for v in x if v["edge_result"] is not None)
    edge_n=sum(edge.values())
    return {"n":len(rows),"weeks":len({utc(r["t"]).isocalendar()[:2] for r in rows}),"mean_return_pct":avg([v["return_pct"] for v in x]),
            "mean_return_atr":avg([v["return_atr"] for v in x if v["return_atr"] is not None]),
            "median_return_atr":med([v["return_atr"] for v in x if v["return_atr"] is not None]),
            "mean_forward_efficiency":avg([v["efficiency"] for v in x]),
            "directional_n":len(signed),"mean_signed_atr":avg(signed),"median_signed_atr":med(signed),
            "mean_signed_pct":avg(signed_pct),"direction_hit":avg([v>0 for v in signed]),
            "mean_favorable_excursion_atr":avg(mfe),"mean_adverse_excursion_atr":avg(mae),
            "close_containment_fraction":avg([v["closes_contained"] for v in x]),
            "extreme_containment_fraction":avg([v["extremes_contained"] for v in x]),
            "final_close_outside_fraction":avg([v["final_close_outside"] for v in x]),
            "edge_n":edge_n,"edge_counts":dict(edge),"midpoint_first_fraction_all_including_ambiguous":ratio(edge["midpoint_first"],edge_n)}

def by_state(rows,h,model,states):
    return {s:metrics([r for r in rows if r[model]==s],h,model) for s in states}

def incremental(rows,h,model="state",reference="reference"):
    return {s:{k:metrics([r for r in rows if r[reference]==s and (r[model]==s)==(k=="confirmed")],h,reference)
               for k in ("confirmed","unconfirmed")} for s in ("uptrend","downtrend")}

def compare(rows,h,legacy=False):
    ref_states=("uptrend","downtrend","nondirectional","unavailable")
    out={"n":len(rows),"candidate":by_state(rows,h,"state",STATES),"simple_reference":by_state(rows,h,"reference",ref_states),
         "trend_increment":incremental(rows,h),
         "edge_cohorts":{f"{group}_{edge}":metrics([r for r in rows if r["edge"]==edge and r["width_ok"] and (r["state"]=="range")== (group=="range") and r["state"]!="unavailable"],h,"state")
                         for group in ("range","other") for edge in ("lower","upper")}}
    if legacy:
        out["legacy"]=by_state(rows,h,"legacy",("uptrend","downtrend","sideways"))
        out["legacy_cross_tab"]={old:dict(Counter(r["state"] for r in rows if r["legacy"]==old)) for old in ("uptrend","downtrend","sideways")}
    return out

def qtl(v,p):
    if not v:return None
    a=sorted(v);i=(len(a)-1)*p;lo=int(i);hi=math.ceil(i);return a[lo]+(a[hi]-a[lo])*(i-lo)
def weekly_intervals(rows):
    # Aggregate by calendar week, retaining cross-asset dependence. Primary 6h.
    # Directional signed outcomes use ATR units. Edge deltas count ambiguous as not success.
    # Pair neutral-zero scores on all rows where ATR available (not equal exposure).
    weeks=defaultdict(lambda:defaultdict(lambda:[0.,0]))
    for r in rows:
        v=r["forward"]["6"];z=v["return_atr"]
        w=weeks[utc(r["t"]).isocalendar()[:2]]
        if z is not None:
            d0=direction(r["reference"]); d1=direction(r["state"])
            for key,val in (("paired_score", (d1-d0)*z),):
                w[key][0]+=val;w[key][1]+=1
            if d0:
                k=r["reference"]+"_"+("yes" if d0==d1 else "no");w[k][0]+=d0*z;w[k][1]+=1
        if r["edge"] and r["width_ok"] and v["edge_result"] and r["state"]!="unavailable":
            k=r["edge"]+"_"+("yes" if r["state"]=="range" else "no");w[k][0]+=float(v["edge_result"]=="midpoint_first");w[k][1]+=1
    blocks=list(weeks.values());rng=random.Random(SEED);samples=defaultdict(list)
    keys=["paired_score","uptrend_yes","uptrend_no","downtrend_yes","downtrend_no","lower_yes","lower_no","upper_yes","upper_no"]
    for _ in range(TRIALS):
        selected=rng.choices(blocks,k=len(blocks));means={}
        for k in keys:
            vals=[b.get(k,(0.,0)) for b in selected];means[k]=ratio(sum(v[0] for v in vals),sum(v[1] for v in vals))
        if means["paired_score"] is not None:samples["paired_neutral_zero_atr_delta"].append(means["paired_score"])
        for k in ("uptrend","downtrend","lower","upper"):
            d=diff(means[k+"_yes"],means[k+"_no"])
            if d is not None:samples[k+"_increment"].append(d)
    return {"calendar_weeks":len(blocks),"resamples":TRIALS,
            "intervals":{k:{"valid_resamples":len(v),"p025":qtl(v,.025),"p975":qtl(v,.975)} for k,v in samples.items()}}

def group_attribution(rows,event):
    def stat(g):
        if event:
            return {"n":len(g),**{h:{"mean_net_event_r":avg([p["event_r"][h]["signal"] for p in g]),
                                    "delta_vs_same_time_coin_r":avg([p["event_r"][h]["signal"]-p["event_r"][h]["same_time_coin"] for p in g])} for h in ("6","12")}}
        return {"n":len(g),"observed_net_pnl":math.fsum(p["net_pnl"] for p in g),"mean_realized_r":avg([p["realized_r"] for p in g])}
    out={"all":stat(rows)}
    for keys in (("state",),("regime","state"),("side","state"),("side","regime","state")):
        groups=defaultdict(list)
        for r in rows:groups["|".join(r[k] for k in keys)].append(r)
        out["|".join(keys)]={k:stat(v) for k,v in sorted(groups.items())}
    return out

def compact_observations(rows,legacy=False):
    # Detailed observations are columnar to keep transfer compact. Aggregates
    # above use full precision; detailed floating values retain 8 significant digits.
    keys=["symbol","t","macro","state","reference","reason","atr","er","displacement_atr","low","high","range_width_atr","range_width_pct","width_ok","recent_contained","low_touches","high_touches","edge"]
    if legacy:keys+=["legacy","on_primary_grid"]
    fk=["return_pct","return_atr","efficiency","up_excursion_atr","down_excursion_atr","closes_contained","extremes_contained","final_close_outside","edge_result"]
    columns=keys+[str(h)+"."+k for h in HORIZONS for k in fk]
    def concise(v):
        return float(format(v,".8g")) if isinstance(v,float) else v
    return {"columns":columns,"rows":[[concise(r[k]) for k in keys]+[concise(r["forward"][str(h)][k]) for h in HORIZONS for k in fk] for r in rows],
            "precision":"8 significant digits on detailed floats; aggregated statistics full precision"}

def analyze(ref,read=loader):
    req(ref["schema"]=="phase19d3_ref_v1","reference schema")
    start,end=ref["start"],ref["end"];symbols=ref["symbols"]
    req(start%DAY==end%DAY==0 and 90*DAY<=end-start<=366*DAY and len(set(symbols))==len(symbols)==18,"study range or cohort")
    first=start-(LOOKBACK+1)*STEP;last=end-STEP;common_last=end-max(HORIZONS)*3600
    macro=dict(ref["macro_4h"]);anchors=defaultdict(dict);legacy=defaultdict(dict);positions=defaultdict(list)
    for s,t,c in ref["anchors"]:req(s in symbols and t%STEP==0,"anchor scope");anchors[s][t]=c
    for s,t,l in ref["legacy_run91"]:legacy[s][t]=l.lower()
    for source in ("C1_D1_events","annual_positions"):
        for p in ref[source]:positions[p["symbol"]].append((source,p,epoch(p["decision_at"])//STEP*STEP))
    main=[];archived=[];joined=defaultdict(list);integrity={};timeline={};total_anchors=0
    for s in symbols:
        print("Reading and classifying",s,file=sys.stderr,flush=True)
        bars,digest=market_series(read(ref["dataset_id"],s,first,last),first,last)
        def idx(t):return (t-first)//STEP-1
        for t,c in anchors[s].items():
            i=idx(t);req(0<=i<len(bars) and math.isclose(bars[i][3],float(c),rel_tol=1e-9,abs_tol=1e-12),f"15m anchor mismatch {s} {iso(t)}")
        total_anchors+=len(anchors[s])
        integrity[s]={"rows":len(bars),"first_open":iso(first),"last_open":iso(last),"ohlc_sha256":digest,"anchors_verified":len(anchors[s])}
        primary=set(range(start,common_last+1,SAMPLE));legacy_times={t for t in legacy[s] if start<=t<=common_last}
        p_times={t for _,_,t in positions[s]}; needed=primary|legacy_times|p_times;features={}
        counts=Counter();reasons=Counter();ep_lengths=defaultdict(list);months=defaultdict(Counter);last_label=None;duration=0
        # Calculate timeline state at every completed 15m boundary, but retain full
        # forward paths only on prespecified sample or archived decision times.
        for t in range(start,end,STEP):
            i=idx(t);f=classify(bars[i-LOOKBACK:i+1])
            label=f["state"];counts[label]+=1;reasons[f["reason"]]+=1;months[utc(t).strftime("%Y-%m")][label]+=1
            if label!=last_label:
                if last_label is not None:ep_lengths[last_label].append(duration)
                last_label=label;duration=1
            else:duration+=1
            if t in needed:features[t]=f
        if last_label is not None:ep_lengths[last_label].append(duration)
        timeline[s]={"counts":dict(counts),"reasons":dict(reasons),"episodes":{k:{"n":len(v),"median_hours":med(v)*.25,"max_hours":max(v)*.25} for k,v in ep_lengths.items()},
                     "transitions":sum(map(len,ep_lengths.values()))-1,"months":{k:dict(v) for k,v in months.items()}}
        for t in sorted(primary|legacy_times):
            i=idx(t);f=features[t];row={"symbol":s,"t":t,"macro":macro[t//14400*14400],**f}
            row["forward"]={str(h):outcome(bars[i][3],f,bars[i+1:i+1+h*4]) for h in HORIZONS}
            if t in primary:main.append(row)
            if t in legacy_times:archived.append({**row,"legacy":legacy[s][t],"on_primary_grid":t in primary})
        for source,p,t in positions[s]:
            f=features[t];joined[source].append({**p,"state":f["state"],"reference":f["reference"],"structure_asof":iso(t),"structure_reason":f["reason"],"er":f["er"],"displacement_atr":f["displacement_atr"]})
    req(total_anchors==len(ref["anchors"]),"anchor count mismatch")
    req(len(main)==len(symbols)*len(range(start,common_last+1,SAMPLE)),"primary sample mismatch")
    req(len(joined["C1_D1_events"])==len(ref["C1_D1_events"]) and len(joined["annual_positions"])==len(ref["annual_positions"]),"position join mismatch")
    common=[r for r in archived if r["on_primary_grid"]]
    stats={str(h):{"all":compare(main,h),"legacy_archive_grid":compare(archived,h,True),"legacy_primary_subset":compare(common,h,True)} for h in HORIZONS}
    quarters={q:compare([r for r in main if quarter(r["t"])==q],PRIMARY) for q in sorted({quarter(r["t"]) for r in main})}
    by_symbol={s:compare([r for r in main if r["symbol"]==s],PRIMARY) for s in symbols}
    macro_stats={m:compare([r for r in main if r["macro"]==m],PRIMARY) for m in ("bullish","bearish","neutral")}
    return {"ok":True,"version":VERSION,"source_hashes":ref["source_hashes"],"dataset_id":ref["dataset_id"],"symbols":symbols,"start":iso(start),"end":iso(end),"spec":SPEC,
            "integrity":{"assets":integrity,"anchors_verified":total_anchors,"cross_timeframe_observations":ref["anchor_cross_timeframe_observations"]},
            "counts":{"primary_rows":len(main),"legacy_archived_rows":len(archived),"legacy_primary_subset_rows":len(common),"C1_matched_entries":len(joined["C1_D1_events"]),"annual_entries":len(joined["annual_positions"]),"full_15m_states":sum(sum(x["counts"].values()) for x in timeline.values())},
            "timeline":timeline,"market":stats,"quarters_6h":quarters,"symbols_6h":by_symbol,"macro_6h":macro_stats,"weekly_resampling_6h":weekly_intervals(main),
            "C1_attribution":group_attribution(joined["C1_D1_events"],True),"annual_attribution":group_attribution(joined["annual_positions"],False),
            "primary_observations":compact_observations(main),"legacy_observations":compact_observations(archived,True),"joined_entries":dict(joined),
            "limitations":["2025 retrospective development only; thresholds fixed engineering hypotheses, not optimized. 6h primary common grid, 12h/24h overlapping sensitivity; no position or trading returns in price paths, ATR units are not trade R.",
                "Candidate directional labels refine a simple efficiency/displacement reference via relative half-window extrema; bounds fitted to past first 24 bars and verified on last 8 past bars. Fixed widths/touch rules are structural hypotheses, not ground truth.",
                "Range edge diagnostic uses frozen boundaries, starts at latest closed 15m price and future bars only. Invalidation is strict bound break; both events in one bar ambiguous, not favorable. No 5m path, order fills, funding or fees. 0.72% width floor merely a friction-aware geometry hypothesis, not net return.",
                "Legacy samples from actual archived #91 strategy-signal records, not a full old-classifier replay. Only selected/reported decisions with available labels at exact 15m boundaries, separate selected universe; compare identical times and symbols only. No substitution for unavailable old labels.",
                "D2 macro state is diagnostic attribution only; no macro gating. C1 D1 event R and #91 observed position outcomes overlap chronologically and are not counterfactual strategy tests.",
                "Weekly resampling descriptive, dependence survives blocking; no formal significance or production admission. No data interpolation, no cache writes."]}
if __name__=="__main__":
    try:json.dump(analyze(json.load(sys.stdin)),sys.stdout,separators=(",",":"),allow_nan=False);print()
    except Exception as exc:print("STRUCTURE STUDY FAILED",exc,file=sys.stderr);sys.exit(2)
