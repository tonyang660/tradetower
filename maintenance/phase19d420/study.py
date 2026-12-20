"""19D.4.2.0 independent downside and failed-relief-rally opportunity screen.
No order execution, cache or persistent state."""
from array import array
from collections import Counter,defaultdict
import math,statistics,sys
import event_engine as E
import data_contract as D
import v1_study as V
import v3_study as C

VERSION="phase19d420_short_opportunity_v1"
SOURCES=("fixed","rebound")
COHORTS={"fixed":("all","downtrend","downtrend_persistent","downtrend_weak","downtrend_persistent_weak"),
         "rebound":("all","failed_rebound","not_failed","failed_rebound_weak")}
PRIMARY={"fixed":"downtrend_persistent","rebound":"failed_rebound"}
# The frozen D4.1C columns are retained to establish exact same-clock parity.
# Their long-oriented rank/maturity/leader fields are provenance only.
EXTRA=["weak_rank","relative_weak","downside_persistent","prior_asof","prior_hour_state",
       "prior_hour_er","prior_market_asof","prior_past24_pct","prior_close","rebound_open",
       "rebound_high","rebound_low","rebound_close","rejection_close","failed_rebound"]
SAMPLE_COLS=C.SAMPLE_COLS+EXTRA
PATH_COLS=C.PATH_COLS
digest=C.digest
mean=C.mean
median=C.median

def require_protocol(p):
    E.require(p["schema"]==VERSION,"unexpected short protocol")
    old=dict(p,schema=C.VERSION)
    # C's locked source manifest is checked by runner, not by C.require_protocol.
    C.require_protocol(old)
    E.require(p["short_weekly_seed"]==190420 and p["short_weekly_draws"]==2000
              and p["rebound_step_seconds"]==3600 and p["rebound_prior_hours"]==2
              and p["weak_count"]==6 and p["carry_stress_bps_per_started_8h"]==5,"short protocol changed")

def weak_features(p,market):
    out={}
    for t,values in market.items():
        order=sorted(p["symbols"],key=lambda s:(values[s][2],s))
        out[t]={s:(i,i<=p["weak_count"] and values[s][2]<0 and values[s][2]<values[s][3],
                   values[s][0]<0 and values[s][1]<0) for i,s in enumerate(order,1)}
    return out

def rebound_evidence(p,hourly,market,s,t,qualifier=None):
    """All hourly attempts after PRIOR downtrend and negative 24h move.
    At t-2h the context is frozen; t-2h..t-1h is a relief candle;
    t-1h..t is the confirmation/control candle. All observed by t.
    No future outcome conditions, no automatic conversion to a short trade."""
    prior=t-7200; m=prior//14400*14400
    asof,state,er=(qualifier(prior) if qualifier else V.qualifier(hourly,p,prior+900))
    if state!="downtrend":return "not_prior_downtrend",None
    r24=market[m][s][2]
    if r24>=0:return "prior_24h_not_negative",None
    prev_c=hourly.bar(t-10800)[3]
    ro,rh,rl,rc=hourly.bar(t-7200)
    if not (rc>ro and rc>prev_c):return "no_relief_candle",None
    close=hourly.bar(t-3600)[3]
    return "eligible",[asof,state,er,m,r24,prev_c,ro,rh,rl,rc,close,close<rl]

def cohort(s,k):
    down=s["hour_state"]=="downtrend";persistent=s["downside_persistent"];weak=s["relative_weak"]
    if k=="all":return True
    if k=="downtrend":return down
    if k=="downtrend_persistent":return down and persistent
    if k=="downtrend_weak":return down and weak
    if k=="downtrend_persistent_weak":return down and persistent and weak
    if k=="failed_rebound":return s["failed_rebound"] is True
    if k=="not_failed":return s["failed_rebound"] is False
    if k=="failed_rebound_weak":return s["failed_rebound"] is True and weak
    raise ValueError("unknown cohort "+k)

