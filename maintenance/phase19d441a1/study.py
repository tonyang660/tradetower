"""Frozen, read-only macro-horizon evidence study. Not a strategy simulator."""
import math,statistics,random,hashlib,json
from collections import Counter,defaultdict
import baseline_a as A
import frozen_macro as M
VERSION="phase19d441a1_macro_horizons_v1"
STEP,DAY=A.STEP,A.DAY
DIRMODELS=("btc_7d","btc_30d","legacy_btc7_breadth7","broad7","broad24","norm7","norm24","persistent7")
STRESSMODELS=("shock24","standard_shock24","vol24")
VOLMODELS=("vol24",)
EPS=1e-15

def require(p):
    M.require(p["schema"]==VERSION and p["role"]=="reused_2025_development_only","identity")
    A.require(p["ancestor"])
    expected=dict(horizons_hours=[12,24,72,168,336],primary_hours=[24,168],normalization_enter=1.5,
       normalization_exit=.5,normalization_simple=1.,stress_z=2.,volatility_blend_fast_weight=.5,
       ridge_penalty=.1,block_days=28,costs=dict(base_round_trip_pct=.18,stress_round_trip_pct=.24,adverse_carry_pct_per_8h=.05))
    M.require(all(p[k]==v for k,v in expected.items()),"frozen candidate contract altered")

def normalized(series,t,n):
    x=[series[u] for u in range(t-(n-1)*STEP,t+1,STEP)]
    # A displacement/path-energy ratio, not Gaussian z-score or t-statistic.
    return math.fsum(x)/max(1e-8,math.sqrt(math.fsum(v*v for v in x)))

def qualified(z,b,threshold):
    if z>=threshold and 3*b["up_n"]>=34:return "bullish"
    if z<=-threshold and 3*b["down_n"]>=34:return "bearish"
    return "mixed"

def hysteresis(old,z,b,p):
    new=qualified(z,b,p["normalization_enter"])
    if new!="mixed":return new
    if old=="bullish" and z>=p["normalization_exit"]:return old
    if old=="bearish" and z<=-p["normalization_exit"]:return old
    return "mixed"

