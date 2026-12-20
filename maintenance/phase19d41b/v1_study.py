"""D4.1: frozen, independent long strategy hypotheses; no production execution."""
from collections import Counter, defaultdict
import hashlib, math, random, sys
import event_engine as E
import data_contract as D
import frozen_local as L
import frozen_macro as M

VERSION = "phase19d41_trend_long_v1"
ARMS = ("impulse_immediate", "pullback_immediate", "pullback_random", "reclaim_all", "trend_reclaim")
SCENARIOS = D.SCENARIOS
LEDGER_COLS = ["status","entry_fill","exit_fill_or_mark","gross_r","slip_r","fee_r","net_r","optimistic_if_ambiguous_net_r"]
OP_COLS = ["opportunity_id","symbol","setup_t","deadline","regime_asof","regime","hourly_er",
           "legacy_d3_state","macro","macro_asof","setup_atr","setup_close","swing_low","swing_high",
           "pullback_status","pullback_t","pullback_close","pullback_low","stop","target",
           "random_delay_bars","random_status","random_t","reclaim_status","reclaim_t"]
EV_COLS = ["opportunity_id","arm","status","decision_t","entry_t","decision_reference","planned_reward_r",
           "planned_cost_r","entry_reference","open_reward_r","open_cost_r","stop","target","nominal_risk_price",
           "nominal_risk_pct","exit_bar_open","exit_observed_by","exit_timing","raw_exit","ambiguous","mfe_r","mae_r"]

def require_protocol(p):
    E.require(p["schema"]=="phase19d41_trend_long_protocol_v1" and p["role"]=="development_hypothesis_not_holdout"
              and p["dataset_id"]==1 and tuple(p["symbols"])==D.SYMBOLS, "unexpected cohort")
    E.require((p["start"],p["end"])==("2025-01-01T00:00:00+00:00","2026-01-01T00:00:00+00:00"),"unexpected development window")
    expected=dict(warmup_hours=12,observation_hours=24,formation_lookback_15m=8,formation_cooldown_hours=3,
                  regime_hour_bars=8,regime_efficiency_min=.35,pullback_window_bars=24,
                  pullback_min_fraction=1/3,pullback_max_fraction=2/3,continuation_window_bars=12,
                  reclaim_lookback_5m=3,stop_buffer_atr=.1,min_reward_r=1.5,max_estimated_cost_r=.25,
                  baseline_stop_atr=1.,baseline_target_r=1.5,random_seed=190410,weekly_seed=190411,weekly_draws=2000,
                  costs={"base":{"fee_bps":6,"slip_bps":3},"stress":{"fee_bps":6,"slip_bps":6},"frictionless":{"fee_bps":0,"slip_bps":0}})
    E.require(all(p[k]==v for k,v in expected.items()), "locked research parameters changed")

def hourly_series(fifteen):
    E.require(fifteen.first%3600==0 and fifteen.end%3600==0,"hourly alignment")
    arr=[]
    for i in range(0,len(fifteen.bars),4):
        g=fifteen.bars[i:i+4]
        arr.append((g[0][0],max(b[1] for b in g),min(b[2] for b in g),g[-1][3]))
    return E.Series(fifteen.first,3600,arr)

def qualifier(hourly,p,t):
    # Deliberately prior to the impulse, including neither its bar nor an open hour.
    asof=(t-900)//3600*3600
    w=hourly.completed(asof,p["regime_hour_bars"])
    previous,recent=w[:4],w[4:]
    c=[b[3] for b in w]; er=L.efficiency(c)
    hh=max(b[1] for b in recent)-max(b[1] for b in previous)
    ll=min(b[2] for b in recent)-min(b[2] for b in previous)
    if er>=p["regime_efficiency_min"] and hh>0 and ll>0 and c[-1]>c[0]: state="uptrend"
    elif er>=p["regime_efficiency_min"] and hh<0 and ll<0 and c[-1]<c[0]: state="downtrend"
    elif er<p["regime_efficiency_min"]: state="chop"
    else: state="transition"
    return asof,state,er

