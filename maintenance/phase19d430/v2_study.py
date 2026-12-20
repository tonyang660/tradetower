"""D4.1B: causal developing impulse, stabilized pullback and continuation geometry.
Development research only; all old arms and data remain immutable.
"""
from collections import Counter,defaultdict
import hashlib,json,math,random,statistics,sys
import event_engine as E
import data_contract as D
import v1_study as V

VERSION="phase19d41b_structural_trend_long_v1"
ARMS=("v1_trend_reclaim","stabilize_retest","reclaim_retest","stabilize_projection",
      "reclaim_projection","random_projection","trend_stabilize_projection")
PRIMARY="trend_stabilize_projection"
SCENARIOS=V.SCENARIOS
LEDGER_COLS=V.LEDGER_COLS
EV_COLS=V.EV_COLS
OP_COLS=["opportunity_id","symbol","setup_t","deadline","regime_asof","regime","hourly_er","legacy_d3_state","macro","macro_asof",
         "setup_atr","setup_close","swing_low","swing_high","prior_hour_highs","impulse_high","impulse_high_t",
         "pullback_status","pullback_t","pullback_close","stabilize_status","stabilize_t","stabilized_low",
         "stop","retest_target","projection_raw","resistance_cap","projection_target",
         "random_delay_bars","random_status","random_t","reclaim_status","reclaim_t","v1_reclaim_t","v1_stop","v1_target"]
DIAG_COLS=["opportunity_id","signal","decision_t","hours","reference_open","terminal_close","max_high","min_low",
           "gross_return_pct","net_base_return_pct","mfe_pct","mae_pct"]
SIGNALS=("stabilize","reclaim","random")

