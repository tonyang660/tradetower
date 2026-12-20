"""D4.1C read-only directional evidence, not executable trades or timed exits."""
from array import array
from collections import defaultdict,Counter
import math,random,statistics,sys
import event_engine as E
import data_contract as D
import v1_study as V
import v2_study as B

VERSION="phase19d41c_directional_opportunity_v1"
SOURCES=("fixed","stabilize","reclaim","random")
COHORTS=("all","uptrend","uptrend_persistent","uptrend_leader","primary","formation_uptrend")
PRIMARY="primary"
SAMPLE_COLS=["sample_id","source","symbol","decision_t","formation_id","formation_regime",
             "hour_asof","hour_state","hour_er","market_asof","macro","past_prev12_pct","past_recent12_pct",
             "past24_pct","peer_past24_pct","rank","maturity","leader"]
PATH_COLS=["sample_id","hours","reference_open","terminal_close","max_high","min_low","first_barrier","barrier_observed_by"]
SIGNAL_COLS=["opportunity_id","regime","stabilize_t","reclaim_t","random_t"]
def digest(rows):return B.digest(rows)

def require_protocol(p):
    E.require(p["schema"]==VERSION,"unexpected directional protocol")
    B.require_protocol(dict(p,schema="phase19d41b_structural_trend_long_protocol_v1"))
    E.require(p["directional_hours"]==[3,6,12,24] and p["primary_hours"]==12
              and p["fixed_step_seconds"]==14400 and p["relative_strength_hours"]==24 and p["leader_count"]==6
              and p["barrier_pct"]==1.0 and p["directional_weekly_seed"]==190415
              and p["directional_weekly_draws"]==2000,"directional protocol changed")

def maturity(a,b):
    if a>0 and b>0:return "persistent"
    if a<=0 and b>0:return "emerging"
    if a>0 and b<=0:return "weakening"
    return "nonpositive"

def market_features(p,prices,t):
    """All closes available at UTC 4h as-of. Equal-weight leave-one-out.
    Ranking on absolute 24h return is equivalent to rank on excess over
    leave-one-out peer mean at the same clock; tie resolved by symbol."""
    a={s:100*(prices[s][t-12*3600]/prices[s][t-24*3600]-1) for s in p["symbols"]}
    b={s:100*(prices[s][t]/prices[s][t-12*3600]-1) for s in p["symbols"]}
    c={s:100*(prices[s][t]/prices[s][t-24*3600]-1) for s in p["symbols"]}
    order=sorted(c,key=lambda s:(-c[s],s));out={}
    for i,s in enumerate(order,1):
        peer=statistics.fmean(c[x] for x in p["symbols"] if x!=s)
        out[s]=(a[s],b[s],c[s],peer,i,maturity(a[s],b[s]),i<=p["leader_count"] and c[s]>0 and c[s]>peer)
    return out

def features(p,hourly,market,contexts,s,t,source,formation_id=None,formation_regime=None):
    # V1 qualifier expects formation close; +900 makes its pre-bar cutoff
    # equal floor(t/1h). It reads strictly completed hourly bars as of t.
    asof,state,er=V.qualifier(hourly,p,t+900);m=t//14400*14400
    a,b,c,peer,rank,mat,leader=market[m][s]
    return [source,s,t,formation_id,formation_regime,asof,state,er,m,contexts[m]["btc7_breadth7"],a,b,c,peer,rank,mat,leader]

def path_rows(five,p,sid,t):
    """Full forward path from next open. Symmetric +/-1% barrier is only a
    diagnostic, no actual stop/target. First open gap precedes bar extremes;
    if both thresholds touch in one bar, ordering is unknown."""
    i=five.index(t);ref=five.bars[i][0];hi=lo=ref
    up=ref*(1+p["barrier_pct"]/100);down=ref*(1-p["barrier_pct"]/100)
    state="none";observed=None;j=0
    for h in p["directional_hours"]:
        n=h*12
        E.require(i+n<=len(five.bars),"path crosses available time")
        for k in range(j,n):
            o,hh,ll,c=five.bars[i+k];hi=max(hi,hh);lo=min(lo,ll)
            if state=="none":
                if o>=up:state="up_first"
                elif o<=down:state="down_first"
                elif hh>=up and ll<=down:state="ambiguous"
                elif hh>=up:state="up_first"
                elif ll<=down:state="down_first"
                if state!="none":observed=t+(k+1)*300
        yield [sid,h,ref,five.bars[i+n-1][3],hi,lo,state,observed]
        j=n