def observations(p,prices,legacy):
    ap=p["ancestor"];alts=ap["symbols"][1:];series=A.basket_log_returns(prices,alts)
    end=M.epoch(ap["end"]);last=end-max(p["horizons_hours"])*3600
    full=[];rows=[];old="mixed"
    for orig in legacy:
        t=orig["t"];z7=normalized(series,t,42);z24=normalized(series,t,6)
        old=hysteresis(old,z7,orig["past7"],p)
        # Shock magnitude against disjoint past 6d scale, not recent path energy.
        s24=math.fsum(series[u] for u in range(t-5*STEP,t+1,STEP))/(orig["prior6d_rms_pct"]*math.sqrt(6))
        shock=qualified(s24,orig["past24"],p["stress_z"])
        r=dict(orig,strength7=z7,strength24=z24,stress_strength24=s24,
               breadth_balance7=(orig["past7"]["up_n"]-orig["past7"]["down_n"])/17,
               norm7=qualified(z7,orig["past7"],p["normalization_simple"]),
               norm24=qualified(z24,orig["past24"],p["normalization_simple"]),persistent7=old,
               standard_shock24={"bullish":"up_shock","bearish":"down_shock","mixed":"other"}[shock])
        full.append(r)
        if t%DAY or t>last:continue
        # Common eligible dates for ALL horizons, all prices future only in outcome fields.
        # Equal-weight fixed initial asset notional simple-return path (not tradable NAV).
        path=[0.]
        for u in range(t+STEP,t+max(p["horizons_hours"])*3600+1,STEP):
            path.append(A.mean(A.price_returns(prices,alts,t,u)))
        forward={}
        for h in p["horizons_hours"]:
            u=t+h*3600;v=A.price_returns(prices,alts,t,u)
            # 0.5% at 24h scaled by sqrt(time) as primary horizon-adjusted target;
            # also retain original fixed-threshold label as sensitivity/data parity.
            b=A.broad(ap,v,ap["future_direction_min_pct"]*math.sqrt(h/24))
            f=A.block(ap,series,t,u);sub=path[:h//4+1]
            forward[str(h)]=dict(direction=b["state"],direction_fixed=A.broad(ap,v,ap["future_direction_min_pct"])["state"],
                volatility=A.vol(ap,f/r["prior6d_rms_pct"]),shock=A.shock(ap,v),alt_mean_pct=b["mean_pct"],
                alt_median_pct=b["median_pct"],alt_up_n=b["up_n"],alt_down_n=b["down_n"],dispersion_pct=b["dispersion_pct"],
                btc_pct=A.pct(prices[M.BTC][u],prices[M.BTC][t]),rms_pct=f,vol_ratio=f/r["prior6d_rms_pct"],
                path_min_pct=min(sub),path_max_pct=max(sub))
        rows.append(dict(r,forward=forward))
    M.require(len(full)==2190 and len(rows)==352 and rows[0]["t"]==M.epoch(ap["start"]) and rows[-1]["t"]==last,"common coverage")
    return full,rows

def blocks(p,pairs):
    # Resampling disjoint, fixed 28-day calendar blocks captures some overlap;
    # few effective blocks and serial dependence mean descriptive uncertainty only.
    d=defaultdict(list);start=M.epoch(p["ancestor"]["start"])
    for t,v in pairs:d[(t-start)//(p["block_days"]*DAY)].append(v)
    g=[(len(v),math.fsum(v)) for _,v in sorted(d.items())]
    if not g:return dict(n=0,blocks=0,mean=None,p025=None,p975=None)
    n=sum(k for k,_ in g);rng=random.Random(1904411);z=[]
    for _ in range(p["ancestor"]["weekly_draws"]):
        sample=rng.choices(g,k=len(g));z.append(math.fsum(s for _,s in sample)/sum(k for k,_ in sample))
    return dict(n=n,blocks=len(g),mean=math.fsum(s for _,s in g)/n,p025=M.quantile(z,.025),p975=M.quantile(z,.975))

def probability(p,rows,h,target,models,field=None):
    # Reuse predecessor causal updating and calibration exactly; alternate field copied
    # to canonical target, with no outcome information appearing in feature keys.
    hs=str(h);field=field or target
    rr=[dict(r,forward={hs:dict(r["forward"][hs],**{target:r["forward"][hs][field]})}) for r in rows]
    result,pred=A.summarize_prob(p["ancestor"],rr,h,target,models)
    for m in models:
        result["models"][m]["brier_gain_28d"]=blocks(p,[(x["t"],x["models"][m]["brier_gain"]) for x in pred])
    return result,pred

def ridge(xs,ys,x,penalty):
    # Fixed ridge on centered, unstandardized two-dimensional predictors:
    # cost mean squared error + penalty*(beta1^2+beta2^2). Fit intercept.
    n=len(ys);a,b=map(statistics.fmean,zip(*xs));c=statistics.fmean(ys)
    xx=math.fsum((q-a)**2 for q,_ in xs)/n+penalty
    yy=math.fsum((r-b)**2 for _,r in xs)/n+penalty
    xy=math.fsum((q-a)*(r-b) for q,r in xs)/n
    xc=math.fsum((q-a)*(v-c) for (q,_),v in zip(xs,ys))/n
    yc=math.fsum((r-b)*(v-c) for (_,r),v in zip(xs,ys))/n
    det=xx*yy-xy*xy;M.require(det>0,"ridge ill-conditioned")
    b1=(yy*xc-xy*yc)/det;b2=(xx*yc-xy*xc)/det
    return c+b1*(x[0]-a)+b2*(x[1]-b)

def continuous(p,rows,h,kind):
    hs=str(h);ap=p["ancestor"];cut=M.epoch(ap["evaluation_start"])
    def vx(r):return (math.log(r["recent24h_rms_pct"]),math.log(r["prior6d_rms_pct"]))
    def dx(r):return (r["strength7"],r["breadth_balance7"])
    feat=vx if kind=="volatility" else dx
    def label(r):return math.log(r["forward"][hs]["rms_pct"]) if kind=="volatility" else r["forward"][hs]["alt_mean_pct"]
    xs=[];ys=[];j=0;out=[]
    for i,r in enumerate(rows):
        t=r["t"]
        while j<i and rows[j]["t"]+h*3600<=t:
            xs.append(feat(rows[j]));ys.append(label(rows[j]));j+=1
        if t<cut or j<ap["training_min_dates"]:continue
        xx=feat(r);pr={"expanding_mean":statistics.fmean(ys),"ridge":ridge(xs,ys,xx,p["ridge_penalty"])}
        if kind=="volatility":
            pr.update(prior6d=xx[1],recent24h=xx[0],blend=.5*(xx[0]+xx[1]))
        else:pr["zero"]=0.
        out.append(dict(t=t,training_n=j,latest_training_end=rows[j-1]["t"]+h*3600,actual=label(r),pred=pr))
    ref="prior6d" if kind=="volatility" else "expanding_mean"
    result={}
    for m in out[0]["pred"]:
        errors=[(v["t"],abs(v["actual"]-v["pred"][m]),abs(v["actual"]-v["pred"][ref])) for v in out]
        quarter=defaultdict(list)
        for t,e,b in errors:quarter[M.period(t)].append(b-e)
        result[m]=dict(mae=A.mean([e for _,e,_ in errors]),rmse=math.sqrt(A.mean([(v["actual"]-v["pred"][m])**2 for v in out])),
            mae_gain_28d=blocks(p,[(t,b-e) for t,e,b in errors]),
            mae_gain_vs_expanding_28d=blocks(p,[(v["t"],abs(v["actual"]-v["pred"]["expanding_mean"])-abs(v["actual"]-v["pred"][m])) for v in out]),quarters={k:A.mean(z) for k,z in sorted(quarter.items())})
    return dict(n=len(out),reference=ref,models=result),out

def cost_and_path(p,rows,h,m):
    selected=[];alls=[];hs=str(h);c=p["costs"]
    for r in rows:
        d=M.direction(r[m]);v=r["forward"][hs];gross=d*v["alt_mean_pct"]
        alls.append((r["t"],gross))
        if not d:continue
        adverse=-v["path_min_pct"] if d>0 else v["path_max_pct"]
        favorable=v["path_max_pct"] if d>0 else -v["path_min_pct"]
        selected.append((r["t"],gross,adverse,favorable))
    # Sensitivity of overlapping close-to-close price marks to generic costs;
    # adverse carry is illustrative only, never measured funding or fills.
    base=[(t,g-c["base_round_trip_pct"]) for t,g,_,_ in selected]
    stress=[(t,g-c["stress_round_trip_pct"]-c["adverse_carry_pct_per_8h"]*math.ceil(h/8)) for t,g,_,_ in selected]
    byq=defaultdict(list)
    for t,v in base:byq[M.period(t)].append(v)
    return dict(n=len(rows),directional_n=len(selected),gross_all=blocks(p,alls),gross=blocks(p,[(t,g) for t,g,_,_ in selected]),
                base_mark=blocks(p,base),stress_carry_mark=blocks(p,stress),
                hit=A.mean([g>0 for _,g,_,_ in selected]),cost_clear_fraction=A.mean([g>c["base_round_trip_pct"] for _,g,_,_ in selected]),
                adverse_median=M.quantile([v for _,_,v,_ in selected],.5),adverse_p90=M.quantile([v for _,_,v,_ in selected],.9),
                favorable_median=M.quantile([v for _,_,_,v in selected],.5),
                gross_p10=M.quantile([g for _,g,_,_ in selected],.1),gross_p90=M.quantile([g for _,g,_,_ in selected],.9),
                quarters={k:dict(n=len(z),base_mean=A.mean(z)) for k,z in sorted(byq.items())})

def stress_conditional(rows,h,m):
    groups=defaultdict(list)
    for r in rows:groups[r[m]].append(r["forward"][str(h)])
    out={}
    for k,z in sorted(groups.items()):
        d=-1 if k=="down_shock" else 1 if k=="up_shock" else 0
        out[k]=dict(n=len(z),mean_return=A.mean([v["alt_mean_pct"] for v in z]),
                    p10=M.quantile([v["alt_mean_pct"] for v in z],.1),p90=M.quantile([v["alt_mean_pct"] for v in z],.9),
                    continuation_fraction=A.mean([d*v["alt_mean_pct"]>0 for v in z]) if d else None,
                    future_shock_counts=dict(Counter(v["shock"] for v in z)),
                    mean_rms=A.mean([v["rms_pct"] for v in z]))
    return out

def summarize(p,full,rows):
    ap=p["ancestor"];cut=M.epoch(ap["evaluation_start"])
    result=dict(counts=dict(native_states=len(full),daily_dates=len(rows),first=M.iso(rows[0]["t"]),last=M.iso(rows[-1]["t"])),
                state_episodes={m:A.episodes(full,m) for m in (*DIRMODELS,"standard_shock24","shock24","vol24")},horizons={})
    forecasts={}
    for h in p["horizons_hours"]:
        hs=str(h);r={};f={}
        # Tertiles calibrated ONCE using Q1 outcomes fully matured by April 1,
        # then held fixed. No shared prior6d denominator in future target.
        training=[v["forward"][hs]["rms_pct"] for v in rows if v["t"]+h*3600<=cut and v["t"]<cut]
        M.require(len(training)>=ap["training_min_dates"],"insufficient Q1 matured calibration")
        lo,hi=M.quantile(training,1/3),M.quantile(training,2/3)
        M.require(lo<hi,"degenerate volatility thresholds")
        ind=[dict(v,forward={hs:dict(v["forward"][hs],independent_vol="compression" if v["forward"][hs]["rms_pct"]<=lo else "expansion" if v["forward"][hs]["rms_pct"]>=hi else "normal")}) for v in rows]
        r["vol_frozen_tertiles"]=dict(low=lo,high=hi,training_n=len(training),training_cut=M.iso(cut))
        r["direction"],f["direction"]=probability(p,rows,h,"direction",DIRMODELS)
        # Fixed historical threshold sensitivity: report same predictors/all dates.
        r["direction_fixed"],f["direction_fixed"]=probability(p,rows,h,"direction",DIRMODELS,"direction_fixed")
        r["vol_relative"],f["vol_relative"]=probability(p,rows,h,"volatility",VOLMODELS)
        r["vol_independent"],f["vol_independent"]=probability(p,ind,h,"volatility",VOLMODELS,"independent_vol")
        r["vol_continuous"],f["vol_continuous"]=continuous(p,rows,h,"volatility")
        r["direction_continuous"],f["direction_continuous"]=continuous(p,rows,h,"direction")
        r["marks_all"]={m:cost_and_path(p,rows,h,m) for m in DIRMODELS}
        r["marks_evaluation"]={m:cost_and_path(p,[v for v in rows if v["t"]>=cut],h,m) for m in DIRMODELS}
        if h<=72:
            r["shock"],f["shock"]=probability(p,rows,h,"shock",STRESSMODELS)
            r["shock_conditional"]={m:stress_conditional(rows,h,m) for m in ("shock24","standard_shock24")}
        result["horizons"][hs]=r;forecasts[hs]=f
    return result,forecasts

LIMITATIONS=[
 "All 2025 already examined development. 2026 not read. Q1 calibration, sequential Q2-Q4 causal replay, not untouched validation. 14-day overlap reduces effective independent sample size sharply; ISO-week and fixed 28-day resampling intervals descriptive, not significance gates.",
 "Only verified native 4h close panel, fixed 17-asset ex-BTC cohort; prior audit inherited including 27 OHL disparities with no close discrepancy. No new execution, OHLC ordering, funding or liquidations audit.",
 "Direction target uses fixed 0.5% at 24h scaled sqrt(h/24), >=2/3 breadth; fixed 0.5% sensitivity also emitted. Neither is a strategy or true local regime. Normalized strength is path displacement/energy, not a calibrated z-score. Persistence state can retain directional context without current breadth confirmation; initialized mixed at January start.",
 "Macro means broad crypto context, not economic macro or order flow. Standardized stress is past displacement relative to disjoint past volatility, not liquidation identification. Shock forecast only <=72h; longer horizon terminal displacement is not a crash.",
 "Relative volatility outcome shares frozen prior denominator; independent target uses fixed Q1 matured RMS tertiles separately per horizon. Those thresholds are fixed from Apr1; training labels can be retrospectively classified with these then-known thresholds, no forecast before Apr1. Continuous prediction compares actual log RMS.",
 "Price marks are dependent overlapping hypothetical close-to-close equal-weight exposures with no execution, stops, sizing, liquidation, capital or portfolio model. Cost sensitivity subtracts 0.18% base or 0.24% stress plus illustrative adverse 0.05% per started 8h carry, not observed funding. Positive mark does not establish a tradable strategy. Path extrema at 4h closes omit intrabar excursions. No PF, drawdown or annualization of overlapping marks.",
 "24h and 168h primary research contrasts, 12h/72h/336h sensitivity; no horizon winner selected, no trade timeouts or holding-period rules. 14d may have too few independent outcomes for reliable inference. Full strategy-specific execution and independent data necessary."
]

def derive(p,raw):
    ap=p["ancestor"];prices,info=A.reconstruct(ap,raw)
    changes=[s for s in ap["symbols"] if info[s]!=ap["reference_macro"][s]]
    r=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_reference_data_changed",reference_changes=changes,integrity=info,limitations=LIMITATIONS)
    if changes:return r
    old,oldrows=A.observations(ap,prices);parity=A.legacy_fingerprint(ap,old,oldrows);r["legacy_parity"]=parity
    if any(ap["legacy_d2_reference"][k]!=v for k,v in parity.items()):
        r["benchmark_status"]="blocked_legacy_replay_mismatch";return r
    full,rows=observations(p,prices,old)
    # 24h raw labels and all common-date outcomes must agree with predecessor.
    for a,b in zip(rows,oldrows):
        M.require(a["t"]==b["t"],"daily alignment")
        for h in (12,24,72):
            for k,v in b["forward"][str(h)].items():
                key="direction_fixed" if k=="direction" else k
                M.require(a["forward"][str(h)][key]==v,"predecessor outcome mismatch "+key)
    summary,forecasts=summarize(p,full,rows)
    r.update(ok=True,benchmark_status="provisional_development_review",raw_4h=raw,states=full,daily=rows,summary=summary,forecasts=forecasts)
    return r

def run(p,reader=A.read):
    require(p);return derive(p,A.capture(p["ancestor"],reader))