def short_returns(ref,c,h,p):
    # Shorts use quote PnL per unit over initial reference not inverse return.
    gross=100*(1-c/ref)
    base=100*E.price_ledger(ref,c,-1,ref,p["costs"]["base"])["net_r"]
    stress=100*E.price_ledger(ref,c,-1,ref,p["costs"]["stress"])["net_r"]
    # Hypothetical adverse carry sensitivity on reference notional. Not actual
    # funding: the sign and settlement schedule are intentionally not modeled.
    carry=stress-p["carry_stress_bps_per_started_8h"]*math.ceil(h/8)/100
    return gross,base,stress,carry

def metric(g):
    # tuple: s, h, gross, base, stress, extra-carry, peer, own-week,
    # short MFE, short MAE, raw price barrier
    n=len(g);barriers=Counter({"favorable_first":0,"adverse_first":0,"ambiguous":0,"none":0})
    for x in g:barriers[{"down_first":"favorable_first","up_first":"adverse_first","ambiguous":"ambiguous","none":"none"}[x[10]]]+=1
    return dict(n=n,weeks=len({D.week(x[0]["decision_t"]) for x in g}),mean_gross_pct=mean([x[2] for x in g]),
        mean_base_net_pct=mean([x[3] for x in g]),mean_stress_net_pct=mean([x[4] for x in g]),
        mean_stress_carry_pct=mean([x[5] for x in g]),median_base_net_pct=median([x[3] for x in g]),
        positive_base_fraction=mean([x[3]>0 for x in g]),mean_peer_gross_pct=mean([x[6] for x in g]),
        mean_peer_excess_gross_pct=mean([x[2]-x[6] for x in g]),peer_beat_fraction=mean([x[2]>x[6] for x in g]),
        own_week_matched_n=sum(x[7] is not None for x in g),
        mean_own_week_excess_gross_pct=mean([x[2]-x[7] for x in g if x[7] is not None]),
        median_mfe_pct=median([x[8] for x in g]),median_mae_pct=median([x[9] for x in g]),barrier_counts=dict(barriers))

def bootstrap(g,p,value):
    return C.bootstrap(g,dict(p,directional_weekly_seed=p["short_weekly_seed"],directional_weekly_draws=p["short_weekly_draws"]),value)