def digest(rows):
    return hashlib.sha256(json.dumps(rows,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def require_protocol(p):
    E.require(p["schema"]=="phase19d41b_structural_trend_long_protocol_v1","unexpected protocol")
    old=dict(p,schema="phase19d41_trend_long_protocol_v1")
    V.require_protocol(old)
    E.require(p["stabilization_window_bars"]==12 and p["stabilization_close_count"]==2
              and p["projection_leg_multiple"]==1.0 and p["forward_hours"]==[1,3,6,12]
              and p["random_seed_v2"]==190412 and p["weekly_seed_v2"]==190413,"new protocol changed")

def random_delay(p,op):
    h=hashlib.sha256(f"{p['random_seed_v2']}|{op['symbol']}|{op['setup_t']}".encode()).digest()
    return 1+int.from_bytes(h[:8],"big")%p["continuation_window_bars"]

def path_setup(five,hourly,p,op):
    """All stored signal times are decisions at closed bars. No eventual
    trough/high is used at an earlier timestamp. A pending signal can expire,
    but a decided entry is never retroactively cancelled."""
    t=op["setup_t"]; origin=op["swing_low"]; high=op["swing_high"]; atr=op["setup_atr"]
    prior=hourly.completed(op["regime_asof"],p["regime_hour_bars"])
    op.update(prior_hour_highs=[b[1] for b in prior],impulse_high=high,impulse_high_t=t,
              pullback_status="no_pullback",stabilize_status="no_pullback",reclaim_status="no_pullback",
              random_status="no_pullback",random_delay_bars=random_delay(p,op))
    def fail_pullback(reason):
        op.update(pullback_status=reason,stabilize_status=reason,reclaim_status=reason,random_status=reason)
    if high<=origin or atr<=0:
        fail_pullback("invalid_formation");return
    # Develop the impulse over at most the same two-hour window as D4.1.
    # A higher high is an update, not a cancellation; freeze at first band close.
    for k in range(1,p["pullback_window_bars"]+1):
        ct=t+k*E.STEP; _,h,l,c=five.completed(ct,1)[0]
        if l<=origin:
            fail_pullback("origin_broken_before_pullback");return
        if h>high:
            high=h;op.update(impulse_high=h,impulse_high_t=ct)
        retrace=(high-c)/(high-origin)
        if retrace>p["pullback_max_fraction"]:
            fail_pullback("pullback_too_deep");return
        if p["pullback_min_fraction"]<=retrace:
            op.update(pullback_status="pullback_observed",pullback_t=ct,pullback_close=c,
                      stabilize_status="no_stabilization",reclaim_status="no_stabilization",random_status="no_stabilization")
            trough=l
            break
    else:return
    # Observe continued ordinary pullback lows, not a premature stop at the
    # first band-touch wick. Reject a true origin break or already retested H.
    prev_close=c;prev_low=l;streak=0
    for k in range(1,p["stabilization_window_bars"]+1):
        ct=op["pullback_t"]+k*E.STEP; _,h,l,c=five.completed(ct,1)[0]
        if l<=origin:reason="origin_broken_before_stabilization"
        elif h>=high:reason="retest_before_stabilization"
        elif (high-c)/(high-origin)>p["pullback_max_fraction"]:reason="pullback_too_deep_before_stabilization"
        else:reason=None
        if reason:
            op.update(stabilize_status=reason,reclaim_status=reason,random_status=reason);return
        trough=min(trough,l)
        streak=streak+1 if c>prev_close else 0
        if streak>=p["stabilization_close_count"] and l>=prev_low:
            # Freeze both brackets at this observable stabilization decision.
            # Measured leg repeat is a new hypothesis; nearer observed hourly
            # resistance above H caps the projection, never raises it.
            proj=trough+p["projection_leg_multiple"]*(high-origin)
            levels=[h for h in op["prior_hour_highs"] if high<h<proj]
            resistance=min(levels) if levels else None
            op.update(stabilize_status="stabilized",stabilize_t=ct,stabilized_low=trough,
                      stop=trough-p["stop_buffer_atr"]*atr,retest_target=high,projection_raw=proj,
                      resistance_cap=resistance,projection_target=resistance if resistance is not None else proj,
                      reclaim_status="no_reclaim",random_status="no_random_trigger")
            break
        prev_close=c;prev_low=l
    else:return
    # Both later controls wait at most one hour after stabilization and share
    # frozen invalidation: no entry after H retest or stop touch. The retest
    # event may have happened before projection target; we still cancel both
    # later policies to keep timing/target comparisons on the same decisions.
    for k in range(1,p["continuation_window_bars"]+1):
        ct=op["stabilize_t"]+k*E.STEP
        hist=five.completed(ct,p["reclaim_lookback_5m"]+1)
        _,h,l,c=hist[-1]
        reason="preentry_stop_touched" if l<=op["stop"] else "preentry_retest_touched" if h>=high else None
        if reason:
            for key in ("reclaim","random"):
                if op.get(key+"_t") is None:op[key+"_status"]=reason
            return
        if op.get("reclaim_t") is None and c>op["pullback_close"] and c>max(b[1] for b in hist[:-1]):
            op.update(reclaim_status="reclaim_trigger",reclaim_t=ct)
        if k==op["random_delay_bars"]:
            op.update(random_status="random_trigger",random_t=ct)
        if op.get("reclaim_t") is not None and op.get("random_t") is not None:return

def event_row(r):
    return [r.get(k) for k in EV_COLS]+[D.ledger(r,sc).get(k) for sc in SCENARIOS for k in LEDGER_COLS]

def decisions(op):
    return {
        "v1_trend_reclaim":(op.get("v1_reclaim_t") if op["regime"]=="uptrend" else None,op.get("v1_stop"),op.get("v1_target")),
        "stabilize_retest":(op.get("stabilize_t"),op.get("stop"),op.get("retest_target")),
        "reclaim_retest":(op.get("reclaim_t"),op.get("stop"),op.get("retest_target")),
        "stabilize_projection":(op.get("stabilize_t"),op.get("stop"),op.get("projection_target")),
        "reclaim_projection":(op.get("reclaim_t"),op.get("stop"),op.get("projection_target")),
        "random_projection":(op.get("random_t"),op.get("stop"),op.get("projection_target")),
        PRIMARY:(op.get("stabilize_t") if op["regime"]=="uptrend" else None,op.get("stop"),op.get("projection_target"))}

def all_events(five,p,op,old):
    # Preserve original V1 execution exactly, including its old path and gate.
    prev=V.replay(five,p,old,"trend_reclaim",
                  old.get("reclaim_t") if old["regime"]=="uptrend" else None,
                  old["reclaim_status"] if old["regime"]=="uptrend" else "regime_ineligible")
    op.update(v1_reclaim_t=old.get("reclaim_t"),v1_stop=old.get("stop"),v1_target=old.get("target"))
    rows=[dict(prev,arm="v1_trend_reclaim")]
    for arm,(t,stop,target) in decisions(op).items():
        if arm=="v1_trend_reclaim":continue
        if arm==PRIMARY:
            r=dict(next(r for r in rows if r["arm"]=="stabilize_projection"),arm=PRIMARY) if op["regime"]=="uptrend" else V.replay(five,p,dict(op,stop=stop,target=target),arm,None,"regime_ineligible")
        else:
            signal=arm.split("_")[0]
            r=V.replay(five,p,dict(op,stop=stop,target=target),arm,t,op[signal+"_status"])
        rows.append(r)
    return rows

def diagnostics(five,p,op):
    # Outcome-only price path measurement for every observed signal, including
    # geometry-rejected signals. Independent of bracket, not actual positions.
    for signal in SIGNALS:
        t=op.get(signal+"_t")
        if t is None:continue
        ref=five.bar(t)[0]
        for hours in p["forward_hours"]:
            end=t+hours*3600
            E.require(end<=op["deadline"],"diagnostic crosses observation boundary")
            w=five.completed(end,hours*12)
            hi=max(ref,max(b[1] for b in w));lo=min(ref,min(b[2] for b in w));c=w[-1][3]
            ledger=E.price_ledger(ref,c,1,ref,p["costs"]["base"])
            yield [op["opportunity_id"],signal,t,hours,ref,c,hi,lo,
                   100*(c/ref-1),100*ledger["net_r"],100*(hi/ref-1),100*(1-lo/ref)]

def paired(ops,events,p):
    by=defaultdict(dict)
    mapping={o["opportunity_id"]:o for o in ops}
    for e in events:by[e["opportunity_id"]][e["arm"]]=e
    comps=[("all",PRIMARY,"stabilize_projection"),("all","stabilize_projection","stabilize_retest"),
           ("all","reclaim_projection","reclaim_retest"),("all","stabilize_projection","reclaim_projection"),
           ("all","stabilize_projection","random_projection"),
           ("prior_uptrend",PRIMARY,"v1_trend_reclaim"),("prior_uptrend",PRIMARY,"reclaim_projection"),
           ("prior_uptrend",PRIMARY,"random_projection"),("prior_uptrend",PRIMARY,"stabilize_retest")]
    out={}
    for scope,a,b in comps:
        for sc in SCENARIOS:
            blocks=defaultdict(lambda:[0,0.])
            for oid,rs in by.items():
                op=mapping[oid]
                if scope=="prior_uptrend" and op["regime"]!="uptrend":continue
                v=blocks[D.week(op["setup_t"])];v[0]+=1;v[1]+=D.opportunity_value(rs[a],sc)-D.opportunity_value(rs[b],sc)
            n=sum(v[0] for v in blocks.values());keys=sorted(blocks);rng=random.Random(p["weekly_seed_v2"]);samples=[]
            for _ in range(p["weekly_draws"] if n else 0):
                w=rng.choices(keys,k=len(keys));samples.append(sum(blocks[k][1] for k in w)/sum(blocks[k][0] for k in w))
            out[f"{scope}/{a}_minus_{b}/{sc}"]=dict(n=n,weeks=len(keys),mean=sum(v[1] for v in blocks.values())/n if n else None,
                                                   p025=D.quantile(samples,.025),p975=D.quantile(samples,.975))
    return out

def geometry_summary(group,p):
    g=[r for r in group if r["decision_t"] is not None]
    b=[r for r in g if r.get("planned_reward_r") is not None]
    return dict(decisions=len(g),valid_bracket=len(b),
                independent_gate_counts=dict(Counter(("reward_pass" if r["planned_reward_r"]>=p["min_reward_r"] else "reward_fail")+
                    "/" + ("cost_pass" if r["planned_cost_r"]<=p["max_estimated_cost_r"] else "cost_fail") for r in b)),
                median_reward_r=D.median([r["planned_reward_r"] for r in b]),median_cost_r=D.median([r["planned_cost_r"] for r in b]),
                median_stop_pct=D.median([100*(r["decision_reference"]-r["stop"])/r["decision_reference"] for r in b]),
                median_target_pct=D.median([100*(r["target"]-r["decision_reference"])/r["decision_reference"] for r in b]))

def summarize(ops,events,diags,p):
    lookup={o["opportunity_id"]:o for o in ops};out={}
    for arm in ARMS:
        g=[r for r in events if r["arm"]==arm]
        qual=[r for r in g if lookup[r["opportunity_id"]]["regime"]=="uptrend"]
        x=dict(scenarios={sc:V.metrics(g,sc) for sc in SCENARIOS},qualified_subset={sc:V.metrics(qual,sc) for sc in SCENARIOS},
               geometry=geometry_summary(g,p),qualified_geometry=geometry_summary(qual,p))
        for name,key in (("quarter",lambda o:V.quarter(o["setup_t"])),("month",lambda o:D.month(o["setup_t"])),
                         ("symbol",lambda o:o["symbol"]),("regime",lambda o:o["regime"]),
                         ("macro",lambda o:o["macro"]),("legacy_d3_state",lambda o:o["legacy_d3_state"])):
            parts=defaultdict(list)
            for r in g:parts[key(lookup[r["opportunity_id"]])].append(r)
            x[name]={k:{sc:V.metrics(v,sc) for sc in SCENARIOS} for k,v in sorted(parts.items())}
        out[arm]=x
    funnel={}
    for scope in ("all","prior_uptrend"):
        g=[o for o in ops if scope=="all" or o["regime"]=="uptrend"]
        funnel[scope]={k:dict(Counter(o[k] for o in g)) for k in ("regime","pullback_status","stabilize_status","reclaim_status","random_status")}
        funnel[scope]["expanded_impulse"]=sum(o["impulse_high"]>o["swing_high"] for o in g)
    groups=defaultdict(list)
    for d in diags:
        oid,sig,t,h,*_=d
        for scope in ("all",lookup[oid]["regime"]):groups[f"{scope}/{sig}/{h}h"].append(d)
    forward={}
    for k,g in groups.items():
        forward[k]=dict(n=len(g),mean_gross_pct=statistics.fmean(x[8] for x in g),mean_net_base_pct=statistics.fmean(x[9] for x in g),
                        median_mfe_pct=D.median([x[10] for x in g]),median_mae_pct=D.median([x[11] for x in g]),
                        positive_net_fraction=sum(x[9]>0 for x in g)/len(g))
    return dict(arms=out,formation_funnel=funnel,paired=paired(ops,events,p),forward=forward)

LIMITATIONS=[
    "All 2025 is reused development data. No optimizer, no untouched holdout, no admission. The seven arms are predeclared contrasts, not candidates ranked by best hindsight outcome.",
    "Identical D4.1 formations and frozen prior-hourly qualifier; legacy D3 and D2 macro descriptive. A leg extension, stabilization and subsequent confirmation are observed states, not proof of trend maturity.",
    "Projection equals stabilized trough plus observed impulse range, capped at nearest known prior-hour high strictly above impulse high and below projection. This is a measured-move hypothesis, not evidence of attainable profit or absence of other resistance.",
    "Decision geometry gates and next-open quote guard identical to D4.1; stop frozen only at observed stabilization. Stop/target never moved after decision. Late signals cannot fire after first retest or stop touch.",
    "Forward checkpoints use next-open reference and gross/base-cost hypothetical liquidation at fixed horizons, including rejected decisions; not actual trades, no stop truncation; excursions do not establish target-before-stop order.",
    "No shared capital, portfolio maximum drawdown, funding, live liquidity, sizing or leverage. Overlapping independent event R; weekly clusters descriptive only.",
    "24h FROM formation is diagnostic censor boundary, never an actual timeout exit. Pending setup expiry is not a position exit. Same-bar stop first, adverse gap, no favorable target gap.",
    "Canonical 5m exact derived 15m/1h; strict native close and grid gates; OHL discrepancies disclosed. Repeated D4.1 input hash or old replay mismatch blocks comparisons.",
    "Random delay control preassigned after stabilization; late reclaim starts on subsequent bars, deliberately not same-bar confirmation. No-fill zero on common opportunities; conditional realized returns separately reported."
]

def run(p,reader=D.load):
    require_protocol(p)
    start,end=E.epoch(p["start"]),E.epoch(p["end"]);first=start-p["warmup_hours"]*3600
    info4,prices,contexts=D.context_read(p,start,end,reader)
    audit=D.data_audit(p,start,end,first,prices,reader)
    integrity=dict(macro=info4,first_open=D.iso(first),end_exclusive=D.iso(end))
    result=dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_data_audit",audit=audit,integrity=integrity,limitations=LIMITATIONS)
    if audit["status"]=="blocked":return result
    # A changed dataset is legitimate only after a separate explicit review.
    expected=p["reference"]["data"];changes=[]
    if info4!=expected["macro"]:changes.append("macro_4h")
    for s in p["symbols"]:
        a=audit["by_symbol"][s];old=expected["local"][s]
        if any(a[k]!=old[k] for k in ("five_sha256","derived_15m_sha256","native_15m_sha256")):changes.append(s)
    if changes:
        result.update(benchmark_status="blocked_reference_data_changed",reference_data_changes=changes);return result
    ops=[];events=[];diags=[];scans={};local={}
    for symbol in p["symbols"]:
        print("D4.1B replay "+symbol,file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,symbol,"5m",first,end-300),first,end,300,symbol+" replay")
        fifteen=E.aggregate_15m(five);hourly=V.hourly_series(fifteen);a=audit["by_symbol"][symbol]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],"canonical data changed after audit")
        local[symbol]=dict(five_sha256=five.sha256,derived_15m_sha256=fifteen.sha256,native_15m_sha256=a["native_15m_sha256"],
                           five_rows=len(five.bars),hourly_rows=len(hourly.bars))
        gen=V.formations(fifteen,hourly,p,start,end,contexts,symbol)
        while True:
            try:op=next(gen)
            except StopIteration as e:scans[symbol]=e.value;break
            old=dict(op);V.setup_path(five,p,old)
            path_setup(five,hourly,p,op);ops.append(op)
            events.extend(all_events(five,p,op,old))
            diags.extend(diagnostics(five,p,op))
        print(symbol,scans[symbol],file=sys.stderr,flush=True)
        del five,fifteen,hourly
    integrity["local"]=local
    parity=dict(opportunity_ids_sha256=digest([o["opportunity_id"] for o in ops]),
                v1_primary_rows_sha256=digest([event_row(dict(r,arm="trend_reclaim")) for r in events if r["arm"]=="v1_trend_reclaim"]),
                opportunities=len(ops))
    result["reference_replay"]=parity
    if any(parity[k]!=p["reference"][k] for k in parity):
        result["benchmark_status"]="blocked_reference_replay_mismatch";return result
    E.require(len(events)==len(ops)*len(ARMS),"event count mismatch")
    result.update(ok=True,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",
                  counts=dict(opportunities=len(ops),events=len(events),diagnostics=len(diags),macro_states=len(contexts),by_symbol=scans),
                  summary=summarize(ops,events,diags,p),
                  opportunities=dict(columns=OP_COLS,rows=[[o.get(k) for k in OP_COLS] for o in ops]),
                  events=dict(columns=EV_COLS+[sc+"."+k for sc in SCENARIOS for k in LEDGER_COLS],rows=[event_row(r) for r in events]),
                  diagnostics=dict(columns=DIAG_COLS,rows=diags))
    return result