def prior_diag_row(sample,row,p):
    sid,h,ref,c,hi,lo,_,_=row
    return [sample["formation_id"],sample["source"],sample["decision_t"],h,ref,c,hi,lo,
            100*(c/ref-1),100*E.price_ledger(ref,c,1,ref,p["costs"]["base"])["net_r"],
            100*(hi/ref-1),100*(1-lo/ref)]

def cohort(s,name):
    up=s["hour_state"]=="uptrend";persistent=s["maturity"]=="persistent";leader=s["leader"]
    if name=="all":return True
    if name=="uptrend":return up
    if name=="uptrend_persistent":return up and persistent
    if name=="uptrend_leader":return up and leader
    if name=="primary":return up and persistent and leader
    if name=="formation_uptrend":return s["formation_regime"]=="uptrend"
    raise ValueError("unknown cohort")

def mean(x):return statistics.fmean(x) if x else None
def median(x):return statistics.median(x) if x else None

def metric(g):
    # g tuples: (sample, h, gross, base, stress, peer, same-week own control,
    # MFE, MAE, first barrier). All values percentages except sample/state.
    return dict(n=len(g),weeks=len({D.week(x[0]["decision_t"]) for x in g}),
                mean_gross_pct=mean([x[2] for x in g]),mean_base_net_pct=mean([x[3] for x in g]),
                mean_stress_net_pct=mean([x[4] for x in g]),median_base_net_pct=median([x[3] for x in g]),
                positive_base_fraction=mean([x[3]>0 for x in g]),
                mean_peer_gross_pct=mean([x[5] for x in g]),
                mean_peer_excess_gross_pct=mean([x[2]-x[5] for x in g]),peer_beat_fraction=mean([x[2]>x[5] for x in g]),
                own_week_matched_n=sum(x[6] is not None for x in g),
                mean_own_week_excess_gross_pct=mean([x[2]-x[6] for x in g if x[6] is not None]),
                median_mfe_pct=median([x[7] for x in g]),median_mae_pct=median([x[8] for x in g]),
                barrier_counts=dict(Counter(x[9] for x in g)))

def bootstrap(g,p,value):
    blocks=defaultdict(lambda:[0,0.])
    for x in g:
        r=blocks[D.week(x[0]["decision_t"])];r[0]+=1;r[1]+=value(x)
    keys=sorted(blocks);n=sum(x[0] for x in blocks.values())
    if not n:return dict(n=0,weeks=0,mean=None,p025=None,p975=None)
    rng=random.Random(p["directional_weekly_seed"]);draws=[]
    for _ in range(p["directional_weekly_draws"]):
        w=rng.choices(keys,k=len(keys));draws.append(sum(blocks[k][1] for k in w)/sum(blocks[k][0] for k in w))
    return dict(n=n,weeks=len(keys),mean=sum(x[1] for x in blocks.values())/n,p025=D.quantile(draws,.025),p975=D.quantile(draws,.975))

