"""D4.3.0 causal range-structure and boundary opportunity research only."""
from array import array
from collections import Counter,defaultdict
import math,statistics,sys
import event_engine as E
import data_contract as D
import v1_study as V
import v3_study as C

VERSION="phase19d430_range_opportunity_v1"
RANGE_COLS=["range_asof","range_state","lower","upper","midpoint","width_pct","median_shift_fraction",
            "contained_closes","lower_visits","upper_visits","validation_lower","validation_upper","decision_close","location"]
SAMPLE_COLS=C.SAMPLE_COLS+RANGE_COLS
PATH_COLS=C.PATH_COLS+["center_seen_by","breach_seen_by","opposite_seen_by","center_vs_breach"]
SOURCES=("fixed","edge_extra")
CLASSES=("insufficient_history","flat","too_narrow","drift","uncontained","unstructured","structured")
LOCATIONS=("unavailable","lower","middle","upper","below","above")
COHORTS={"fixed":("all","structured_all","structured_middle","structured_edge","other_wide_edge"),
         "boundary":("all_near","wide_near","chop_wide_near","structured","other_wide_near")}
SIDES=("long","short")
digest=C.digest
mean=C.mean
median=C.median

def require_protocol(p):
    E.require(p["schema"]==VERSION,"unexpected range protocol")
    C.require_protocol(dict(p,schema=C.VERSION))
    expected=dict(range_primary_hours=6,range_weekly_seed=190430,range_weekly_draws=2000,range_step_seconds=3600,
        range_anchor_hours=12,range_validation_hours=12,range_freeze_lag_hours=1,range_zone_fraction=.20,
        range_min_width_pct=1.5,range_max_median_shift_fraction=.25,range_min_contained_closes=44,range_min_alternating_visits_per_side=2)
    E.require(all(p[k]==v for k,v in expected.items()),"range protocol changed")

def location(lo,hi,price,fraction):
    if price<lo:return "below"
    if price>hi:return "above"
    if price<=lo+(hi-lo)*fraction:return "lower"
    if price>=hi-(hi-lo)*fraction:return "upper"
    return "middle"

