#!/usr/bin/env python3
"""Small Trend Long research exchange from original complete or existing compact exports.
Uses compact_base.py beside this file for original export verification. Standard library only.
No engine, DB or trading actions; no retrospective veto or threshold optimization.
"""
import argparse
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from statistics import fmean, median
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
from compact_base import Output, pack_one, require

H = timedelta(hours=1)
REF = "ema_reclaim"
MODE = "channel_break_24h"
EXPANSION = "channel_break_24h_expansion"
CHANNEL_MODES = (MODE, EXPANSION)
GATE_VERSION = "phase19e35c_local_rms_expansion_v1"
REFERENCE_PATH = Path(__file__).resolve().with_name("reference_118.json")
FIELDS = ("entry", "stop", "tp1", "tp2", "tp3")
def stamp(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("naive timestamp")
    return t
def num(v):
    try:
        v=float(v)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):return None
def mean(xs):
    x=[v for v in xs if v is not None]
    return fmean(x) if x else None
def summary(ps):
    w=sum(p["net"] for p in ps if p["net"]>0);l=-sum(p["net"] for p in ps if p["net"]<0)
    return dict(n=len(ps),net=sum(p["net"] for p in ps),gross=sum(p["gross"] for p in ps),
        fees=sum(p["fees"] for p in ps),PF=w/l if l else None,net_expectancy_R=mean(p.get("net_r") for p in ps),
        winners=sum(p["net"]>0 for p in ps),losers=sum(p["net"]<0 for p in ps),
        stopped_before_tp1=sum(p["exit_reason"]=="STOP_LOSS" and not p.get("tp1_hit") for p in ps),
        median_hold_h=median([p["hold_hours"] for p in ps]) if ps else None)
def stats(xs):
    a=[v for v in xs if v is not None]
    return dict(n=len(a),mean=mean(a),median=median(a) if a else None,
                positive_fraction=sum(v>0 for v in a)/len(a) if a else None)
def bucket(x, edges):
    if x is None:return "unavailable"
    for e in edges:
        if x<e:return f"below_{e:g}"
    return f"at_least_{edges[-1]:g}"
def group(ps,fn):
    out=defaultdict(list)
    for p in ps:out[fn(p)].append(p)
    return {k:summary(v) for k,v in sorted(out.items())}
def close(a,b):
    return a is not None and b is not None and math.isclose(float(a),float(b),rel_tol=1e-9,abs_tol=1e-14)
def verify(z, manifest):
    names=[x["path"] for x in manifest["files"]]
    require(len(names)==len(set(names)), "duplicate manifest paths")
    actual=[i.filename for i in z.infolist() if not i.is_dir()]
    require(len(actual)==len(set(actual)),"duplicate archive members")
    require(set(actual)==set(names)|{"research_manifest.json"},"unexpected/missing compact members")
    for item in manifest["files"]:
        h=sha256();n=0
        with z.open(item["path"]) as f:
            for data in iter(lambda:f.read(1<<20),b""):h.update(data);n+=len(data)
        require(h.hexdigest()==item["sha256"] and n==item["bytes"],"compact hash/size mismatch: "+item["path"])
def get(z,p):return json.loads(z.read(p))
def poskey(p):return (stamp(p["decision_time"]),p["symbol"].upper())
def expected_plan(close_price,ctx):
    p,hi,a=close_price,num(ctx.get("range_high")),num(ctx.get("atr1h"))
    if p is None or hi is None or a is None or min(p,hi,a)<=0:return None,"INVALID_LEVELS"
    if p<=hi:return None,"V21_TREND_LONG_NO_CHANNEL_BREAK"
    risk=max(p-(hi-.5*a),.75*a);stop=p-risk;targets=[p+risk*k for k in (1.,2.,3.)]
    if risk>3*a:return None,"STOP_TOO_WIDE"
    if not all(math.isfinite(v) and v>0 for v in (stop,*targets)) or not stop<p<targets[0]<targets[1]<targets[2]:return None,"INVALID_LEVELS"
    return dict(sleeve="trend_long",side="long",entry=p,stop=stop,tp1=targets[0],tp2=targets[1],tp3=targets[2],reason="ENTRY_CANDIDATE"),"ENTRY_CANDIDATE"
