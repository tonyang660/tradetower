"""D4.0 contract benchmark, not a strategy or portfolio backtest."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib,json,math,random,statistics,sys
import event_engine as E
import frozen_local as local
import frozen_macro as macro

VERSION="phase19d40_hf1_event_contract_v2"
ARMS=("immediate","random_delay","breakout_control")
SIDES=(("long",1),("short",-1))
CLOSED={"stop","stop_gap","target","target_gap"}
SCENARIOS=("base","stress","frictionless")
SYMBOLS=("BTCUSDT","ETHUSDT","XRPUSDT","LTCUSDT","LINKUSDT","ADAUSDT","BNBUSDT","ZECUSDT",
         "XLMUSDT","XMRUSDT","DOGEUSDT","DOTUSDT","SOLUSDT","HBARUSDT","ARBUSDT","SUIUSDT",
         "1000PEPEUSDT","SEIUSDT")

def avg(xs):
    return statistics.fmean(xs) if xs else None
def median(xs):
    return statistics.median(xs) if xs else None
def quantile(xs,q):
    if not xs:return None
    a=sorted(xs);i=(len(a)-1)*q;j=int(i)
    return a[j]+(a[min(j+1,len(a)-1)]-a[j])*(i-j)
def week(t):
    return tuple(E.utc(t).isocalendar()[:2])
def month(t):
    return E.utc(t).strftime("%Y-%m")
def iso(t):
    return E.utc(t).isoformat()
def load(dataset,symbol,tf,first,last):
    from datasets.local_dataset import load_candles
    return load_candles(dataset_id=dataset,symbol=symbol,timeframe=tf,start_time=E.utc(first),end_time=E.utc(last))

def random_delay(p,symbol,t):
    # Delay is set independently of any outcome, shared across sides.
    digest=hashlib.sha256(f"{p['random_seed']}|{symbol}|{t}".encode()).digest()
    return 1+int.from_bytes(digest[:8],"big")%p["trigger_window_bars"]

def validate_protocol(p):
    E.require(p["schema"]=="phase19d40_hf1_protocol_v1" and p["role"]=="development_contract_and_controls_only"
              and p["dataset_id"]==1 and tuple(p["symbols"])==SYMBOLS,"unexpected dataset/cohort")
    E.require((p["start"],p["end"])==("2025-01-01T00:00:00+00:00","2025-04-01T00:00:00+00:00"),"window not authorized")
    expected=dict(anchor_step_seconds=21600,trigger_window_bars=12,trigger_breakout_lookback_bars=3,
                  primary_observation_hours=24,peer_price_horizon_hours=6,nominal_stop_atr=1.0,nominal_target_r=1.5,
                  random_seed=190400,weekly_seed=190401,weekly_draws=2000,
                  costs={"base":{"fee_bps":6,"slip_bps":3},"stress":{"fee_bps":6,"slip_bps":6},
                         "frictionless":{"fee_bps":0,"slip_bps":0}})
    E.require(all(p[k]==v for k,v in expected.items()),"benchmark protocol parameters changed")

def context_read(p,start,end,reader):
    info={};prices={}
    for s in p["symbols"]:
        first=start-(macro.SLOW if s==macro.BTC else macro.FAST)-macro.STEP
        prices[s],digest=macro.market_series(reader(1,s,"4h",first,end-macro.STEP),first,end-macro.STEP)
        info[s]=dict(rows=len(prices[s]),first_close=iso(min(prices[s])),last_close=iso(max(prices[s])),ohlc_sha256=digest)
    contexts={t:macro.classify({s:prices[s][t] for s in p["symbols"]},
                               {s:prices[s][t-macro.FAST] for s in p["symbols"]},
                               prices[macro.BTC][t-macro.SLOW])
              for t in range(start,end,macro.STEP)}
    return info,prices,contexts

def outcome_status(r,scenario):
    return r.get("scenarios",{}).get(scenario,{}).get("status",r["status"])

def ledger(r,scenario):
    return r.get("scenarios",{}).get(scenario,{})

def opportunity_value(r,scenario):
    # Primary descriptive common-opportunity score: no-fill = 0, censored
    # = hypothetical net liquidation mark, NOT realized portfolio PnL.
    return ledger(r,scenario).get("net_r",0.)

def stats(rows,scenario="base"):
    counts=Counter(outcome_status(r,scenario) for r in rows)
    filled=[r for r in rows if outcome_status(r,scenario) in CLOSED|{"right_censored"}]
    closed=[r for r in filled if outcome_status(r,scenario) in CLOSED]
    censored=[r for r in filled if outcome_status(r,scenario)=="right_censored"]
    rets=[ledger(r,scenario)["net_r"] for r in closed]
    all_marks=[ledger(r,scenario)["net_r"] for r in filled]
    wins=sum(v>0 for v in rets); losses=-sum(v for v in rets if v<0)
    return dict(n=len(rows),status_counts=dict(counts),filled=len(filled),closed=len(closed),censored=len(censored),
                ambiguous=sum(r["ambiguous"] for r in filled),
                fill_rate=len(filled)/len(rows) if rows else None,
                censor_rate=len(censored)/len(filled) if filled else None,
                closed_mean_net_r=avg(rets),closed_median_net_r=median(rets),
                closed_profit_factor=sum(v for v in rets if v>0)/losses if losses else None,
                closed_win_rate=wins/len(closed) if closed else None,
                closed_active_days=len({E.utc(r["entry_t"]).date() for r in closed}),
                filled_mean_marked_net_r=avg(all_marks),
                opportunity_mean_marked_net_r=avg([opportunity_value(r,scenario) for r in rows]),
                optimistic_ambiguity_opportunity_mean_r=avg([ledger(r,scenario).get("optimistic_if_ambiguous_net_r",0.) for r in rows]),
                avg_fee_r=avg([ledger(r,scenario)["fee_r"] for r in filled]),
                avg_slip_r=avg([ledger(r,scenario)["slip_r"] for r in filled]),
                mean_mfe_r=avg([r["mfe_r"] for r in filled]),mean_mae_r=avg([r["mae_r"] for r in filled]),
                median_delay_minutes=median([(r["entry_t"]-r["setup_t"])/60 for r in filled]),
                closed_observation_duration_hours_p50=median([(r["exit_observed_by"]-r["entry_t"])/3600 for r in closed]),
                closed_observation_duration_hours_p90=quantile([(r["exit_observed_by"]-r["entry_t"])/3600 for r in closed],.9),
                peer_6h_n=len([r for r in filled if r.get("peer_6h_increment_pp") is not None]),
                mean_peer_6h_increment_pp=avg([r["peer_6h_increment_pp"] for r in filled if r.get("peer_6h_increment_pp") is not None]))

def paired(rows,p,side):
    """Pair all three arms by the same predeclared setup. Weekly cluster
    resampling includes all symbols/arms for each chosen week.
    """
    by=defaultdict(dict)
    for r in rows:
        if r["side"]==side:by[r["opportunity_id"]][r["arm"]]=r
    blocks=defaultdict(lambda:[0,0.,0.]); conditional=defaultdict(list)
    for pair in by.values():
        E.require(set(pair)==set(ARMS),"incomplete arm pair")
        a,b,c=[pair[k] for k in ARMS]
        x=opportunity_value(c,"base");v=blocks[week(c["setup_t"])]
        v[0]+=1;v[1]+=x-opportunity_value(a,"base");v[2]+=x-opportunity_value(b,"base")
        if outcome_status(c,"base") in CLOSED|{"right_censored"}:
            for control in (a,b):
                if outcome_status(control,"base") in CLOSED|{"right_censored"}:
                    conditional[control["arm"]].append(x-opportunity_value(control,"base"))
    weeks=sorted(blocks);rng=random.Random(p["weekly_seed"])
    draws=[[],[]]
    for _ in range(p["weekly_draws"]):
        sampled=rng.choices(weeks,k=len(weeks))
        n=sum(blocks[w][0] for w in sampled)
        if n:
            for j in (1,2):draws[j-1].append(sum(blocks[w][j] for w in sampled)/n)
    n=len(by)
    return dict(n=n,weeks=len(weeks),draws=p["weekly_draws"],
                breakout_minus_immediate=dict(mean=sum(v[1] for v in blocks.values())/n,
                    p025=quantile(draws[0],.025),p975=quantile(draws[0],.975)),
                breakout_minus_random_delay=dict(mean=sum(v[2] for v in blocks.values())/n,
                    p025=quantile(draws[1],.025),p975=quantile(draws[1],.975)),
                triggered_both_filled_only={a:dict(n=len(conditional[a]),mean=avg(conditional[a])) for a in ARMS[:2]},
                note="Conditional subset is post-trigger selected; not a causal comparison. Main paired metric includes no-fill opportunity zero and censored hypothetical marks.")

def data_audit(p,start,end,first,prices,reader):
    """Complete preflight across the whole universe before event evaluation.
    Fail closed on invalid series or any close mismatch; preserve diagnostic
    findings as a report even if blocked. No outcome replay during audit."""
    result={}
    for symbol in p["symbols"]:
        print(f"Auditing 5m/15m/4h {symbol}",file=sys.stderr,flush=True)
        entry={}
        try:
            five=E.series_from_rows(reader(1,symbol,"5m",first,end-300),first,end,300,symbol+" 5m")
            derived=E.aggregate_15m(five)
            native=E.series_from_rows(reader(1,symbol,"15m",first,end-900),first,end,900,symbol+" native 15m")
            a=E.audit_15m(derived,native,p["data_policy"]["audit_worst_examples_per_symbol"])
            checks=0; mismatches=0; max_bps=0.;examples=[]
            for t in range(start,end+1,macro.STEP):
                x=derived.completed(t,1)[0][3];y=native.completed(t,1)[0][3];z=prices[symbol][t]
                checks+=1
                if not (math.isclose(x,z,rel_tol=1e-9,abs_tol=1e-12) and math.isclose(y,z,rel_tol=1e-9,abs_tol=1e-12)):
                    mismatches+=1;max_bps=max(max_bps,abs(10000*(x-z)/z),abs(10000*(y-z)/z))
                    if len(examples)<10:examples.append(dict(close_time_utc=iso(t),derived_15m_close=x,native_15m_close=y,native_4h_close=z))
            entry=dict(status="checked",five_rows=len(five.bars),native_15m_rows=len(native.bars),
                       derived_15m_rows=len(derived.bars),five_sha256=five.sha256,native_15m_sha256=native.sha256,
                       derived_15m_sha256=derived.sha256,ohlc_15m=a,
                       close_4h=dict(checked=checks,mismatch_count=mismatches,max_abs_diff_bps=max_bps,examples=examples))
        except (ValueError,FileNotFoundError) as exc:
            entry=dict(status="invalid_series",error=str(exc))
        result[symbol]=entry
        # loop scopes otherwise keep the previous arrays during the next read
        five=derived=native=None
    valid=[a for a in result.values() if a["status"]=="checked"]
    counts=dict(symbols_checked=len(valid),symbols_invalid=len(result)-len(valid),
                candles_compared=sum(a["ohlc_15m"]["checked"] for a in valid),
                candles_disagree=sum(a["ohlc_15m"]["mismatch_bars"] for a in valid),
                field_mismatches={k:sum(a["ohlc_15m"]["field_mismatch_counts"][k] for a in valid) for k in ("open","high","low","close")},
                cross_4h_close_checks=sum(a["close_4h"]["checked"] for a in valid),
                cross_4h_close_mismatches=sum(a["close_4h"]["mismatch_count"] for a in valid))
    blocked=bool(counts["symbols_invalid"] or counts["field_mismatches"]["close"] or counts["cross_4h_close_mismatches"])
    return dict(status="blocked" if blocked else "provisional_ohl_review" if counts["candles_disagree"] else "matched",
                counts=counts,by_symbol=result,source_policy=p["data_policy"],
                note="5m is a canonical research convention, not proof of exchange truth; native disagreement remains recorded.")

def run(p,reader=load):
    validate_protocol(p)
    start,end=E.epoch(p["start"]),E.epoch(p["end"])
    cap=p["primary_observation_hours"]*3600
    anchors=list(range(start,end-cap+1,p["anchor_step_seconds"]))
    times=sorted({t+k*E.STEP for t in anchors for k in range(p["trigger_window_bars"]+1)})
    info4,prices,contexts=context_read(p,start,end,reader)
    first=start-(local.LOOKBACK+1)*900
    audit=data_audit(p,start,end,first,prices,reader)
    print(f"Data audit: {audit['status']} {audit['counts']}",file=sys.stderr,flush=True)
    if audit["status"]=="blocked":
        return dict(ok=False,version=VERSION,protocol=p,benchmark_status="blocked_data_audit",
                    audit=audit,integrity=dict(macro=info4,first_open=iso(first),end_exclusive=iso(end)),
                    limitations=["No event results: invalid series or cross-timeframe close disagreement. Review audit before any rerun."])
    rows=[];data_integrity={};peer_sums=defaultdict(float);own_returns={}
    for symbol in p["symbols"]:
        print(f"Replaying canonical 5m and derived 15m {symbol}",file=sys.stderr,flush=True)
        five=E.series_from_rows(reader(1,symbol,"5m",first,end-300),first,end,300,symbol+" 5m")
        fifteen=E.aggregate_15m(five)
        a=audit["by_symbol"][symbol]
        E.require(five.sha256==a["five_sha256"] and fifteen.sha256==a["derived_15m_sha256"],
                  f"{symbol}: canonical data changed after audit; rerun audit before evaluating")
        checks=a["ohlc_15m"]["checked"];n4=a["close_4h"]["checked"]
        data_integrity[symbol]={"5m_rows":len(five.bars),"15m_rows":len(fifteen.bars),"5m_sha256":five.sha256,
                                "15m_sha256":fifteen.sha256,"native_15m_sha256":a["native_15m_sha256"],
                                "15m_ohlc_checks":checks,"4h_close_checks":n4}
        returns={}
        for t in times:
            ret=100*(five.completed(t+p["peer_price_horizon_hours"]*3600,1)[0][3]/five.bar(t)[0]-1)
            returns[t]=ret;peer_sums[t]+=ret
        own_returns[symbol]=returns
        for t in anchors:
            f=local.classify(fifteen.completed(t,local.LOOKBACK+1))
            context_t=t//macro.STEP*macro.STEP;ctx=contexts[context_t]
            deadline=t+cap;atr=f["atr"];delay=random_delay(p,symbol,t)
            for side,d in SIDES:
                oid=f"{VERSION}:{symbol}:{t}:{side}"
                trigger=E.breakout_trigger(five,t,d,p["trigger_window_bars"],p["trigger_breakout_lookback_bars"])
                selections={"immediate":t,"random_delay":t+delay*E.STEP,"breakout_control":trigger}
                for arm,entry in selections.items():
                    r=dict(event_id=oid+":"+arm,opportunity_id=oid,symbol=symbol,side=side,arm=arm,
                           setup_t=t,entry_t=entry,deadline=deadline,random_delay_bars=delay,setup_atr=atr,
                           setup_close=fifteen.completed(t,1)[0][3],state=f["state"],reference=f["reference"],
                           edge=f["edge"],setup_low=f["low"],setup_high=f["high"],macro=ctx["btc7_breadth7"],
                           macro_asof=context_t,trigger_t=trigger)
                    if atr<=0:r.update(status="zero_setup_atr")
                    elif entry is None:r.update(status="no_trigger")
                    else:
                        op=five.bar(entry)[0]
                        b=E.Bracket.relative(op,d,p["nominal_stop_atr"]*atr,p["nominal_target_r"])
                        r.update(E.evaluate(five,entry,deadline,d,b,p["costs"]))
                    rows.append(r)
        del five,fifteen
    for r in rows:
        if r["entry_t"] is None:continue
        t=r["entry_t"];d=1 if r["side"]=="long" else -1
        own=own_returns[r["symbol"]][t]
        peers=(peer_sums[t]-own)/(len(p["symbols"])-1)
        r.update(signed_6h_pct=d*own,peer_signed_6h_pct=d*peers,peer_6h_increment_pp=d*(own-peers))
    expected=len(anchors)*len(p["symbols"])*len(SIDES)*len(ARMS)
    E.require(len(rows)==expected and len({r["event_id"] for r in rows})==expected,"event count/identity mismatch")
    E.require(len(contexts)==(end-start)//macro.STEP and len(anchors)==357,"clock count mismatch")
    groups={}
    for side,_ in SIDES:
        groups[side]={}
        for arm in ARMS:
            g=[r for r in rows if r["side"]==side and r["arm"]==arm]
            groups[side][arm]={"scenarios":{sc:stats(g,sc) for sc in SCENARIOS}}
            for field,keyfun in (("month",lambda x:month(x["setup_t"])),("symbol",lambda x:x["symbol"]),
                                 ("local_state",lambda x:x["state"]),("macro",lambda x:x["macro"])):
                part=defaultdict(list)
                for r in g:part[keyfun(r)].append(r)
                groups[side][arm][field]={k:stats(v) for k,v in sorted(part.items())}
    columns=["event_id","opportunity_id","symbol","side","arm","setup_t","entry_t","deadline","trigger_t",
             "random_delay_bars","state","reference","edge","setup_atr","setup_close","setup_low","setup_high",
             "macro","macro_asof","status","entry_reference","stop","target","nominal_risk_price","nominal_risk_pct",
             "exit_bar_open","exit_observed_by","exit_timing","raw_exit","ambiguous","mfe_r","mae_r",
             "signed_6h_pct","peer_signed_6h_pct","peer_6h_increment_pp"]
    ledger_cols=["status","entry_fill","exit_fill_or_mark","gross_r","slip_r","fee_r","net_r","optimistic_if_ambiguous_net_r"]
    def report_row(r):
        return [r.get(k) for k in columns]+[ledger(r,sc).get(k) for sc in SCENARIOS for k in ledger_cols]
    return dict(ok=True,version=VERSION,protocol=p,benchmark_status="provisional_review" if audit["status"]=="provisional_ohl_review" else "complete",audit=audit,
                counts=dict(anchor_times=len(anchors),symbol_time_anchors=len(anchors)*len(p["symbols"]),
                            side_opportunities=expected//len(ARMS),event_rows=expected,macro_states=len(contexts),
                            cross_15m_ohlc=sum(x["15m_ohlc_checks"] for x in data_integrity.values()),
                            cross_4h_closes=sum(x["4h_close_checks"] for x in data_integrity.values())),
                integrity=dict(local=data_integrity,macro=info4,first_open=iso(first),end_exclusive=iso(end)),
                groups=groups,paired={s:paired(rows,p,s) for s,_ in SIDES},
                detail=dict(columns=columns+[sc+"."+k for sc in SCENARIOS for k in ledger_cols],
                            rows=[report_row(r) for r in rows]),
                limitations=["Q1 2025 development only; all arms are controls, not admitted strategies.",
                "Setup candles are exact 15m aggregations of validated 5m source. Native 15m is an audit reference; discrepancies in O/H/L are disclosed and results provisional pending review. This differs from D3 native 15m inputs.",
                "Each event is independent accounting per unit; overlapping positions, no shared capital, sizing, leverage, funding, live fill or liquidity modeling.",
                "Next-open fill with adverse costs, price guard idealized; all stop/target exits taker-style, adverse same-bar ordering.",
                "24h from anchor is an observation boundary; ongoing positions right-censored and hypothetical net liquidation marks used only for diagnostics. No actual timeout/stale exits.",
                "All opportunities both sides; no-fill zero in primary marked opportunity mean; closed-only outcomes separately vulnerable to censor selection.",
                "Peer comparison is gross fixed 6h same-time same-side price movement, excluding subject; not comparable net bracket R or a tradable basket.",
                "Random delay uniform 1–12 bars within same setup; matched time neighborhood and frozen ATR risk, not exact realized exposure or volatility; conditional triggered comparisons post-selected.",
                "Weekly clustered resampling descriptive; overlaps, within/a cross-week dependencies, repeated future research and limited sample; no significance or strategy admission."])