def range_features(p,closes,first,t):
    """At decision t freeze prior 24h of 15m closes one hour earlier.
    First 12h establish close-based boundaries, second 12h independently
    check containment/revisits; latest hour only supplies location."""
    E.require((t-first)%900==0 and 0<(t-first)//900<=len(closes),"invalid range clock")
    dc=closes[(t-first)//900-1];asof=t-p["range_freeze_lag_hours"]*3600
    i=(asof-first)//900;nA=p["range_anchor_hours"]*4;nV=p["range_validation_hours"]*4
    if i<nA+nV:return [asof,"insufficient_history"]+[None]*10+[dc,"unavailable"]
    a=closes[i-nA-nV:i-nV];b=closes[i-nV:i]
    lo=min(a);hi=max(a);mid=(lo+hi)/2;w=hi-lo
    if w<=0:return [asof,"flat",lo,hi,mid,0.0,None,None,None,None,None,None,dc,"unavailable"]
    width=100*w/mid;shift=abs(statistics.median(a)-statistics.median(b))/w
    contained=sum(lo<=v<=hi for v in b)
    z1=[location(lo,hi,v,p["range_zone_fraction"]) for v in a];z2=[location(lo,hi,v,p["range_zone_fraction"]) for v in b]
    visits=Counter();prior=None
    for z in z1+z2:
        if z in ("lower","upper") and z!=prior:visits[z]+=1;prior=z
    vl="lower" in z2;vu="upper" in z2
    if width<p["range_min_width_pct"]:state="too_narrow"
    elif shift>p["range_max_median_shift_fraction"]:state="drift"
    elif contained<p["range_min_contained_closes"]:state="uncontained"
    elif min(visits["lower"],visits["upper"])<p["range_min_alternating_visits_per_side"] or not (vl and vu):state="unstructured"
    else:state="structured"
    return [asof,state,lo,hi,mid,width,shift,contained,visits["lower"],visits["upper"],vl,vu,dc,location(lo,hi,dc,p["range_zone_fraction"])]

def side_for(s):return "long" if s["location"]=="lower" else "short" if s["location"]=="upper" else None

def range_paths(five,p,sid,t,s):
    """Existing raw price path + first center/boundary contact ordering.
    No simulated fills at these levels. Any event timestamp is observed-by
    candle close, including open gaps; open precedence within each bar."""
    side=side_for(s)
    if side is None:
        for raw in C.path_rows(five,p,sid,t):yield raw+[None]*4
        return
    low,high,mid=s["lower"],s["upper"],s["midpoint"]
    center=breach=opposite=None;first_touch="none";i=five.index(t);prev=0
    for raw in C.path_rows(five,p,sid,t):
        n=raw[1]*12
        for k in range(prev,n):
            o,hh,ll,_=five.bars[i+k];at=t+(k+1)*300
            if side=="long":
                oc=o>=mid;ob=o<low;c=hh>=mid;b=ll<low;opp=hh>=high
            else:
                oc=o<=mid;ob=o>high;c=ll<=mid;b=hh>high;opp=ll<=low
            if first_touch=="none":
                if oc:first_touch="center_first"
                elif ob:first_touch="breach_first"
                elif c and b:first_touch="ambiguous"
                elif c:first_touch="center_first"
                elif b:first_touch="breach_first"
            if c and center is None:center=at
            if b and breach is None:breach=at
            if opp and opposite is None:opposite=at
        yield raw+[center,breach,opposite,first_touch]
        prev=n

def net_returns(ref,c,h,p,side):
    sign=1 if side=="long" else -1
    gross=100*sign*(c/ref-1)
    base=100*E.price_ledger(ref,c,sign,ref,p["costs"]["base"])["net_r"]
    stress=100*E.price_ledger(ref,c,sign,ref,p["costs"]["stress"])["net_r"]
    carry=stress-p["carry_stress_bps_per_started_8h"]*math.ceil(h/8)/100
    return gross,base,stress,carry

def cohort(s,k,side):
    same=side_for(s)==side;structured=s["range_state"]=="structured"
    wide=s["width_pct"] is not None and s["width_pct"]>=1.5
    if k=="all":return True
    if k=="structured_all":return structured
    if k=="structured_middle":return structured and s["location"]=="middle"
    if k=="structured_edge":return structured and same
    if k=="all_near":return same
    if k=="wide_near":return same and wide
    if k=="chop_wide_near":return same and wide and s["hour_state"]=="chop"
    if k=="structured":return same and structured
    if k=="other_wide_edge" or k=="other_wide_near":return same and wide and not structured
    raise ValueError(k)

def metric(g):
    # (sample,h,gross,base,stress,carry,peer,own,mfe,mae,
    #  first raw price barrier, center, breach, opposite, order, open zone, center distance, breach distance)
    relevant=[x for x in g if x[14] is not None];n=len(g)
    return dict(n=n,weeks=len({D.week(x[0]["decision_t"]) for x in g}),
        mean_gross_pct=mean([x[2] for x in g]),mean_base_net_pct=mean([x[3] for x in g]),
        mean_stress_net_pct=mean([x[4] for x in g]),mean_stress_carry_pct=mean([x[5] for x in g]),
        median_base_net_pct=median([x[3] for x in g]),positive_base_fraction=mean([x[3]>0 for x in g]),
        mean_peer_excess_gross_pct=mean([x[2]-x[6] for x in g]),peer_beat_fraction=mean([x[2]>x[6] for x in g]),
        mean_own_week_excess_gross_pct=mean([x[2]-x[7] for x in g if x[7] is not None]),
        own_week_matched_n=sum(x[7] is not None for x in g),median_mfe_pct=median([x[8] for x in g]),median_mae_pct=median([x[9] for x in g]),
        barrier_counts=dict(Counter(x[10] for x in g)),boundary_path_n=len(relevant),
        center_touch_n=sum(x[11] is not None for x in relevant),breach_touch_n=sum(x[12] is not None for x in relevant),
        opposite_touch_n=sum(x[13] is not None for x in relevant),center_order_counts=dict(Counter(x[14] for x in relevant)),
        open_zone_counts=dict(Counter(x[15] for x in relevant)),median_center_distance_pct=median([x[16] for x in relevant]),
        median_breach_distance_pct=median([x[17] for x in relevant]))

def bootstrap(g,p,fn):
    return C.bootstrap(g,dict(p,directional_weekly_seed=p["range_weekly_seed"],directional_weekly_draws=p["range_weekly_draws"]),fn)

def summarize(samples,paths,panel,p):
    ss=[dict(zip(SAMPLE_COLS,r)) for r in samples];idx={s:i for i,s in enumerate(p["symbols"])}
    mp={(r[0],r[1]):r[2:] for r in panel};sums={k:math.fsum(v) for k,v in mp.items()}
    fixed=defaultdict(lambda:[0,0.]);fixed_value={}
    for row in paths:
        sid,h,ref,c=row[:4];s=ss[sid];sym=s["symbol"];t=s["decision_t"]
        if s["source"]!="fixed":continue
        gross=100*(c/ref-1);a=fixed[sym,D.week(t),h];a[0]+=1;a[1]+=gross;fixed_value[sym,t,h]=gross
    by=defaultdict(list)
    for row in paths:
        sid,h,ref,c,hi,lo,barrier,_=row[:8];ce,be,op,order=row[8:];s=ss[sid];sym=s["symbol"];t=s["decision_t"];edge=side_for(s)
        for side in SIDES:
            if s["source"]!="fixed" and edge!=side:continue
            sign=1 if side=="long" else -1
            gross,base,stress,carry=net_returns(ref,c,h,p,side)
            peer=sign*(sums[t,h]-mp[t,h][idx[sym]])/(len(idx)-1)
            n,total=fixed[sym,D.week(t),h];v=fixed_value.get((sym,t,h))
            if v is not None:n-=1;total-=v
            ctl=sign*total/n if n else None
            favorable=100*(hi/ref-1) if side=="long" else 100*(1-lo/ref)
            adverse=100*(1-lo/ref) if side=="long" else 100*(hi/ref-1)
            touch={"up_first":"favorable_first","down_first":"adverse_first"} if side=="long" else {"down_first":"favorable_first","up_first":"adverse_first"}
            if edge==side:
                oz=location(s["lower"],s["upper"],ref,p["range_zone_fraction"])
                cd=100*sign*(s["midpoint"]/ref-1);bd=100*sign*(1-(s["lower"] if side=="long" else s["upper"])/ref)
                x=(s,h,gross,base,stress,carry,peer,ctl,favorable,adverse,touch.get(barrier,barrier),ce,be,op,order,oz,cd,bd)
                by["boundary",side,h].append(x)
            else:x=(s,h,gross,base,stress,carry,peer,ctl,favorable,adverse,touch.get(barrier,barrier),None,None,None,None,None,None,None)
            if s["source"]=="fixed":by["fixed",side,h].append(x)
    result={};boots={};splits={};matches={}
    for side in SIDES:
        result[side]={}
        for pop in ("fixed","boundary"):
            result[side][pop]={}
            for h in p["directional_hours"]:
                g=by[pop,side,h];m={}
                for k in COHORTS[pop]:
                    chosen=[x for x in g if cohort(x[0],k,side)];v=metric(chosen)
                    v["base_net_pct_per_opportunity"]=sum(x[3] for x in chosen)/len(g) if g else None;m[k]=v
                result[side][pop][str(h)]=m
        for h in (p["range_primary_hours"],12):
            tag=side+"/"+str(h)+"h";g=by["boundary",side,h];a=[x for x in g if cohort(x[0],"structured",side)]
            boots[tag]={"primary_base_net_pct":bootstrap(a,p,lambda x:x[3]),
                "primary_peer_excess_gross_pct":bootstrap(a,p,lambda x:x[2]-x[6]),
                "primary_own_week_excess_gross_pct":bootstrap([x for x in a if x[7] is not None],p,lambda x:x[2]-x[7])}
            for k in ("all_near","wide_near","chop_wide_near","other_wide_near"):
                boots[tag]["structured_minus_"+k+"_per_opportunity"]=bootstrap(g,p,lambda x:x[3]*(int(cohort(x[0],"structured",side))-int(cohort(x[0],k,side))))
            other=defaultdict(list)
            for x in g:
                if cohort(x[0],"other_wide_near",side):other[x[0]["symbol"],D.week(x[0]["decision_t"])].append(x[3])
            matched=[(x[0],x[3]-mean(other[x[0]["symbol"],D.week(x[0]["decision_t"])])) for x in a if other[x[0]["symbol"],D.week(x[0]["decision_t"])]]
            matches[tag+"/same_symbol_week_structured_minus_other_wide_base"]=bootstrap(matched,p,lambda x:x[1])
            clock=defaultdict(list)
            for x in g:clock[x[0]["decision_t"]].append(x)
            pair=[]
            for b in clock.values():
                chosen=[x for x in b if cohort(x[0],"structured",side)];ctl=[x for x in b if cohort(x[0],"other_wide_near",side)]
                if chosen and ctl:
                    base=mean([x[2] for x in ctl]);pair.extend((x[0],x[2]-base) for x in chosen)
            matches[tag+"/same_clock_structured_minus_other_wide_gross"]=bootstrap(pair,p,lambda x:x[1])
            values=sorted(x[3] for x in a);trim=math.ceil(len(a)*.01)
            d=dict(trim_top_1pct_n=len(a)-trim,trim_top_1pct_mean_base_pct=mean(values[:-trim]) if trim else None)
            for k,fn in (("quarter",lambda s:V.quarter(s["decision_t"])),("symbol",lambda s:s["symbol"]),("macro",lambda s:s["macro"])):
                parts=defaultdict(list)
                for x in a:parts[fn(x[0])].append(x)
                d[k]={k2:metric(v) for k2,v in sorted(parts.items())}
            d["leave_one_symbol_out"]={s:metric([x for x in a if x[0]["symbol"]!=s]) for s in p["symbols"]}
            reason=defaultdict(list)
            for x in g:reason[x[0]["range_state"]].append(x)
            d["boundary_reason"]={k:metric(v) for k,v in sorted(reason.items())}
            splits[tag]=d
    return dict(cohorts=result,weekly_bootstrap=boots,matched=matches,dispersion=splits)

LIMITATIONS=[
 "All 2025 reused development; 6h primary for range reversion, 3/12/24h secondary. Fixed thresholds predeclared, not optimized.",
 "Range: prior 24h completed 15m closes frozen 1h before decision. First 12h define close-based min/max; second 12h check containment, median shift and both-sided revisits; alternating visits across both halves. Latest close only determines location. Missing lookback unavailable, not sideways.",
 "Structured requires width >=1.5% of midpoint, median shift <=25% width, >=44/48 validation closes inside, >=2 alternating visits each side and validation visits both. Close range ignores wick-only boundary touches; not proof of executable support/resistance.",
 "Every 4h fixed sample retained; extra hourly samples only if decision close inside an edge zone and not already on fixed grid. Boundary population includes both, once per symbol/clock. Long lower 20%, short upper 20%; controls include other wide ranges and fixed middle. Out-of-range observations are not breakout entries.",
 "Next-open to hypothetical completed horizon marks; positive edge only evidence of directional movement. Center/opposite touch and strict outer-boundary breach diagnostics, opening gaps precede extremes, same-bar ordering ambiguous. No actual stop/target or timeout.",
 "Same-clock leave-one-out equal-weight peer, same-symbol/week fixed and same-side wide-unstructured controls descriptive only; not tradable hedge or causal. Overlapping paths, common shocks and retrospective matched controls.",
 "6/3bps fee/slippage per side base, 6/6 stress; hypothetical extra adverse 5bps per started 8h for both directions (not actual funding). No leverage, portfolio risk, PF or drawdown.",
 "Full 24h paths, data and fixed sample/path/panel fingerprints must match prior research. Compact canonical close grid permits host replay of all range labels; audit still provisional for OHL discrepancies."
]

def run(p,reader=D.load):
    require_protocol(p)
    start,end=E.epoch(p["start"]),E.epoch(p["end"]);first=start-p["warmup_hours"]*3600;last=end-max(p["directional_hours"])*3600
    info,prices,contexts=D.context_read(p,start,end,reader);audit=D.data_audit(p,start,end,first,prices,reader)
    integrity=dict(macro=info,first_open=D.iso(first),end_exclusive=D.iso(end))
    r=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_data_audit",audit=audit,integrity=integrity,limitations=LIMITATIONS)
    if audit["status"]=="blocked":return r
    expected=p["reference"]["data"];changes=[]
    if info!=expected["macro"]:changes.append("macro_4h")
    for s in p["symbols"]:
        a=audit["by_symbol"][s];old=expected["local"][s]
        if any(a[k]!=old[k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")):changes.append(s)
    if changes:r.update(benchmark_status="blocked_reference_data_changed",reference_data_changes=changes);return r
    market={t:C.market_features(p,prices,t) for t in range(start,last+1,14400)}
    samples=[];paths=[];fixed_samples=[];fixed_paths=[];local={};prices5={};scans={};close_grids={}
    def add(five,hourly,s,t,src,range_row):
        sid=len(samples);core=C.features(p,hourly,market,contexts,s,t,src)
        row=[sid]+core+range_row;samples.append(row);x=dict(zip(SAMPLE_COLS,row))
        if src=="fixed":fixed_samples.append(core)
        for path in range_paths(five,p,sid,t,x):
            paths.append(path)
            if src=="fixed":fixed_paths.append([s,t]+path[1:len(C.PATH_COLS)])
    for s in p["symbols"]:
        print("D4.3.0 range screen "+s,file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,s,"5m",first,end-300),first,end,300,s+" replay")
        fifteen=E.aggregate_15m(five);hourly=V.hourly_series(fifteen);a=audit["by_symbol"][s]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],"canonical data changed")
        local[s]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,native_15m_sha256=a["native_15m_sha256"],five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        prices5[s]=(array("d",(b[0] for b in five.bars)),array("d",(b[3] for b in five.bars)))
        closes=[b[3] for b in fifteen.bars];close_grids[s]=closes
        scan=Counter()
        for t in range(start,last+1,p["range_step_seconds"]):
            rr=range_features(p,closes,first,t)
            scan["examined"]+=1;scan["state/"+rr[1]]+=1;scan["location/"+rr[-1]]+=1
            if (t-start)%p["fixed_step_seconds"]==0:add(five,hourly,s,t,"fixed",rr);scan["fixed"]+=1
            elif rr[-1] in ("lower","upper"):add(five,hourly,s,t,"edge_extra",rr);scan["edge_extra"]+=1
        scans[s]=dict(scan)
        del five,fifteen,hourly
    integrity["local"]=local
    clocks=sorted({row[3] for row in samples});panel=[]
    for t in clocks:
        i=(t-first)//300
        for h in p["directional_hours"]:
            j=i+h*12-1
            panel.append([t,h]+[100*(prices5[s][1][j]/prices5[s][0][i]-1) for s in p["symbols"]])
    del prices5
    fixed_panel=[row for row in panel if (row[0]-start)%p["fixed_step_seconds"]==0]
    parity=dict(fixed_samples=len(fixed_samples),fixed_samples_sha256=digest(fixed_samples),fixed_paths=len(fixed_paths),
                fixed_paths_sha256=digest(fixed_paths),fixed_panel_rows=len(fixed_panel),fixed_panel_sha256=digest(fixed_panel))
    r["reference_replay"]=parity
    if any(p["reference_d41c"][k]!=v for k,v in parity.items()):r["benchmark_status"]="blocked_reference_replay_mismatch";return r
    del fixed_samples,fixed_paths,fixed_panel
    counts=dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),
                source_counts=dict(Counter(row[1] for row in samples)),range_scan_by_symbol=scans)
    r.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",counts=counts,
        summary=summarize(samples,paths,panel,p),samples=dict(columns=SAMPLE_COLS,rows=samples),paths=dict(columns=PATH_COLS,rows=paths),
        market_panel=dict(columns=["decision_t","hours"]+p["symbols"],rows=panel),
        close_grid=dict(first_open=first,step=900,close_grid_sha256={s:digest(v) for s,v in close_grids.items()},by_symbol=close_grids))
    return r