def is_context(v):
    return (v.get("regime")=="trending" and (v.get("regime_model") or {}).get("active_state")=="trend_up" and
            (v.get("context") or {}).get("qualified")==1)
def match_plan(a,b):
    return bool(a and b) and all(a.get(k)==b.get(k) for k in ("sleeve","side","reason")) and all(close(a.get(k),b.get(k)) for k in FIELDS)
def expansion_expected(v,t):
    # Independently reconstruct from the logged local volatility source, not the gate telemetry.
    vol=v.get("volatility")
    vals=[]
    for k in ("recent_hourly_rms_pct","prior6d_hourly_rms_pct"):
        value=vol.get(k) if isinstance(vol,dict) else None
        vals.append(value if type(value) in (int,float) and math.isfinite(value) and value>0 else None)
    recent,slow=vals
    ratio=recent/slow if recent is not None and slow is not None else None
    if ratio is None or not math.isfinite(ratio) or ratio<=0:ratio=None
    outcome="unavailable" if ratio is None else "contracting" if ratio<1 else "passed"
    return dict(version=GATE_VERSION,cutoff=t.isoformat(),recent_hourly_rms_pct=recent,
                prior6d_hourly_rms_pct=slow,ratio=ratio,threshold=1.0,outcome=outcome)
def gate_matches(actual,expected):
    if not isinstance(actual,dict):return False
    for k,value in expected.items():
        if k not in actual:return False
        if type(value) in (int,float):
            if type(actual[k]) not in (int,float) or not close(value,actual[k]):return False
        elif actual[k]!=value:return False
    return True
def config_diff(a,b):
    return {k:[a.get(k),b.get(k)] for k in sorted(set(a)|set(b)) if a.get(k)!=b.get(k) or (k in a)!=(k in b)}
