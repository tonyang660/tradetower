"""D4.4.0 frozen transition evidence and predictive classifier screen, no trading."""
from collections import Counter,defaultdict
import math,statistics,sys
import event_engine as E
import data_contract as D
import v1_study as V
import v3_study as C

VERSION="phase19d440_transition_opportunity_v1"
FAMILIES={
 "recovery_long":("negative_negative","up","long"),
 "bearish_resumption":("negative_positive","down","short"),
 "reversal_short":("positive_positive","down","short"),
 "bullish_resumption":("positive_negative","up","long"),
}
CONTEXTS=("negative_negative","negative_positive","positive_positive","positive_negative","flat_context","unavailable")
TRANS_COLS=["context_asof","context_first_pct","context_second_pct","context_state","impulse_pct","impulse_er","impulse_state","prior_decision_close","decision_close","context_origin_close","reference_close","reference_distance_pct","transition_family","peer_up_fraction","peer_down_fraction"]
SAMPLE_COLS=C.SAMPLE_COLS+TRANS_COLS
PATH_COLS=C.PATH_COLS # identical fixed path hash
COHORTS=("selected","context_only","context_without_impulse","impulse_only","impulse_other_context","all","legacy_clue")
digest=C.digest
mean=C.mean
median=C.median

def require_protocol(p):
    E.require(p["schema"]==VERSION,"unexpected transition protocol")
    C.require_protocol(dict(p,schema=C.VERSION))
    expected=dict(transition_step_seconds=14400,transition_context_hours=12,transition_lag_hours=4,transition_impulse_hours=4,
        transition_impulse_er_min=.35,transition_impulse_abs_pct_min=.5,transition_primary_hours=12,
        transition_forward_er_min=.35,transition_forward_abs_pct_min=1.0,transition_breadth_min=2/3,
        transition_weekly_seed=190440,transition_weekly_draws=2000)
    E.require(all(p[k]==v for k,v in expected.items()),"changed transition contract")
    E.require(p["carry_stress_bps_per_started_8h"]==5,"carry contract changed")

def er(xs):
    path=math.fsum(abs(b-a) for a,b in zip(xs,xs[1:]))
    return abs(xs[-1]-xs[0])/path if path else 0.

def label(ret,eff,min_ret,min_eff):
    if eff<min_eff or abs(ret)<min_ret:return "unresolved"
    return "up" if ret>0 else "down" if ret<0 else "unresolved"

def signed(v):return "positive" if v>0 else "negative" if v<0 else "flat"