def summarize(samples,paths,panel,p):
    ss=[dict(zip(SAMPLE_COLS,r)) for r in samples];idx={s:i for i,s in enumerate(p["symbols"])}
    mp={(r[0],r[1]):r[2:] for r in panel};sums={k:math.fsum(v) for k,v in mp.items()}
    fixed=defaultdict(lambda:[0,0.]);fixed_value={}
    for sid,h,ref,c,*_ in paths:
        s=ss[sid];sym=s["symbol"];t=s["decision_t"]
        if s["source"]!="fixed":continue
        g=100*(1-c/ref);a=fixed[sym,D.week(t),h];a[0]+=1;a[1]+=g
        fixed_value[sym,t,h]=g
    by=defaultdict(list)
    for sid,h,ref,c,hi,lo,barrier,_ in paths:
        s=ss[sid];sym=s["symbol"];t=s["decision_t"];gross,base,stress,carry=short_returns(ref,c,h,p)
        peer=-(sums[t,h]-mp[t,h][idx[sym]])/(len(idx)-1)
        n,total=fixed[sym,D.week(t),h];v=fixed_value.get((sym,t,h))
        if v is not None:n-=1;total-=v
        ctl=total/n if n else None
        by[s["source"],h].append((s,h,gross,base,stress,carry,peer,ctl,100*(1-lo/ref),100*(hi/ref-1),barrier))
    result={};boots={};splits={};h0=p["primary_hours"]
    for src in SOURCES:
        result[src]={}
        for h in p["directional_hours"]:
            g=by[src,h];m={}
            for k in COHORTS[src]:
                chosen=[x for x in g if cohort(x[0],k)]
                v=metric(chosen);v["base_net_pct_per_opportunity"]=sum(x[3] for x in chosen)/len(g) if g else None
                m[k]=v
            result[src][str(h)]=m
        # 12h predeclared, 24h secondary sensitivity. Compare nested gates
        # on common original opportunities; no-trade=0, not a portfolio return.
        for h in (h0,24):
            g=by[src,h];chosen=[x for x in g if cohort(x[0],PRIMARY[src])]
            tag=src+"/"+str(h)+"h"
            b={"primary_base_net_pct":bootstrap(chosen,p,lambda x:x[3]),
               "primary_peer_excess_gross_pct":bootstrap(chosen,p,lambda x:x[2]-x[6]),
               "primary_own_week_excess_gross_pct":bootstrap([x for x in chosen if x[7] is not None],p,lambda x:x[2]-x[7])}
            for k in COHORTS[src]:
                if k==PRIMARY[src]:continue
                b["primary_minus_"+k+"_per_opportunity"]=bootstrap(g,p,lambda x:x[3]*(int(cohort(x[0],PRIMARY[src]))-int(cohort(x[0],k))))
            boots[tag]=b
            sorted_net=sorted(x[3] for x in chosen);trim=math.ceil(len(chosen)*.01)
            d={"trim_top_1pct_n":len(chosen)-trim,"trim_top_1pct_mean_base_pct":mean(sorted_net[:-trim]) if trim else None}
            for name,fn in (("quarter",lambda s:V.quarter(s["decision_t"])),("symbol",lambda s:s["symbol"]),("macro",lambda s:s["macro"])):
                parts=defaultdict(list)
                for x in chosen:parts[fn(x[0])].append(x)
                d[name]={k:metric(v) for k,v in sorted(parts.items())}
            # Leave every symbol out, not just a particularly strong/weak one.
            d["leave_one_symbol_out"]={s:metric([x for x in chosen if x[0]["symbol"]!=s]) for s in p["symbols"]}
            if src=="fixed":
                d["downtrend_context"]={}
                parts=defaultdict(list)
                for x in g:
                    if x[0]["hour_state"]!="downtrend":continue
                    a=x[0]["past_prev12_pct"];b12=x[0]["past_recent12_pct"]
                    key="persistent_down" if a<0 and b12<0 else "emerging_down" if a>=0 and b12<0 else "weakening_down" if a<0 and b12>=0 else "nonnegative"
                    parts[key].append(x)
                d["downtrend_context"]={k:metric(v) for k,v in sorted(parts.items())}
            splits[tag]=d
    clock=defaultdict(list)
    for x in by["fixed",h0]:clock[x[0]["decision_t"]].append(x)
    matched=[]
    for _,g in clock.items():
        a=[x for x in g if cohort(x[0],PRIMARY["fixed"])];b=[x for x in g if not cohort(x[0],PRIMARY["fixed"])]
        if a and b:
            baseline=mean([x[2] for x in b])
            matched.extend((x[0],x[2]-baseline) for x in a)
    # Failure vs nonfailure within symbol/week, not a causal counterfactual.
    nonfailed=defaultdict(list)
    for x in by["rebound",h0]:
        if not x[0]["failed_rebound"]:nonfailed[x[0]["symbol"],D.week(x[0]["decision_t"])].append(x[3])
    matched_rebound=[]
    for x in by["rebound",h0]:
        if not x[0]["failed_rebound"]:continue
        other=nonfailed[x[0]["symbol"],D.week(x[0]["decision_t"])]
        if other:matched_rebound.append((x[0],x[3]-mean(other)))
    return dict(cohorts=result,weekly_bootstrap=boots,dispersion=splits,
                fixed_same_clock_primary_minus_nonprimary_gross_pct=bootstrap(matched,p,lambda x:x[1]),
                rebound_failed_minus_nonfailed_same_symbol_week_base_pct=bootstrap(matched_rebound,p,lambda x:x[1]))