def analyze(z,rid,writer):
    prefix=f"run_{rid}/";run=get(z,prefix+"run.json");d=get(z,prefix+"diagnostics.json");cfg=d["config"]
    require(run["status"]=="completed" and cfg.get("strategy_name")=="tradetower_portfolio_v21","completed V2.1 required")
    require(cfg.get("v21_entry_timeframe","1h")=="1h","this diagnostic requires hourly entry mode")
    mode=cfg.get("v21_trend_long_mode",REF);require(mode in (REF,*CHANNEL_MODES),"unknown Trend Long mode")
    positions=get(z,prefix+"position_facts.json");ps=[p for p in positions if p["sleeve"]=="trend_long"]
    isolated=cfg.get("v2_sleeve")=="trend_long"
    warnings=[];errors=Counter();examples=[];proposals={};ctx_rows={};prices={};market={};expected=0;raw_expected=0;gate_counts=Counter();gate_rows=[]
    def issue(reason,t=None,s=None):
        errors[reason]+=1
        if len(examples)<30:examples.append(dict(issue=reason,at=t.isoformat() if t else None,symbol=s))
    if isolated and len(ps)!=len(positions):issue("non_trend_long_position")
    if mode in CHANNEL_MODES and (d.get("router_coverage") or {}).get("off_hour_entry_proposals_observed",0):issue("off_hour_channel_proposal")
    if not isolated:warnings.append("Mixed/non-isolated results are context only, not a fair standalone comparator.")
    if not d["ledger"]["reconciled"] or d.get("position_model_issues") or d.get("model_telemetry_issues") or (d.get("window_coverage") is not None and not d["window_coverage"]["passed"]):issue("base_compactor_checks_require_review")
    if d.get("trend_management_audit") is not None and not d["trend_management_audit"]["passed"]:issue("trend_management_audit_requires_review")
    if mode in CHANNEL_MODES and (not isolated or cfg.get("v21_trend_management","fixed")!="fixed" or cfg.get("v2_btc_alignment") is not True):issue("invalid_channel_experiment_config")
    history=deque(maxlen=721);model_digest=sha256();price_digest=sha256();symbol_hours=0;position_keys={poskey(p) for p in ps}
    # Position metadata is already verified by source compactor. Keep exact recorded fills.
    raw={};position_ids={p["position_id"] for p in ps}
    for line in z.open(prefix+"data/positions.ndjson"):
        r=json.loads(line)
        if r["position_id"] in position_ids:raw[r["position_id"]]=r
    for line in z.open(prefix+"data/logs_compact.ndjson"):
        r=json.loads(line)
        if r["event_type"]!="CYCLE_DECISIONS":continue
        det=r["details_json"];t=stamp(det["timestamp"])
        if t.minute or t.second or t.microsecond:continue
        if t in prices:issue("duplicate_hourly_clock",t);continue
        cl=det.get("snapshot",{}).get("closes",{});prices[t]=cl
        price_digest.update(json.dumps([t.isoformat(),cl],sort_keys=True,separators=(",",":"),allow_nan=False).encode())
        btc=num(cl.get("BTCUSDT"))
        if history and history[-1][0]+H!=t:history.clear()
        if btc is None or btc<=0:history.clear()
        else:history.append((t,btc))
        values=[x[1] for x in history]
        ds=det["decisions"];bd=next((x["v2"] for x in ds if x["symbol"]=="BTCUSDT"),{})
        bv=bd.get("volatility") or {};rms=num(bv.get("recent_hourly_rms_pct"));slow=num(bv.get("prior6d_hourly_rms_pct"))
        # Captured BTC volatility includes the completed trigger bar; no future data.
        bret=100*math.log(values[-1]/values[-2]) if len(values)>=2 else None
        ratio=rms/slow if rms is not None and slow and slow>0 else None
        shock=None if ratio is None or bret is None or not slow else ratio>=2 or bret<=-3*slow
        def ret(n):return 100*(values[-1]/values[-n-1]-1) if len(values)>n else None
        def dd(n):return 100*(values[-1]/max(values[-n-1:])-1) if len(values)>n else None
        earlier=prices.get(t-24*H,{});breadth=[float(x)>float(earlier[s]) for s,x in cl.items() if num(x) and num(earlier.get(s))]
        market[t]=dict(btc_close=btc,btc_1h_log_return_pct=bret,btc_24h_return_pct=ret(24),btc_7d_return_pct=ret(168),
            btc_30d_return_pct=ret(720),btc_7d_peak_drawdown_pct=dd(168),btc_30d_peak_drawdown_pct=dd(720),
            btc_24h_hourly_rms_pct=rms,btc_prior6d_hourly_rms_pct=slow,btc_rms_ratio=ratio,
            btc_downside_sigma=bret/slow if bret is not None and slow and slow>0 else None,
            btc_shock_diagnostic="unavailable" if shock is None else "shock" if shock else "normal",
            breadth_positive_24h=sum(breadth)/len(breadth) if breadth else None,breadth_symbols=len(breadth),
            btc_local_4h_qualified=(bd.get("context") or {}).get("qualified"),
            btc_active_state=(bd.get("regime_model") or {}).get("active_state"))
        syms=[dec["symbol"] for dec in ds]
        symbol_hours+=len(syms)
        if len(syms)!=len(set(syms)) or set(syms)!=set(cfg["symbols"]):issue("hourly_symbol_coverage",t)
        for dec in ds:
            s=dec["symbol"];v=dec.get("v2") or {};key=(t,s)
            model_digest.update(json.dumps([(t.isoformat(),s),v.get("regime_model") or {}],sort_keys=True,separators=(",",":"),allow_nan=False).encode())
            entered=dec.get("action")=="enter" and v.get("sleeve")=="trend_long"
            if isolated and dec.get("action")=="enter" and not entered:issue("non_trend_long_proposal",t,s)
            candidate=is_context(v);aligned=s=="BTCUSDT" or not cfg.get("v2_btc_alignment") or v.get("btc_context")=="bullish"
            if mode in CHANNEL_MODES:
                if entered and not candidate:issue("proposal_outside_confirmed_uptrend",t,s)
                if candidate:
                    ep,er=expected_plan(num(cl.get(s)),v.get("context") or {})
                    q=v.get("trend_long_research") or {}
                    if (q.get("version")!="phase19e35b_trend_long_channel_v1" or q.get("mode")!=mode or
                        q.get("router_outcome")!=er or not close(q.get("close"),cl.get(s)) or
                        not close(q.get("prior24_high"),v["context"].get("range_high")) or
                        not close(q.get("prior_atr1h"),v["context"].get("atr1h"))):
                        issue("channel_telemetry_mismatch",t,s)
                    try:
                        if stamp(q["trigger_open"])+H!=t or stamp(q["prior_cutoff"])+H!=t:issue("channel_clock_mismatch",t,s)
                    except (KeyError,ValueError,TypeError):issue("channel_clock_missing",t,s)
                    raw_candidate=bool(ep and aligned)
                    raw_expected+=raw_candidate
                    want=raw_candidate
                    expected_reason="V2_ENTRY_CANDIDATE" if want else "V2_BTC_ALIGNMENT_REJECTED" if ep else er
                    if mode==EXPANSION and raw_candidate:
                        gate=expansion_expected(v,t);outcome=gate["outcome"];gate_counts[outcome]+=1
                        if not gate_matches(q.get("volatility_gate"),gate):issue("local_volatility_gate_telemetry_mismatch",t,s)
                        want=outcome=="passed"
                        if not want:expected_reason="V21_TREND_LONG_VOLATILITY_"+outcome.upper()
                        gate_rows.append(dict(symbol=s,decision_time=t.isoformat(),gate=gate,
                                              expected_plan=ep,entered=entered,decision_reason=dec.get("reason")))
                    elif "volatility_gate" in q:
                        issue("unexpected_local_volatility_gate",t,s)
                    expected+=want
                    if entered!=want or dec.get("reason")!=expected_reason:issue("channel_proposal_or_reason_mismatch",t,s)
                    if entered and not match_plan(ep,v.get("plan")):issue("channel_geometry_mismatch",t,s)
                    if mode==EXPANSION and raw_candidate and not want and v.get("plan") is not None:
                        issue("blocked_candidate_plan_emitted",t,s)
                elif (v.get("trend_long_research") or {}).get("volatility_gate") is not None:
                    issue("local_volatility_gate_outside_channel_context",t,s)
            if not entered and key not in position_keys:continue
            ctx=v.get("context") or {};m=v.get("regime_model") or {};vol=v.get("volatility") or {};a=num(ctx.get("atr1h"));px=num(cl.get(s));plan=v.get("plan") or {}
            local_recent=num(vol.get("recent_hourly_rms_pct"));local_slow=num(vol.get("prior6d_hourly_rms_pct"))
            rec=dict(symbol=s,decision_time=t.isoformat(),entered=entered,mode=mode,decision_reason=dec.get("reason"),
                plan=plan,model_probability=(m.get("probabilities") or {}).get("trend_up"),model_most_likely=m.get("most_likely"),
                structure_proxy=m.get("structure_proxy"),btc_context=v.get("btc_context"),btc_corr=v.get("btc_return_correlation72h"),
                local_atr_pct=100*a/px if a and px else None,local_rms_ratio=local_recent/local_slow if local_recent is not None and local_slow and local_slow>0 else None,
                local_rms_pct=local_recent,local_efficiency4h=ctx.get("efficiency4h"),
                stop_distance_pct=100*(px-num(plan["stop"]))/px if px and num(plan.get("stop")) is not None else None,
                **market[t])
            ctx_rows[key]=rec
            if entered:
                if key in proposals:issue("duplicate_proposal_id",t,s)
                proposals[key]=rec
    # Independently recover window/digests from older compact exports (before E3.4).
    lo,hi=stamp(cfg["start_time"]),stamp(cfg["end_time"])
    cycle_expected=int((hi-lo).total_seconds()//300)+1
    first_hour=lo.replace(minute=0,second=0,microsecond=0)+H
    last_hour=(hi+timedelta(minutes=5)).replace(minute=0,second=0,microsecond=0)
    n_hours=int((last_hour-first_hour).total_seconds()//3600)+1
    first_eq=last_regular=None;points=0
    for line in z.open(prefix+"data/equity_curve.ndjson"):
        rr=json.loads(line);ts=stamp(rr["timestamp"]);points+=1
        if first_eq is None:first_eq=ts
        if ts.microsecond==0:last_regular=ts
    completions=d.get("completion",[]);cycles=completions[0].get("cycle_count") if len(completions)==1 else None
    wc=dict(expected_inclusive_open_cycles=cycle_expected,recorded_cycles=cycles,expected_hourly_cycles=n_hours,
        observed_hourly_cycles=len(prices),equity_points=points,first_equity_close=first_eq.isoformat() if first_eq else None,
        last_regular_equity_close=last_regular.isoformat() if last_regular else None,
        passed=(cycles==cycle_expected and points==cycle_expected+1 and first_eq==lo+timedelta(minutes=5) and last_regular==hi+timedelta(minutes=5)
                and set(prices)=={first_hour+i*H for i in range(n_hours)} and symbol_hours==n_hours*len(cfg["symbols"])))
    if cfg.get("cycle_timeframe")!="5m" or not wc["passed"]:issue("window_coverage_mismatch")
    md,pd=model_digest.hexdigest(),price_digest.hexdigest()
    if d.get("hourly_model_digest") and d["hourly_model_digest"]!=md:issue("model_digest_mismatch")
    if d.get("hourly_price_digest") and d["hourly_price_digest"]!=pd:issue("price_digest_mismatch")
    for key,q in proposals.items():
        t,s=key;px=num(prices[t].get(s))
        q["forward_close_marks_pct"]={str(h):100*(float(prices[t+h*H][s])/px-1) if px and s in prices.get(t+h*H,{}) else None for h in (6,24,72)}
    enriched=[]
    for p in ps:
        key=poskey(p);q=proposals.get(key);r=raw.get(p["position_id"],{});v=(r.get("metadata_json") or {}).get("debug",{}).get("v2",{})
        if q is None:issue("position_without_logged_proposal",*key)
        if mode in CHANNEL_MODES:
            if not match_plan((q or {}).get("plan"),v.get("plan")):issue("position_plan_link_mismatch",*key)
            if (v.get("trend_long_research") or {}).get("mode")!=mode:issue("position_mode_missing",*key)
            if mode==EXPANSION:
                gate=expansion_expected(v,key[0])
                if gate["outcome"]!="passed" or not gate_matches((v.get("trend_long_research") or {}).get("volatility_gate"),gate):
                    issue("position_expansion_gate_mismatch",*key)
        if r.get("entry_time") and stamp(r["entry_time"])<key[0]:issue("position_before_decision",*key)
        enriched.append({**p,"entry_context":q or ctx_rows.get(key,{}),"actual_entry":r.get("entry_price"),"actual_exit":r.get("exit_price"),
            "actual_exit_time":r.get("exit_time"),"actual_size":r.get("size")})
    if len(set(poskey(p) for p in ps))!=len(ps):issue("duplicate_positions_per_proposal")
    def attr(name):return lambda p:p["entry_context"].get(name)
    groups={"month":group(enriched,lambda p:p["entry_month"]),
        "decision_day":group(enriched,lambda p:stamp(p["decision_time"]).date().isoformat()),"symbol":group(enriched,lambda p:p["symbol"]),
        "exit":group(enriched,lambda p:p["exit_reason"]),"shock_diagnostic":group(enriched,lambda p:attr("btc_shock_diagnostic")(p) or "unavailable"),
        "BTC_4h_qualified":group(enriched,lambda p:str(attr("btc_local_4h_qualified")(p))),
        "BTC_RMS_ratio":group(enriched,lambda p:bucket(attr("btc_rms_ratio")(p),[.75,1,1.5,2])),
        "BTC_7d_return_pct":group(enriched,lambda p:bucket(attr("btc_7d_return_pct")(p),[-10,-5,0,5])),
        "BTC_30d_peak_drawdown_pct":group(enriched,lambda p:bucket(attr("btc_30d_peak_drawdown_pct")(p),[-20,-10,-5])),
        "local_RMS_ratio":group(enriched,lambda p:bucket(attr("local_rms_ratio")(p),[.75,1,1.5,2])),
        "local_ATR_pct":group(enriched,lambda p:bucket(attr("local_atr_pct")(p),[.5,1,2,3])),
        "probability":group(enriched,lambda p:bucket(attr("model_probability")(p),[.65,.8,.9])),
        "BTC_breadth_24h":group(enriched,lambda p:bucket(attr("breadth_positive_24h")(p),[.25,.5,.75]))}
    april=[p for p in enriched if p["entry_month"]=="2025-04"]
    proposal_groups={k:dict(n=len(qs),forward={str(h):stats(q["forward_close_marks_pct"][str(h)] for q in qs) for h in (6,24,72)}) for k in ("shock","normal","unavailable") for qs in [[q for q in proposals.values() if q["btc_shock_diagnostic"]==k]]}
    ref_comparison=None
    if mode==EXPANSION:
        ref=json.loads(REFERENCE_PATH.read_text())
        diff=config_diff(ref["config"],cfg)
        comparable=set(diff)=={"v21_trend_long_mode"}
        model_matches=md==ref["hourly_model_digest"];price_matches=pd==ref["hourly_price_digest"]
        keys_expected={poskey(p):p["plan"] for p in ref["expected_proposals"]}
        keys_actual=set(proposals)
        missing=set(keys_expected)-keys_actual;extra=keys_actual-set(keys_expected)
        wrong=[k for k in keys_actual & set(keys_expected) if not match_plan(keys_expected[k],proposals[k]["plan"])]
        gate_count_matches=(raw_expected==ref["proposal_count"] and
            all(gate_counts[k]==ref[k] for k in ("passed","contracting","unavailable")))
        ref_comparison=dict(reference_run=118,config_differences=diff,only_entry_mode_differs=comparable,
            model_digest_matches=model_matches,price_digest_matches=price_matches,
            expected_funnel={k:ref[k] for k in ("proposal_count","passed","contracting","unavailable")},
            gate_count_matches=gate_count_matches,missing_expected_proposals=len(missing),
            unexpected_proposals=len(extra),changed_plan_count=len(wrong),
            passed=comparable and model_matches and price_matches and gate_count_matches and not missing and not extra and not wrong)
        if not ref_comparison["passed"]:issue("run118_reference_parity_requires_review")
    report=dict(run_id=rid,mode=mode,isolated=isolated,config=cfg,window=d["window"],run_metrics=d["run_metrics"],
        ledger=d["ledger"],window_coverage=wc,hourly_model_digest=md,
        hourly_price_digest=pd,source_members_verified=d["source_members_verified"],
        summary=summary(enriched),proposal_count=len(proposals),expected_channel_proposals=expected if mode in CHANNEL_MODES else None,
        raw_aligned_channel_candidates=raw_expected if mode in CHANNEL_MODES else None,
        volatility_gate_funnel=dict(gate_counts) if mode==EXPANSION else None,reference_118_comparison=ref_comparison,
        proposal_quarters=dict(Counter(f"Q{(k[0].month-1)//3+1}" for k in proposals)),proposal_groups=proposal_groups,
        breakdowns=groups,april=summary(april),april_by_shock=group(april,lambda p:attr("btc_shock_diagnostic")(p) or "unavailable"),
        april_positions=sorted(april,key=lambda p:p["decision_time"]),worst_20=sorted(enriched,key=lambda p:p["net"])[:20],
        audit=dict(passed=not errors,issues=dict(errors),examples=examples),warnings=warnings,
        note="All bins are descriptive and pre-entry only. Shock is 24h RMS >=2x prior 6d RMS OR latest completed hourly BTC log return <= -3x prior 6d RMS. Not a trading gate or an economic-news classifier. Missing history unavailable. 7d/30d use contiguous exported hours; first days censored. Forward marks overlap, before costs, not realized P&L. April groups by entry month.")
    writer.json(prefix+"trend_positions.json",enriched,"All Trend Long fills with decision context and actual exits")
    writer.json(prefix+"trend_proposals.json",list(proposals.values()),"All Trend Long proposals, including unfilled")
    writer.json(prefix+"BTC_hourly_context.json",[{**q,"time":t.isoformat()} for t,q in sorted(market.items())],"Hourly BTC and breadth context; no news labels")
    if mode==EXPANSION:
        writer.json(prefix+"channel_gate_candidates.json",gate_rows,"All raw aligned channel candidates, including rejected, with independent gate reconstruction")
    for member in ("daily_equity.json","analytics/robustness_default.json"):
        if prefix+member in z.namelist():
            writer.write(prefix+member,[z.read(prefix+member)],"Verified original compact daily equity or default Monte Carlo")
        else:
            warnings.append(member+" unavailable in input; no reconstruction")
    writer.json(prefix+"run.json",run,"Original persisted run configuration")
    writer.json(prefix+"base_diagnostics.json",d,"Existing integrity and ledger checks")
    writer.json(prefix+"trend_diagnostics.json",report,"Whole-position, proposal and causal market-context diagnostics")
    writer.write(prefix+"source_manifest.json",[z.read(prefix+"source_manifest.json")],"Original source manifest")
    print(f"Run {rid}: {mode}; {len(ps)} fills, {len(proposals)} proposals; net {report['summary']['net']:.2f}; audit {'PASS' if not errors else 'REVIEW'}",flush=True)
    if mode==EXPANSION:
        print(f"  Raw channel {raw_expected}; local gate {dict(gate_counts)}; Run 118 comparator {'PASS' if ref_comparison['passed'] else 'REVIEW'}",flush=True)
    return report
def compare(reports):
    result=[]
    for i,a in enumerate(reports):
        for b in reports[i+1:]:
            ac={**a["config"],"v21_trend_long_mode":a["mode"]};bc={**b["config"],"v21_trend_long_mode":b["mode"]}
            diff={k:[ac.get(k),bc.get(k)] for k in sorted(set(ac)|set(bc)) if ac.get(k)!=bc.get(k) or (k in ac)!=(k in bc)}
            result.append(dict(runs=[a["run_id"],b["run_id"]],config_differences=diff,only_entry_mode_differs=set(diff)=={"v21_trend_long_mode"},
                isolated=a["isolated"] and b["isolated"],window_matches=a["window"]==b["window"],
                model_digest_matches=a["hourly_model_digest"]==b["hourly_model_digest"],price_digest_matches=a["hourly_price_digest"]==b["hourly_price_digest"],
                audit_pass=a["audit"]["passed"] and b["audit"]["passed"]))
    return result
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archives",type=Path,nargs="+");p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    require(not a.out.exists(),"Output already exists; refusing overwrite.")
    require(a.out.parent.is_dir(),"Output directory missing")
    with TemporaryDirectory(dir=a.out.parent) as temp:
        root=Path(temp);dest=root/"research.zip";reports=[];ids=set()
        with ZipFile(dest,"w",compression=ZIP_DEFLATED,compresslevel=6) as dst:
            w=Output(dst)
            for i,src in enumerate(a.archives):
                with ZipFile(src) as zz:
                    compact="research_manifest.json" in zz.namelist()
                if compact:cp=src
                else:
                    cp=root/f"verified_{i}.zip"
                    with ZipFile(cp,"w",compression=ZIP_DEFLATED,compresslevel=3) as z:
                        ow=Output(z);rep=pack_one(ow,src)
                        z.writestr("research_manifest.json",json.dumps(dict(sources=[dict(run_id=rep["run_id"])],files=ow.files)))
                with ZipFile(cp) as z:
                    manifest=get(z,"research_manifest.json");verify(z,manifest)
                    for source in manifest["sources"]:
                        rid=source["run_id"];require(str(rid) not in ids,"Duplicate run ID");ids.add(str(rid))
                        require(f"run_{rid}/position_facts.json" in z.namelist(),"Input must be a prior full compact export, not a slim trend exchange")
                        reports.append(analyze(z,rid,w))
                if not compact:cp.unlink()
            w.json("comparison.json",compare(reports),"Configuration, market and audit parity")
            w.json("research_summary.json",[{"run_id":r["run_id"],"mode":r["mode"],"isolated":r["isolated"],"summary":r["summary"],"april":r["april"],"proposal_count":r["proposal_count"],"volatility_gate_funnel":r.get("volatility_gate_funnel"),"reference_118_comparison":r.get("reference_118_comparison"),"audit":r["audit"]} for r in reports],"Headline metrics")
            dst.writestr("research_manifest.json",json.dumps(dict(schema="tradetower_phase19e35c_slim_trend_long_v1",sources=[dict(run_id=r["run_id"]) for r in reports],files=w.files),indent=2))
        with ZipFile(dest) as z:verify(z,get(z,"research_manifest.json"))
        os.link(dest,a.out)
    print(f"Saved {a.out} ({a.out.stat().st_size/1048576:.2f} MiB). Original archives unchanged.",flush=True)
if __name__=="__main__":main()