def random_delay(p,symbol,t):
    h=hashlib.sha256(f"{p['random_seed']}|{symbol}|{t}".encode()).digest()
    return 1+int.from_bytes(h[:8],"big")%p["continuation_window_bars"]

def setup_path(five,p,op):
    """Identify pullback then independently choose random and reclaim decisions.
    Future selection is only a simulation of forward state transitions. The
    stop, target and respective decisions never depend on later bars."""
    t=op["setup_t"]; low=op["swing_low"]; high=op["swing_high"]; span=high-low
    upper=high-p["pullback_min_fraction"]*span
    lower=high-p["pullback_max_fraction"]*span
    op.update(pullback_status="no_pullback",random_status="no_pullback",reclaim_status="no_pullback",
              random_delay_bars=random_delay(p,op["symbol"],t))
    if span<=0 or op["setup_atr"]<=0:
        op.update(pullback_status="invalid_formation",random_status="invalid_formation",reclaim_status="invalid_formation")
        return
    trough=high
    for k in range(1,p["pullback_window_bars"]+1):
        close_t=t+k*E.STEP
        _,h,l,c=five.completed(close_t,1)[0]
        trough=min(trough,l)
        if l<=low or c<lower: reason="pullback_structure_broken"
        elif h>high: reason="impulse_high_extended"
        else: reason=None
        if reason:
            op.update(pullback_status=reason,random_status=reason,reclaim_status=reason)
            return
        if lower<=c<=upper:
            op.update(pullback_status="pullback_observed",pullback_t=close_t,pullback_close=c,
                      pullback_low=trough,stop=trough-p["stop_buffer_atr"]*op["setup_atr"],target=high,
                      random_status="no_random_trigger",reclaim_status="no_reclaim")
            break
    else:
        return
    # Both arms face the same pre-entry invalidations. Once a decision is
    # made, subsequent bars cannot change it, even if the other arm waits.
    for k in range(1,p["continuation_window_bars"]+1):
        close_t=op["pullback_t"]+k*E.STEP
        hist=five.completed(close_t,p["reclaim_lookback_5m"]+1)
        _,h,l,c=hist[-1]
        reason="preentry_stop_touched" if l<=op["stop"] else "preentry_target_touched" if h>=op["target"] else None
        if reason:
            for key in ("random","reclaim"):
                if op.get(key+"_t") is None:op[key+"_status"]=reason
            return
        if k==op["random_delay_bars"]:
            op.update(random_status="random_trigger",random_t=close_t)
        if op.get("reclaim_t") is None and c>op["pullback_close"] and c>max(b[1] for b in hist[:-1]):
            op.update(reclaim_status="reclaim_trigger",reclaim_t=close_t)
        if op.get("random_t") is not None and op.get("reclaim_t") is not None:return

def geometry(p,ref,stop,target):
    if not all(math.isfinite(v) and v>0 for v in (ref,stop,target)) or not stop<ref<target:
        return "outside_bracket",None,None
    risk=ref-stop; reward=(target-ref)/risk
    b=p["costs"]["base"]
    cost=2*(b["fee_bps"]+b["slip_bps"])/10000*ref/risk
    reason="reward_below_minimum" if reward<p["min_reward_r"] else "estimated_cost_above_cap" if cost>p["max_estimated_cost_r"] else None
    return reason,reward,cost