LIMITATIONS=[
 "Entire 2025 is reused development. Primary 12h from intraday research scope; 3/6/24h secondary. Two predeclared families, no threshold search or strategy admission.",
 "Fixed primary = current 1h downtrend and both last completed 12h spans negative. Relative weakness is a nested comparator, not mandatory; lowest six trailing returns, negative return and negative excess.",
 "Rebound context frozen two hours before decision: prior downtrend and negative prior completed 24h return; relief candle closes above its open and prior close. Failure = the following completed hour closes below relief low. All eligible attempts including nonfailures retained.",
 "Gross short return = (reference minus terminal)/reference. Unchanged explicit two-sided fee/slippage; extra hypothetical stress carry = 5bps per started 8h on reference notional, not actual funding. No borrowing, liquidation, margin, leverage or tradable PF/DD.",
 "All paths from next open and hypothetical horizon marks; down barrier favorable, up adverse, same candle ambiguity not ordered. No real stop/target or timeout exits.",
 "Same-clock equal-weight peers exclude subject; not risk-adjusted alpha. Same-symbol/week fixed and failed/nonfailed comparisons retrospective, not deployable or causal; observations overlap and share shocks.",
 "Weekly cluster intervals, quarter/symbol/macro, trim and leave-one-symbol-out tests are descriptive, not independent validation or symbol exclusions.",
 "Full 24h path required; reference raw fixed samples, paths and panel must exactly match D4.1C alongside whole-universe OHLC audit. OHL disagreements provisional. No old long formations used as short signals.",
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
    weak=weak_features(p,market)
    samples=[];paths=[];fixed_samples=[];fixed_paths=[];local={};prices5={};scans={}
    def add(five,hourly,s,t,src,ev=None):
        sid=len(samples);core=C.features(p,hourly,market,contexts,s,t,src)
        samples.append([sid]+core+list(weak[t//14400*14400][s])+(ev if ev is not None else [None]*12))
        if src=="fixed":fixed_samples.append(core)
        for row in C.path_rows(five,p,sid,t):
            paths.append(row)
            if src=="fixed":fixed_paths.append([s,t]+row[1:])
    for s in p["symbols"]:
        print("D4.2.0 short screen "+s,file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,s,"5m",first,end-300),first,end,300,s+" replay")
        fifteen=E.aggregate_15m(five);hourly=V.hourly_series(fifteen);a=audit["by_symbol"][s]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],"canonical data changed")
        local[s]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,native_15m_sha256=a["native_15m_sha256"],five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        prices5[s]=(array("d",(b[0] for b in five.bars)),array("d",(b[3] for b in five.bars)))
        for t in range(start,last+1,p["fixed_step_seconds"]):add(five,hourly,s,t,"fixed")
        scan=Counter({"examined":0,"not_prior_downtrend":0,"prior_24h_not_negative":0,"no_relief_candle":0,"eligible":0,"failed":0,"not_failed":0})
        for t in range(start+7200,last+1,p["rebound_step_seconds"]):
            scan["examined"]+=1;reason,ev=rebound_evidence(p,hourly,market,s,t);scan[reason]+=1
            if ev is not None:
                scan["failed" if ev[-1] else "not_failed"]+=1
                add(five,hourly,s,t,"rebound",ev)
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
    if any(p["reference_d41c"][k]!=v for k,v in parity.items()):
        r["benchmark_status"]="blocked_reference_replay_mismatch";return r
    del fixed_samples,fixed_paths,fixed_panel
    counts=dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),distinct_clocks=len(clocks),
                source_counts=dict(Counter(row[1] for row in samples)),rebound_scan_by_symbol=scans)
    r.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",counts=counts,
             summary=summarize(samples,paths,panel,p),samples=dict(columns=SAMPLE_COLS,rows=samples),
             paths=dict(columns=PATH_COLS,rows=paths),market_panel=dict(columns=["decision_t","hours"]+p["symbols"],rows=panel))
    return r