def get(closes,first,t):
    E.require((t-first)%900==0 and 0<(t-first)//900<=len(closes),"invalid close clock")
    return closes[(t-first)//900-1]

def impulse(p,closes,first,t):
    a=t-p["transition_impulse_hours"]*3600
    xs=[get(closes,first,k) for k in range(a,t+1,3600)]
    r=100*(xs[-1]/xs[0]-1);eff=er(xs)
    return r,eff,label(r,eff,p["transition_impulse_abs_pct_min"],p["transition_impulse_er_min"]),xs[0],xs[-1]

def transition(p,closes,first,t):
    asof=t-p["transition_lag_hours"]*3600
    delta,eff,imp,a,b=impulse(p,closes,first,t)
    origin=asof-2*p["transition_context_hours"]*3600
    if origin<=first:
        return [asof,None,None,"unavailable",delta,eff,imp,a,b,None,None,None,None]
    mid=asof-p["transition_context_hours"]*3600
    o,m,q=(get(closes,first,z) for z in (origin,mid,asof))
    c1=100*(m/o-1);c2=100*(q/m-1)
    context=signed(c1)+"_"+signed(c2) if c1 and c2 else "flat_context"
    family=next((k for k,(c,d,_) in FAMILIES.items() if context==c and imp==d),None)
    # Price at start of recent 12h is predeclared reference, not a fitted MA.
    # Distance and later contact are descriptive, not an entry/exit rule.
    return [asof,c1,c2,context,delta,eff,imp,a,b,o,m,100*(b/m-1),family]

def feature_grid(p,grids,first,t):
    raw={s:transition(p,grids[s],first,t) for s in p["symbols"]}
    up=sum(x[4]>0 for x in raw.values());down=sum(x[4]<0 for x in raw.values())
    n=len(raw)-1
    return {s:v+[(up-int(v[4]>0))/n,(down-int(v[4]<0))/n] for s,v in raw.items()}

def realized(p,closes,first,t,h):
    xs=[get(closes,first,k) for k in range(t,t+h*3600+1,3600)]
    ret=100*(xs[-1]/xs[0]-1);eff=er(xs)
    return ret,eff,label(ret,eff,p["transition_forward_abs_pct_min"],p["transition_forward_er_min"])

def net_returns(ref,c,h,p,side):
    sign=1 if side=="long" else -1
    gross=100*sign*(c/ref-1)
    base=100*E.price_ledger(ref,c,sign,ref,p["costs"]["base"])["net_r"]
    stress=100*E.price_ledger(ref,c,sign,ref,p["costs"]["stress"])["net_r"]
    return gross,base,stress,stress-p["carry_stress_bps_per_started_8h"]*math.ceil(h/8)/100

def legacy(s,f):
    # Exact previously inspected descriptive clues (and symmetric mirrors).
    a=s["past_prev12_pct"];b=s["past_recent12_pct"];state=s["hour_state"]
    return {"recovery_long":a<=0 and b<=0 and state=="uptrend",
            "bearish_resumption":a<0 and b>=0 and state=="downtrend",
            "reversal_short":a>=0 and b>=0 and state=="downtrend",
            "bullish_resumption":a>0 and b<=0 and state=="uptrend"}[f]

def cohort(s,f,k):
    ctx,d,_=FAMILIES[f];same=s["context_state"]==ctx;imp=s["impulse_state"]==d
    if k=="legacy_clue":return legacy(s,f) # full fixed grid (preserve reference counts)
    if s["context_state"]=="unavailable":return False
    return {"selected":same and imp,"context_only":same,"context_without_impulse":same and not imp,
        "impulse_only":imp,"impulse_other_context":imp and not same,"all":True}[k]

def metric(g):
    # row: sample, horizon, gross, base, stress, carry, peer, own, MFE, MAE,
    # barrier, reference_contact, past distance direction, forward efficiency/label
    return dict(n=len(g),weeks=len({D.week(x[0]["decision_t"]) for x in g}),
        mean_gross_pct=mean([x[2] for x in g]),mean_base_net_pct=mean([x[3] for x in g]),
        mean_stress_net_pct=mean([x[4] for x in g]),mean_stress_carry_pct=mean([x[5] for x in g]),
        median_base_net_pct=median([x[3] for x in g]),positive_base_fraction=mean([x[3]>0 for x in g]),
        mean_peer_gross_pct=mean([x[6] for x in g]),mean_peer_excess_gross_pct=mean([x[2]-x[6] for x in g]),
        mean_own_week_excess_gross_pct=mean([x[2]-x[7] for x in g if x[7] is not None]),
        median_mfe_pct=median([x[8] for x in g]),median_mae_pct=median([x[9] for x in g]),
        barrier_counts=dict(Counter(x[10] for x in g)),
        reference_counts=dict(Counter(x[11] for x in g)),median_signed_reference_distance_pct=median([x[12] for x in g if x[12] is not None]),
        mean_forward_er=mean([x[13] for x in g]),forward_label_counts=dict(Counter(x[14] for x in g)))

def boot(g,p,fn):
    return C.bootstrap(g,dict(p,directional_weekly_seed=p["transition_weekly_seed"],directional_weekly_draws=p["transition_weekly_draws"]),fn)

def classifier_screen(ss,grids,first,p):
    """Evaluate prospective path forecasts, not true contemporaneous regime labels."""
    out={};prev={};trans=Counter()
    for s in ss:
        sym=s["symbol"];state=s["hour_state"]
        if sym in prev:trans[prev[sym]+"->"+state]+=1
        prev[sym]=state
    for h in (6,12,24):
        conf={k:Counter() for k in ("hour_state","raw_impulse_sign","qualified_impulse","transition")}
        outcomes=Counter();by_state=defaultdict(list)
        for s in ss:
            if s["context_state"]=="unavailable":continue
            ret,eff,y=realized(p,grids[s["symbol"]],first,s["decision_t"],h)
            outcomes[y]+=1;fam=s["transition_family"]
            pred={"hour_state":{"uptrend":"up","downtrend":"down"}.get(s["hour_state"],"unresolved"),
                  "raw_impulse_sign":"up" if s["impulse_pct"]>0 else "down" if s["impulse_pct"]<0 else "unresolved",
                  "qualified_impulse":s["impulse_state"],
                  "transition":FAMILIES[fam][1] if fam else "unresolved"}
            for k,v in pred.items():conf[k][v,y]+=1
            by_state[s["hour_state"]].append((ret,eff,y))
        total=sum(outcomes.values());models={}
        for k,m in conf.items():
            n=sum(m[a,b] for a in ("up","down") for b in ("up","down","unresolved"))
            models[k]=dict(matrix={a:{b:m[a,b] for b in ("up","down","unresolved")} for a in ("up","down","unresolved")},
                directional_n=n,coverage=n/total if total else None,
                directional_precision=(m["up","up"]+m["down","down"])/n if n else None,
                directional_recall=(m["up","up"]+m["down","down"])/(outcomes["up"]+outcomes["down"]) if outcomes["up"]+outcomes["down"] else None,
                opposite_fraction=(m["up","down"]+m["down","up"])/n if n else None)
        out[str(h)]=dict(n=total,realized_counts=dict(outcomes),models=models,
            by_hour_state={k:dict(n=len(v),mean_return_pct=mean([x[0] for x in v]),mean_efficiency=mean([x[1] for x in v]),realized_counts=dict(Counter(x[2] for x in v))) for k,v in sorted(by_state.items())})
    return dict(future_path=out,past_hour_state_transition_counts=dict(trans))

def summarize(samples,paths,panel,grids,first,p):
    ss=[dict(zip(SAMPLE_COLS,r)) for r in samples];ix={s:i for i,s in enumerate(p["symbols"])}
    mp={(r[0],r[1]):r[2:] for r in panel};sums={k:math.fsum(v) for k,v in mp.items()}
    weekly=defaultdict(lambda:[0,0.])
    for sid,h,ref,c,*_ in paths:
        s=ss[sid];a=weekly[s["symbol"],D.week(s["decision_t"]),h];a[0]+=1;a[1]+=100*(c/ref-1)
    by=defaultdict(list)
    for sid,h,ref,c,hi,lo,barrier,_ in paths:
        s=ss[sid];t=s["decision_t"];sym=s["symbol"];raw=100*(c/ref-1)
        peer=(sums[t,h]-mp[t,h][ix[sym]])/(len(ix)-1)
        n,v=weekly[sym,D.week(t),h];own=(v-raw)/(n-1) if n>1 else None
        _,fe,fy=realized(p,grids[sym],first,t,h)
        for side,sign in (("long",1),("short",-1)):
            gross,base,stress,carry=net_returns(ref,c,h,p,side)
            z=s["reference_close"];distance=100*sign*(z/ref-1) if z is not None else None
            contact="unavailable" if z is None else "not_ahead_at_open" if distance<=0 else "touched" if (hi>=z if sign==1 else lo<=z) else "not_touched"
            m={"up_first":"favorable_first","down_first":"adverse_first"} if sign==1 else {"down_first":"favorable_first","up_first":"adverse_first"}
            by[side,h].append((s,h,gross,base,stress,carry,sign*peer,None if own is None else sign*own,
                100*(hi/ref-1) if sign==1 else 100*(1-lo/ref),100*(1-lo/ref) if sign==1 else 100*(hi/ref-1),m.get(barrier,barrier),contact,distance,fe,fy))
    out={};boots={};disp={};matches={}
    for f,(_,direction,side) in FAMILIES.items():
        out[f]={}
        for h in p["directional_hours"]:
            g=by[side,h];groups={k:[x for x in g if cohort(x[0],f,k)] for k in COHORTS}
            out[f][str(h)]={k:metric(v) for k,v in groups.items()}
            if h!=p["transition_primary_hours"]:continue
            a=groups["selected"];tag=f
            boots[tag]={name:boot(a,p,fn) for name,fn in (("base_net_pct",lambda x:x[3]),("stress_carry_pct",lambda x:x[5]),("peer_excess_gross_pct",lambda x:x[2]-x[6]))}
            # Match by own symbol/week and common clock to distinguish selected
            # transition from same context without impulse and same impulse elsewhere.
            for cname in ("context_without_impulse","impulse_other_context"):
                ctl=groups[cname];own_ctl=defaultdict(list);clock_ctl=defaultdict(list)
                for x in ctl:
                    s=x[0];own_ctl[s["symbol"],D.week(s["decision_t"])].append(x[3]);clock_ctl[s["decision_t"]].append(x[2])
                for label0,lookup,key,idx0 in (("same_symbol_week_base",own_ctl,lambda s:(s["symbol"],D.week(s["decision_t"])),3),("same_clock_gross",clock_ctl,lambda s:s["decision_t"],2)):
                    pair=[(x[0],x[idx0]-mean(lookup[key(x[0])])) for x in a if lookup[key(x[0])]]
                    matches[tag+"/"+cname+"/"+label0]=boot(pair,p,lambda x:x[1])
            vals=sorted(x[3] for x in a);trim=math.ceil(len(vals)*.01)
            d=dict(trim_top_1pct_n=len(vals)-trim,trim_top_1pct_mean_base_pct=mean(vals[:-trim]) if trim else None)
            for k,fn in (("quarter",lambda s:V.quarter(s["decision_t"])),("symbol",lambda s:s["symbol"]),("macro",lambda s:s["macro"]),
                         ("peer_breadth",lambda s:"broad" if s["peer_up_fraction" if direction=="up" else "peer_down_fraction"]>=p["transition_breadth_min"] else "not_broad"),
                         ("hour_state",lambda s:s["hour_state"])):
                parts=defaultdict(list)
                for x in a:parts[fn(x[0])].append(x)
                d[k]={z:metric(v) for z,v in sorted(parts.items())}
            d["leave_one_symbol_out"]={s:metric([x for x in a if x[0]["symbol"]!=s]) for s in p["symbols"]}
            disp[tag]=d
    return dict(cohorts=out,weekly_bootstrap=boots,matched=matches,dispersion=disp,classifier=classifier_screen(ss,grids,first,p))

LIMITATIONS=[
 "All 2025 reused development, including legacy clues; 12h primary, 3/6/24h secondary. No new holdout or parameter search.",
 "Forecastable future path is not ground truth for current regime. Classifier screen uses future 1h closes, absolute 1% displacement and ER >=0.35, unresolved otherwise; unresolved is NOT chop or range.",
 "Context is two nonoverlapping 12h returns ending t-4h; impulse is four completed 1h increments ending t, >=0.5% absolute return and ER >=0.35. Early unavailable context retained in fixed reference, excluded from new cohorts.",
 "Direction categories strictly positive/negative; exactly flat context neither. Fixed 4h clocks are observations, not trade entries, and can overlap.",
 "Reference is close at end of first context half (t-16h); touch based on full path extremes only if reference is ahead at next open; not a target or trading rule; no event ordering versus stop from this contact.",
 "Legacy descriptive clues reproduced at same fixed clocks (not new independent tests). Leave-one-out peer current impulse breadth is descriptive, not a filter. Same-symbol/week and same-clock matched contrasts retrospective, not causal.",
 "Next-open to fully closed horizon marks with 6/3bps fee/slippage per side base, 6/6 stress and hypothetical adverse carry 5bps per started 8h, not historical funding. No leverage, PF, DD, orders, stop/target or timeout.",
 "Raw 5m canonical audit and exact prior fixed sample/path/panel fingerprints; OHL disagreements provisional. Host replays transitions and future labels from close grid but not raw within-5m order."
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
    clocks=list(range(start,last+1,p["fixed_step_seconds"]));market={t:C.market_features(p,prices,t) for t in clocks}
    samples=[];paths=[];fixed_samples=[];fixed_paths=[];local={};close_grids={};panel_values=defaultdict(list)
    for s in p["symbols"]:
        print("D4.4.0 transition screen "+s,file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,s,"5m",first,end-300),first,end,300,s+" replay")
        fifteen=E.aggregate_15m(five);hourly=V.hourly_series(fifteen);a=audit["by_symbol"][s]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],"canonical data changed")
        local[s]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,native_15m_sha256=a["native_15m_sha256"],five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        close_grids[s]=[b[3] for b in fifteen.bars]
        for t in clocks:
            sid=len(samples);core=C.features(p,hourly,market,contexts,s,t,"fixed");samples.append([sid]+core);fixed_samples.append(core)
            for path in C.path_rows(five,p,sid,t):
                paths.append(path);fixed_paths.append([s,t]+path[1:])
                panel_values[t,path[1]].append(100*(path[3]/path[2]-1))
        del five,fifteen,hourly
    integrity["local"]=local
    panel=[[t,h]+panel_values[t,h] for t in clocks for h in p["directional_hours"]]
    parity=dict(fixed_samples=len(fixed_samples),fixed_samples_sha256=digest(fixed_samples),fixed_paths=len(fixed_paths),fixed_paths_sha256=digest(fixed_paths),fixed_panel_rows=len(panel),fixed_panel_sha256=digest(panel))
    r["reference_replay"]=parity
    if any(p["reference_d41c"][k]!=v for k,v in parity.items()):r["benchmark_status"]="blocked_reference_replay_mismatch";return r
    del fixed_samples,fixed_paths,panel_values
    extra={t:feature_grid(p,close_grids,first,t) for t in clocks}
    for row in samples:row.extend(extra[row[3]][row[2]])
    counts=dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),
        contexts=dict(Counter(row[SAMPLE_COLS.index("context_state")] for row in samples)),
        impulses=dict(Counter(row[SAMPLE_COLS.index("impulse_state")] for row in samples)),
        families=dict(Counter(row[SAMPLE_COLS.index("transition_family")] or "none" for row in samples)))
    r.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",counts=counts,
        summary=summarize(samples,paths,panel,close_grids,first,p),samples=dict(columns=SAMPLE_COLS,rows=samples),paths=dict(columns=PATH_COLS,rows=paths),
        market_panel=dict(columns=["decision_t","hours"]+p["symbols"],rows=panel),
        close_grid=dict(first_open=first,step=900,close_grid_sha256={s:digest(v) for s,v in close_grids.items()},by_symbol=close_grids))
    return r