def replay(five,p,op,arm,decision,status):
    r=dict(opportunity_id=op["opportunity_id"],symbol=op["symbol"],setup_t=op["setup_t"],arm=arm,
           decision_t=decision,entry_t=None,status=status)
    if decision is None:return r
    E.require(op["setup_t"]<=decision<op["deadline"],"invalid decision clock")
    dc=five.completed(decision,1)[0][3]
    ref=five.bar(decision)[0]
    r["decision_reference"]=dc
    if arm=="impulse_immediate":
        # Relative bracket baseline intentionally has no geometry gate or
        # structural target; risk distance known from setup, price anchored at open.
        distance=p["baseline_stop_atr"]*op["setup_atr"]
        if distance<=0:
            r["status"]="zero_setup_atr";return r
        b=E.Bracket.relative(ref,1,distance,p["baseline_target_r"])
    else:
        b=E.Bracket(op["stop"],op["target"])
        r.update(stop=b.stop,target=b.target)
        why,reward,cost=geometry(p,dc,b.stop,b.target)
        r.update(planned_reward_r=reward,planned_cost_r=cost)
        if why:
            r["status"]="decision_"+why;return r
        why,reward,cost=geometry(p,ref,b.stop,b.target)
        r.update(entry_reference=ref,open_reward_r=reward,open_cost_r=cost)
        if why:
            r["status"]="open_"+why;return r
    r.update(E.evaluate(five,decision,op["deadline"],1,b,p["costs"]))
    if "scenarios" in r:r["entry_t"]=decision
    return r

def all_events(five,p,op):
    rows=[replay(five,p,op,"impulse_immediate",op["setup_t"],"impulse"),
          replay(five,p,op,"pullback_immediate",op.get("pullback_t"),op["pullback_status"]),
          replay(five,p,op,"pullback_random",op.get("random_t"),op["random_status"]),
          replay(five,p,op,"reclaim_all",op.get("reclaim_t"),op["reclaim_status"])]
    primary=dict(rows[-1],arm="trend_reclaim") if op["regime"]=="uptrend" else replay(five,p,op,"trend_reclaim",None,"regime_ineligible")
    return rows+[primary]

def formations(fifteen,hourly,p,start,end,contexts,symbol):
    """Scan bar closes, rising edge of impulse condition; cooldown on
    formations, not entries/exits. Include final 24h only as exclusion counts."""
    cap=p["observation_hours"]*3600
    n=p["formation_lookback_15m"]
    previous=fifteen.completed(start-900,n+1)
    was_break=previous[-1][3]>max(b[1] for b in previous[:-1])
    last=None; counts=Counter()
    for t in range(start,end-cap+1,900):
        w=fifteen.completed(t,n+1)
        above=w[-1][3]>max(b[1] for b in w[:-1])
        rising=above and not was_break
        was_break=above
        if not rising:continue
        counts["rising_edge"]+=1
        if last is not None and t-last<p["formation_cooldown_hours"]*3600:
            counts["cooldown_suppressed"]+=1;continue
        last=t;counts["formed"]+=1
        regime_asof,regime,er=qualifier(hourly,p,t)
        macro_t=t//M.STEP*M.STEP
        f=L.classify(fifteen.completed(t,L.LOOKBACK+1))
        yield dict(opportunity_id=f"{symbol}:{t}",symbol=symbol,setup_t=t,deadline=t+cap,
                   regime_asof=regime_asof,regime=regime,hourly_er=er,legacy_d3_state=f["state"],
                   macro=contexts[macro_t]["btc7_breadth7"],macro_asof=macro_t,
                   setup_atr=f["atr"],setup_close=w[-1][3],swing_low=min(b[2] for b in w[:-1]),swing_high=w[-1][1])
    # Returned via generator completion; caller explicitly collects it.
    return dict(counts)

def quarter(t):
    d=E.utc(t)
    return f"{d.year}-Q{(d.month-1)//3+1}"

def metrics(rows,scenario):
    out=D.stats(rows,scenario)
    # Peer statistics not applicable to this formation-conditioned experiment.
    for k in ("peer_6h_n","mean_peer_6h_increment_pp"):out.pop(k,None)
    closed=[D.ledger(r,scenario)["net_r"] for r in rows if D.outcome_status(r,scenario) in D.CLOSED]
    out["closed_sum_net_r"]=sum(closed)
    out["closed_net_r_per_opportunity"]=sum(closed)/len(rows) if rows else None
    return out