def summarize(samples,paths,panel,p):
    """Deterministic summaries from compact artifact rows, independently
    recomputable without executing a strategy. Peer returns share t/h.
    Same-symbol/week fixed controls are retrospective descriptive references."""
    ss=[dict(zip(SAMPLE_COLS,r)) for r in samples]
    nsy=len(p["symbols"]);symindex={s:i for i,s in enumerate(p["symbols"])}
    panel_map={(r[0],r[1]):r[2:] for r in panel}
    sums={key:math.fsum(vals) for key,vals in panel_map.items()}
    fixed=defaultdict(lambda:[0,0.]);fixed_value={}
    for sid,h,ref,c,*_ in paths:
        s=ss[sid]
        if s["source"]!="fixed":continue
        g=100*(c/ref-1);key=(s["symbol"],D.week(s["decision_t"]),h)
        a=fixed[key];a[0]+=1;a[1]+=g
        fixed_value[(s["symbol"],s["decision_t"],h)]=g
    by=defaultdict(list)
    for sid,h,ref,c,hi,lo,barrier,_ in paths:
        s=ss[sid];t=s["decision_t"];sym=s["symbol"];g=100*(c/ref-1)
        # Percentage not R; reference price used as denominator in unchanged ledger.
        base=100*E.price_ledger(ref,c,1,ref,p["costs"]["base"])["net_r"]
        stress=100*E.price_ledger(ref,c,1,ref,p["costs"]["stress"])["net_r"]
        peer=(sums[t,h]-panel_map[t,h][symindex[sym]])/(nsy-1)
        k=(sym,D.week(t),h);n,v=fixed[k];own=fixed_value.get((sym,t,h))
        if own is not None:n-=1;v-=own
        ctl=v/n if n else None
        by[s["source"],h].append((s,h,g,base,stress,peer,ctl,100*(hi/ref-1),100*(1-lo/ref),barrier))
    result={};boot={};splits={};h0=p["primary_hours"]
    for source in SOURCES:
        result[source]={}
        for h in p["directional_hours"]:
            g=by[source,h]
            result[source][str(h)]={k:metric([x for x in g if cohort(x[0],k)]) for k in COHORTS}
            # Policy result is a hypothetical diagnostic per original opportunity,
            # not aggregate portfolio return or actual fixed-time exit strategy.
            for k in COHORTS:
                a=result[source][str(h)][k]
                a["base_net_pct_per_opportunity"]=sum(x[3] for x in g if cohort(x[0],k))/len(g) if g else None
        g=by[source,h0];selected=[x for x in g if cohort(x[0],"primary")]
        boot[source]={"primary_base_net_pct":bootstrap(selected,p,lambda x:x[3]),
                      "primary_peer_excess_gross_pct":bootstrap(selected,p,lambda x:x[2]-x[5]),
                      "primary_own_week_excess_gross_pct":bootstrap([x for x in selected if x[6] is not None],p,lambda x:x[2]-x[6])}
        for name in ("all","uptrend","uptrend_persistent","uptrend_leader"):
            boot[source]["primary_minus_"+name+"_per_opportunity"]=bootstrap(g,p,lambda x:x[3]*(int(cohort(x[0],"primary"))-int(cohort(x[0],name))))
        pos=sorted(x[3] for x in selected);trim=math.ceil(len(pos)*.01)
        splits[source]={"primary_trim_top_1pct_n":len(pos)-trim,"primary_trim_top_1pct_mean_base_pct":mean(pos[:-trim]) if trim else None}
        for name,fn in (("quarter",lambda s:V.quarter(s["decision_t"])),("symbol",lambda s:s["symbol"]),("macro",lambda s:s["macro"])):
            parts=defaultdict(list)
            for x in selected:parts[fn(x[0])].append(x)
            splits[source]["primary_"+name]={k:metric(v) for k,v in sorted(parts.items())}
        for name,fn in (("maturity",lambda s:s["maturity"]),("rank_tercile",lambda s:str((s["rank"]-1)//p["leader_count"]+1))):
            parts=defaultdict(list)
            for x in g:
                if cohort(x[0],"uptrend"):parts[fn(x[0])].append(x)
            splits[source]["uptrend_"+name]={k:metric(v) for k,v in sorted(parts.items())}
    # Fixed-clock cross-sectional contrast matched at the *same* 4h start and
    # terminal clock, against nonselected assets. Weight by selected count.
    clock=defaultdict(list)
    for x in by["fixed",h0]:clock[x[0]["decision_t"]].append(x)
    matched=[]
    for t,g in clock.items():
        chosen=[x for x in g if cohort(x[0],"primary")];other=[x for x in g if not cohort(x[0],"primary")]
        if chosen and other:
            baseline=mean([x[2] for x in other])
            for x in chosen:matched.append((x[0],x[2]-baseline))
    return dict(cohorts=result,weekly_bootstrap_12h=boot,dispersion_12h=splits,
                fixed_same_clock_primary_minus_nonprimary_gross_pct=bootstrap(matched,p,lambda x:x[1]))

LIMITATIONS=[
    "2025 is reused development data, and the 12h primary horizon was motivated by D4.1B. No unseen validation or strategy admission.",
    "Fixed UTC 4h grid, equal-weight 18-asset cohort; 3/6/12/24h are hypothetical forward marks, not position exits. No real trades, PnL, R, PF, portfolio drawdown, funding, leverage or risk sizing.",
    "Current 1h structure is strictly completed as of decision; 4h returns known as of last closed 4h. Persistent/emerging/weakening labels are sign-based proxies, not verified trend maturity.",
    "Primary = current hourly uptrend, two positive successive 12h subperiods, and positive 24h return/excess in top six ranks. No optimizations; tie-break lexical symbol.",
    "Market-relative difference is an equal-weight same-clock return comparison to the other 17 assets, not risk-adjusted alpha or a tradable hedge. Same-symbol/week fixed controls exclude the exact sample but use retrospective within-week outcomes; descriptive only, potentially overlapping.",
    "Event signals reconstructed causally from frozen D4.1B. Formation-uptrend cohort is separate from current uptrend; event subset is conditional on prior path. Full 24h window required, tail signals excluded; 24h from signal differs from D4.1B formation observation cap.",
    "Symmetric +/-1% barrier order is price-path evidence only; gaps at open precede ranges; both thresholds within one bar ambiguous. No stop-loss/target execution.",
    "Weekly cluster intervals and top-1%-winner exclusion are descriptive sensitivity, not statistical validation; substantial common-market dependence and overlapping outcomes.",
    "Prior data and event clocks/overlapping 3/6/12h diagnostics must fingerprint-match. OHL disagreements provisional, strict close and grid audit unchanged.",
]

def run(p,reader=D.load):
    require_protocol(p)
    start,end=E.epoch(p["start"]),E.epoch(p["end"]);first=start-p["warmup_hours"]*3600;last=end-max(p["directional_hours"])*3600
    info,prices,contexts=D.context_read(p,start,end,reader);audit=D.data_audit(p,start,end,first,prices,reader)
    integrity=dict(macro=info,first_open=D.iso(first),end_exclusive=D.iso(end))
    result=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_data_audit",audit=audit,integrity=integrity,limitations=LIMITATIONS)
    if audit["status"]=="blocked":return result
    expected=p["reference"]["data"];changes=[]
    if info!=expected["macro"]:changes.append("macro_4h")
    for s in p["symbols"]:
        a=audit["by_symbol"][s];old=expected["local"][s]
        if any(a[k]!=old[k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")):changes.append(s)
    if changes:
        result.update(benchmark_status="blocked_reference_data_changed",reference_data_changes=changes);return result
    market={t:market_features(p,prices,t) for t in range(start,last+1,14400)}
    samples=[];paths=[];signal_rows=[];common=[];local={};prices5={};excluded=Counter()
    def add(five,hourly,s,t,source,oid=None,regime=None):
        sid=len(samples);sample=[sid]+features(p,hourly,market,contexts,s,t,source,oid,regime)
        samples.append(sample);ss=dict(zip(SAMPLE_COLS,sample))
        for row in path_rows(five,p,sid,t):
            paths.append(row)
            if source!="fixed" and row[1] in (3,6,12):common.append(prior_diag_row(ss,row,p))
    for s in p["symbols"]:
        print("D4.1C replay "+s,file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,s,"5m",first,end-300),first,end,300,s+" replay")
        fifteen=E.aggregate_15m(five);hourly=V.hourly_series(fifteen);a=audit["by_symbol"][s]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],"canonical data changed after audit")
        local[s]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,native_15m_sha256=a["native_15m_sha256"],
                      five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        prices5[s]=(array("d",(b[0] for b in five.bars)),array("d",(b[3] for b in five.bars)))
        for t in range(start,last+1,p["fixed_step_seconds"]):add(five,hourly,s,t,"fixed")
        for op in V.formations(fifteen,hourly,p,start,end,contexts,s):
            B.path_setup(five,hourly,p,op)
            signal_rows.append([op.get(k) for k in SIGNAL_COLS])
            for sig in B.SIGNALS:
                t=op.get(sig+"_t")
                if t is None:continue
                if t>last:excluded[sig]+=1;continue
                add(five,hourly,s,t,sig,op["opportunity_id"],op["regime"])
        del five,fifteen,hourly
    integrity["local"]=local
    parity=dict(signal_rows_sha256=digest(signal_rows),signal_rows=len(signal_rows),
                common_diagnostics_sha256=digest(common),common_diagnostics_rows=len(common))
    result["reference_replay"]=parity
    if any(p["reference_v2"][k]!=v for k,v in parity.items()):
        result["benchmark_status"]="blocked_reference_replay_mismatch";return result
    del common
    # All assets, synchronized at every unique sample clock and horizon. Use
    # compact open/close arrays; raw OHLC of only one symbol at a time.
    clocks=sorted({r[3] for r in samples});panel=[]
    for t in clocks:
        i=(t-first)//300
        for h in p["directional_hours"]:
            j=i+h*12-1
            panel.append([t,h]+[100*(prices5[s][1][j]/prices5[s][0][i]-1) for s in p["symbols"]])
    del prices5
    counts=dict(samples=len(samples),paths=len(paths),market_panel_rows=len(panel),
                source_counts=dict(Counter(r[1] for r in samples)),excluded_tail_signals=dict(excluded),distinct_clocks=len(clocks))
    result.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",counts=counts,
                  summary=summarize(samples,paths,panel,p),
                  samples=dict(columns=SAMPLE_COLS,rows=samples),paths=dict(columns=PATH_COLS,rows=paths),
                  market_panel=dict(columns=["decision_t","hours"]+p["symbols"],rows=panel),
                  signal_reference=dict(columns=SIGNAL_COLS,rows=signal_rows))
    return result