def paired(opportunities,events,p):
    mapping={op["opportunity_id"]:op for op in opportunities}
    by=defaultdict(dict)
    for row in events:by[row["opportunity_id"]][row["arm"]]=row
    comparisons=[("all","trend_reclaim","reclaim_all"),("all","reclaim_all","pullback_immediate"),
                 ("all","reclaim_all","pullback_random"),("all","reclaim_all","impulse_immediate")]
    comparisons += [("prior_uptrend","trend_reclaim",k) for k in ARMS[:3]]
    out={}
    for scope,a,b in comparisons:
        for sc in SCENARIOS:
            blocks=defaultdict(lambda:[0,0.])
            for oid,arms in by.items():
                op=mapping[oid]
                if scope=="prior_uptrend" and op["regime"]!="uptrend":continue
                v=blocks[D.week(op["setup_t"])]
                v[0]+=1;v[1]+=D.opportunity_value(arms[a],sc)-D.opportunity_value(arms[b],sc)
            n=sum(v[0] for v in blocks.values()); weeks=list(sorted(blocks))
            rng=random.Random(p["weekly_seed"]); samples=[]
            for _ in range(p["weekly_draws"] if n else 0):
                selection=rng.choices(weeks,k=len(weeks))
                samples.append(sum(blocks[w][1] for w in selection)/sum(blocks[w][0] for w in selection))
            out[f"{scope}/{a}_minus_{b}/{sc}"]=dict(n=n,weeks=len(weeks),mean=sum(v[1] for v in blocks.values())/n if n else None,
                                                   p025=D.quantile(samples,.025),p975=D.quantile(samples,.975))
    return out

def summarize(opportunities,events,p):
    mapping={op["opportunity_id"]:op for op in opportunities}
    summary={}
    for arm in ARMS:
        group=[r for r in events if r["arm"]==arm]
        x={"scenarios":{sc:metrics(group,sc) for sc in SCENARIOS}}
        parts=[("quarter",lambda op:quarter(op["setup_t"])),("month",lambda op:D.month(op["setup_t"])),
               ("symbol",lambda op:op["symbol"]),("regime",lambda op:op["regime"]),
               ("legacy_d3_state",lambda op:op["legacy_d3_state"]),("macro",lambda op:op["macro"])]
        for field,fn in parts:
            buckets=defaultdict(list)
            for r in group:buckets[fn(mapping[r["opportunity_id"]])].append(r)
            x[field]={k:{sc:metrics(v,sc) for sc in SCENARIOS} for k,v in sorted(buckets.items())}
        x["qualified_subset"]={sc:metrics([r for r in group if mapping[r["opportunity_id"]]["regime"]=="uptrend"],sc) for sc in SCENARIOS}
        summary[arm]=x
    funnels={field:dict(Counter(op[field] for op in opportunities)) for field in
             ("regime","pullback_status","random_status","reclaim_status")}
    funnels["prior_uptrend"]={field:dict(Counter(op[field] for op in opportunities if op["regime"]=="uptrend")) for field in
                             ("pullback_status","random_status","reclaim_status")}
    return dict(arms=summary,paired=paired(opportunities,events,p),formation_funnel=funnels)

LIMITATIONS=[
    "Full-year 2025 is development, including previously examined months. No untouched holdout, no optimization or strategy admission.",
    "Only one upfront structural hypothesis; thresholds and fixed target are deliberately simple, not proven optimal. Sparse execution is a result, not a reason to loosen gates after seeing results.",
    "Canonical validated 5m bars aggregate to 15m/1h. Native 15m and 4h are audit references. OHL-only disagreement remains provisional; matching closes do not prove true exchange ticks.",
    "Hourly qualifier is prior to the impulse; old D3 and crypto-only D2 context are descriptive, not forced gates. No range classifier or external macroeconomic data is introduced.",
    "Each setup is an independent per-unit bracket observation; overlaps, no shared capital, sizing, funding, leverage, liquidity or live order modeling. No portfolio equity, drawdown or CAGR.",
    "Next-open quote guard and fill are idealizations; adverse slippage and both-side fees modeled. Stop wins same-bar ambiguity; a stop gap can exceed 1R.",
    "24h from formation is a diagnostic observation boundary, not a deployed timeout/stale exit. Unresolved positions are separately counted and hypothetically marked with liquidation costs.",
    "Primary metric uses no-fill=0 and censored hypothetical marks; closed-only results shown separately and can be selection-biased.",
    "Random delay is preselected within the same observed pullback, not risk/exposure equal across realized fills. Baseline uses different bracket geometry, so not a pure entry timing ablation.",
    "All comparisons share formation opportunities, not D4.0's fixed-clock opportunity set. Weekly resampling by formation date is descriptive; independence and significance are not established.",
    "The gate requires favorable geometry at closed decision and next open; fee estimate is a same-price roundtrip approximation, actual costs use realized prices."
]

def run(p,reader=D.load):
    require_protocol(p)
    start,end=E.epoch(p["start"]),E.epoch(p["end"])
    first=start-p["warmup_hours"]*3600
    info4,prices,contexts=D.context_read(p,start,end,reader)
    audit=D.data_audit(p,start,end,first,prices,reader)
    print(f"Audit: {audit['status']} {audit['counts']}",file=sys.stderr,flush=True)
    result=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_data_audit",audit=audit,
                integrity=dict(macro=info4,first_open=D.iso(first),end_exclusive=D.iso(end)),
                limitations=LIMITATIONS)
    if audit["status"]=="blocked":return result
    opportunities=[];events=[];scans={};data_integrity={}
    for symbol in p["symbols"]:
        print(f"Evaluating Trend Long {symbol}",file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,symbol,"5m",first,end-300),first,end,300,symbol+" 5m replay")
        fifteen=E.aggregate_15m(five);hourly=hourly_series(fifteen)
        a=audit["by_symbol"][symbol]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],
                  f"{symbol}: data changed after audit")
        data_integrity[symbol]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,
                                    native_15m_sha256=a["native_15m_sha256"],five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        gen=formations(fifteen,hourly,p,start,end,contexts,symbol)
        while True:
            try:op=next(gen)
            except StopIteration as finish:
                scans[symbol]=finish.value;break
            setup_path(five,p,op)
            opportunities.append(op)
            events.extend(all_events(five,p,op))
        print(f"{symbol}: {scans[symbol]}",file=sys.stderr,flush=True)
        del five,fifteen,hourly
    E.require(len(events)==len(opportunities)*len(ARMS) and len({op["opportunity_id"] for op in opportunities})==len(opportunities),"identity/count mismatch")
    result["integrity"]["local"]=data_integrity
    result.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",
                  counts=dict(opportunities=len(opportunities),events=len(events),macro_states=len(contexts),
                              scanned_symbol_closes=len(p["symbols"])*((end-start-p["observation_hours"]*3600)//900+1),
                              excluded_end_symbol_closes=len(p["symbols"])*(p["observation_hours"]*3600//900-1),
                              by_symbol=scans),
                  summary=summarize(opportunities,events,p),
                  opportunities=dict(columns=OP_COLS,rows=[[op.get(k) for k in OP_COLS] for op in opportunities]),
                  events=dict(columns=EV_COLS+[sc+"."+k for sc in SCENARIOS for k in LEDGER_COLS],
                              rows=[[r.get(k) for k in EV_COLS]+[D.ledger(r,sc).get(k) for sc in SCENARIOS for k in LEDGER_COLS] for r in events]))
    return result
