#!/usr/bin/env python3
"""Compact complete TradeTower V2.1 and V2.0 backtest export ZIPs for offline comparison.

python3 tradetower_compact_phase19e35.py E35-A.zip E35-C.zip --out phase19e35_AC_research.zip
Optional: --training-report phase19e2_training_report.json
Python 3.9+; standard library only. Original ZIPs unchanged; no DB/network.
Supports nested export folders (including macOS re-zipped folders).
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, BadZipFile

NAME = "tradetower_portfolio_v2"
V21 = "tradetower_portfolio_v21"
NAMES = (NAME, V21)
STATES = ("trend_up", "trend_down", "sideways", "compression", "reversal_up", "reversal_down", "chop")
SLEEVES = ("trend_long", "trend_short", "range_long", "range_short",
           "breakout_long", "breakout_short")
REQUIRED = ("run.json", "data/positions.ndjson", "data/exit_legs.ndjson",
            "data/orders.ndjson", "data/position_events.ndjson", "data/metrics.ndjson",
            "data/logs.ndjson", "data/equity_curve.ndjson")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def obj(x):
    return x if isinstance(x, dict) else {}


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError):
        return None


def number(x, label):
    v = num(x)
    require(v is not None, f"Invalid number: {label}={x!r}")
    return v


def label(x):
    return "unknown" if x is None or x == "" else str(x)


def stamp(x):
    t = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    require(t.tzinfo is not None, f"Naive timestamp {x!r}")
    return t.astimezone(dt.timezone.utc)


def encoded(x):
    return (json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + "\n").encode("utf-8")


def finite_json(text):
    # Some non-critical diagnostic fields can contain NaN in older exporters.
    # Keep them missing, not a non-standard JSON literal.
    return json.loads(text, parse_constant=lambda _: None)


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-5)


def select(d, keys):
    return {k: d[k] for k in keys if k in d}


def trim(d):
    """Drop bulky repeated raw price/feature histories, not core V2 facts."""
    if isinstance(d, dict):
        return {k: trim(v) for k, v in d.items()
                if k not in ("market_snapshot_v2", "timeframe_history", "close_history")
                and not (k in ("candles", "execution_slots") and isinstance(v, list))}
    if isinstance(d, list):
        return [trim(v) for v in d]
    return d


class Source:
    def __init__(self, z):
        self.z = z
        counts = collections.Counter(i.filename for i in z.infolist() if not i.is_dir())
        self.counts = counts
        manifests = [n for n in counts if n.rsplit("/", 1)[-1] == "manifest.json"
                     and "__MACOSX" not in n.split("/")]
        require(len(manifests) == 1 and counts[manifests[0]] == 1,
                "Expected exactly one complete TradeTower manifest.json; use the original export ZIP. "
                f"First members: {list(counts)[:12]}")
        self.prefix = manifests[0][:-len("manifest.json")]
        self.raw_manifest = z.read(manifests[0])
        self.manifest = finite_json(self.raw_manifest)
        require(self.manifest.get("complete") is True, "Source export is not marked complete")
        items = self.manifest.get("files")
        require(isinstance(items, list), "Manifest missing file inventory")
        self.files = {}
        for m in items:
            key = m["path"]
            require(key not in self.files and counts.get(self.prefix + key) == 1,
                    f"Duplicate or missing archive member {key}")
            self.files[key] = m
        require(set(REQUIRED) <= set(self.files),
                f"Missing required export files: {sorted(set(REQUIRED) - set(self.files))}")
        self.verified = set()
        self.run_id = self.manifest["run_id"]

    def check(self, name, h, nbytes, rows=None):
        m = self.files[name]
        require(h.hexdigest() == m.get("sha256"), f"SHA-256 mismatch: {name}")
        require(nbytes == m.get("bytes"), f"Byte-count mismatch: {name}")
        if rows is not None:
            require(rows == m.get("rows"), f"Row-count mismatch: {name}")
        self.verified.add(name)

    def chunks(self, name):
        h, nb = hashlib.sha256(), 0
        with self.z.open(self.prefix + name) as src:
            for b in iter(lambda: src.read(1024 * 1024), b""):
                h.update(b)
                nb += len(b)
                yield b
        self.check(name, h, nb)

    def read_json(self, name):
        return finite_json(b"".join(self.chunks(name)))

    def rows(self, name):
        h, n, nb = hashlib.sha256(), 0, 0
        with self.z.open(self.prefix + name) as src:
            for line in src:
                h.update(line)
                n += 1
                nb += len(line)
                r = finite_json(line)
                require(isinstance(r, dict) and str(r.get("run_id")) == str(self.run_id),
                        f"Unexpected row/run_id in {name} line {n}")
                yield r
        self.check(name, h, nb, n)


class Output:
    def __init__(self, z):
        self.z = z
        self.files = []

    def write(self, path, chunks, note):
        digest = hashlib.sha256()
        n = 0
        with self.z.open(path, "w", force_zip64=True) as dst:
            for b in chunks:
                dst.write(b)
                digest.update(b)
                n += len(b)
        self.files.append(dict(path=path, bytes=n, sha256=digest.hexdigest(), note=note))

    def json(self, path, value, note):
        self.write(path, [encoded(value)], note)


def summarize(rows):
    n = len(rows)
    vals = [r["net"] for r in rows]
    wins = sum(v > 0 for v in vals)
    loss = -math.fsum(v for v in vals if v < 0)
    win = math.fsum(v for v in vals if v > 0)
    rs = [r["net_r"] for r in rows if r["net_r"] is not None]
    mfe = [r["mfe_r"] for r in rows if r["mfe_r"] is not None]
    mae = [r["mae_r"] for r in rows if r["mae_r"] is not None]
    return dict(positions=n, wins=wins, losses=sum(v < 0 for v in vals),
                flat=sum(v == 0 for v in vals), net_pnl=math.fsum(vals),
                fees=math.fsum(r["fees"] for r in rows), gross_pnl=math.fsum(r["gross"] for r in rows),
                gross_winning_net=win, gross_losing_net=loss, position_pf=win/loss if loss else None,
                win_rate_pct=100*wins/n if n else None, expectancy_net=math.fsum(vals)/n if n else None,
                r_count=len(rs), expectancy_r=statistics.fmean(rs) if rs else None,
                median_mfe_r=statistics.median(mfe) if mfe else None,
                median_mae_r=statistics.median(mae) if mae else None,
                median_hold_hours=statistics.median(r["hold_hours"] for r in rows) if n else None)


def grouped(rows, keys):
    groups = collections.defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    return [{**dict(zip(keys, k)), **summarize(rs)} for k, rs in sorted(groups.items())]


def project_position(r):
    m = obj(r.get("metadata_json"))
    d = obj(m.get("debug"))
    # Keep original sizing, lifecycle and MFE/MAE, V2 plan/features and risk.
    cp = trim({k: v for k, v in m.items() if k != "debug"})
    cp["debug"] = trim(select(d, ("v2", "strategy_signal", "production_risk",
                                  "cycle_index", "timestamp")))
    return {**r, "metadata_json": cp}


def project_leg(r):
    return {**r, "debug_components": trim(select(obj(r.get("debug_components")),
                  ("v2", "exit_leg_accounting", "cycle_index", "timestamp")))}


def probability_band(p):
    if p is None: return "not_recorded"
    if p < .45: return "<45%"
    if p < .65: return "45–65%"
    if p < .80: return "65–80%"
    if p < .90: return "80–90%"
    return "90–100%"


def model_errors(model, expected_sha, decision_time=None):
    """No inferred probabilities or state labels; record telemetry discrepancies."""
    errors=[]
    probs=obj(model.get("probabilities"))
    vs=[num(probs.get(k)) for k in STATES]
    if set(probs)!=set(STATES) or any(p is None or p<0 or p>1 for p in vs) or abs(sum(vs)-1)>1e-8:
        errors.append("invalid_probability_vector")
    elif model.get("most_likely")!=STATES[max(range(len(STATES)),key=vs.__getitem__)]:
        errors.append("argmax_mismatch")
    active=model.get("active_state")
    if active is not None and active not in STATES: errors.append("unknown_active_state")
    if not expected_sha or model.get("model_sha256")!=expected_sha: errors.append("model_sha256_mismatch_or_missing")
    if decision_time is not None:
        try:
            if stamp(model.get("feature_cutoff"))!=decision_time-dt.timedelta(hours=1):errors.append("feature_cutoff_mismatch")
        except (ValueError,TypeError):errors.append("feature_cutoff_missing_or_invalid")
    return errors


def timing_errors(v, symbol, ts, expected_sha):
    timing=obj(v.get("entry_timing"));model=obj(v.get("regime_model"))
    errs=[]
    try:
        anchor=stamp(timing.get("hourly_anchor"))
        if anchor!=ts.replace(minute=0,second=0,microsecond=0):errs.append("wrong_hourly_anchor")
        if ts.minute%5 or ts.second or ts.microsecond:errs.append("wrong_trigger_clock")
        if stamp(timing.get("previous_open"))!=ts-dt.timedelta(minutes=10):errs.append("previous_open_mismatch")
        if stamp(timing.get("trigger_open"))!=ts-dt.timedelta(minutes=5) or stamp(timing.get("trigger_close"))!=ts:errs.append("trigger_clock_mismatch")
        if stamp(v.get("decision_time"))!=ts:errs.append("decision_time_mismatch")
        if timing.get("setup_id")!=symbol+"|"+anchor.isoformat():errs.append("setup_id_mismatch")
        errs.extend(model_errors(model,expected_sha,anchor))
    except (TypeError,ValueError,KeyError):
        errs.append("missing_or_invalid_timing")
    if timing.get("mode")!="5m":errs.append("mode_mismatch")
    return errs

def model_fingerprint(model):
    return hashlib.sha256(json.dumps(model,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def range_issues(v, ts):
    """Audit recorded planned sweep/reclaim geometry; not a candle-source audit."""
    q=obj(v.get("range_research")); plan=obj(v.get("plan")); ctx=obj(v.get("context"))
    errs=[]
    if q.get("mode")!="sweep_reclaim" or q.get("version")!="phase19e32_failed_auction_v1":
        errs.append("range_mode_or_version_missing")
    try:
        if (stamp(q.get("trigger_close"))!=ts or stamp(q.get("trigger_open"))!=ts-dt.timedelta(hours=1)
            or stamp(q.get("range_end"))!=ts-dt.timedelta(hours=1)
            or stamp(q.get("range_start"))!=ts-dt.timedelta(hours=25)
            or ts.minute or ts.second or ts.microsecond):
            errs.append("range_clock_mismatch")
        lo,hi,mid,a=(number(q.get(k),k) for k in ("support","resistance","midpoint","atr1h"))
        ohlc=obj(q.get("trigger_ohlc"));low,high,close_=(number(ohlc.get(k),k) for k in ("low","high","close"))
        p,stop,tp1,tp2,tp3=(number(plan.get(k),k) for k in ("entry","stop","tp1","tp2","tp3"))
        approx=lambda x,y: math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-14)
        if not (q.get("first_half_two_sided") is True and q.get("second_half_two_sided") is True and lo>0 and a>0 and 2*a<=hi-lo<=10*a
                and approx(mid,(lo+hi)/2) and approx(lo,number(ctx.get("range_low"),"range_low"))
                and approx(hi,number(ctx.get("range_high"),"range_high")) and approx(p,close_)):
            errs.append("range_balance_or_context_mismatch")
        long=plan.get("side")=="long"; direction=1 if long else -1
        if plan.get("side") not in ("long","short") or plan.get("sleeve")!=("range_long" if long else "range_short"):
            errs.append("range_side_mismatch")
        if long:
            valid=low<lo and high<=hi and lo<p<=lo+.25*(hi-lo)
            structural=low-.25*a
        else:
            valid=high>hi and low>=lo and hi-.25*(hi-lo)<=p<hi
            structural=high+.25*a
        if not valid or q.get("lower_sweep") is not long or q.get("upper_sweep") is not (not long):
            errs.append("range_sweep_or_reclaim_mismatch")
        risk=max(direction*(p-structural),.75*a)
        if not (risk<=3*a and approx(stop,p-direction*risk) and approx(tp1,p+(mid-p)*2/3)
                and approx(tp2,p+(mid-p)*5/6) and approx(tp3,mid) and direction*(tp1-p)>=(1-1e-9)*risk):
            errs.append("range_stop_or_targets_mismatch")
        if obj(v.get("regime_model")).get("active_state")!="sideways" or v.get("regime")!="sideways":
            errs.append("range_state_mismatch")
    except (TypeError,ValueError,KeyError,ZeroDivisionError):
        errs.append("range_geometry_missing_or_invalid")
    return errs

EDGE_MODE="sweep_or_edge_short"
RETEST_MODE="sweep_retest_short"
EDGE_VERSION="phase19e35_range_short_edge_v1"
RETEST_VERSION="phase19e35_range_short_retest_v1"


def edge_issues(v,ts):
    """Independent audit of the supplemental no-sweep plan (not reference sweep)."""
    q=obj(v.get("range_research"));e=obj(v.get("range_edge_research"))
    p=obj(v.get("plan"));ctx=obj(v.get("context"));errs=[]
    eq=lambda a,b:math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-14)
    try:
        if (q.get("mode")!="sweep_reclaim" or q.get("version")!="phase19e32_failed_auction_v1" or
            e.get("mode")!=EDGE_MODE or e.get("version")!=EDGE_VERSION or e.get("outcome")!="proposed" or
            e.get("reference_reason")!="V21_RANGE_NO_BOUNDARY_SWEEP" or e.get("subtype")!="upper_edge_no_sweep"):
            errs.append("edge_contract")
        if stamp(q["trigger_close"])!=ts or stamp(q["trigger_open"])!=ts-dt.timedelta(hours=1) or stamp(q["range_end"])!=ts-dt.timedelta(hours=1) or stamp(q["range_start"])!=ts-dt.timedelta(hours=25) or ts.minute or ts.second or ts.microsecond:
            errs.append("edge_clock")
        lo,hi,mid,a=[number(q[k],k) for k in ("support","resistance","midpoint","atr1h")]
        o,h,l,c=[number(q["trigger_ohlc"][k],k) for k in ("open","high","low","close")]
        entry,stop,tp1,tp2,tp3=[number(p[k],k) for k in ("entry","stop","tp1","tp2","tp3")]
        if not (lo>0 and a>0 and 2*a<=hi-lo<=10*a and eq(mid,(lo+hi)/2) and
            eq(lo,number(ctx["range_low"],"range_low")) and eq(hi,number(ctx["range_high"],"range_high")) and
            q.get("first_half_two_sided") is True and q.get("second_half_two_sided") is True and
            q.get("lower_sweep") is False and q.get("upper_sweep") is False and lo<=l<=min(o,c)<=max(o,c)<=h<=hi and
            hi-.25*(hi-lo)<=c<hi and c<o and eq(entry,c)):
            errs.append("edge_geometry")
        structural=hi+.25*a;risk=max(structural-c,.75*a)
        if not (p.get("side")=="short" and p.get("sleeve")=="range_short" and
                v.get("regime")=="sideways" and obj(v.get("regime_model")).get("active_state")=="sideways" and
                risk<=3*a and eq(stop,c+risk) and eq(tp1,c+(mid-c)*2/3) and eq(tp2,c+(mid-c)*5/6) and eq(tp3,mid) and
                entry-tp1 >= (1-1e-9)*risk and stop>entry>tp1>tp2>tp3>0):
            errs.append("edge_levels_or_state")
        if not (eq(number(e["structural_stop"],"structural_stop"),structural) and eq(number(e["risk_atr"],"risk_atr"),risk/a) and eq(number(e["tp1_r"],"tp1_r"),(entry-tp1)/risk)):
            errs.append("edge_diagnostics")
    except (KeyError,ValueError,TypeError,ZeroDivisionError):
        errs.append("edge_missing_or_invalid")
    return errs


def edge_expected(v):
    """Recompute eligibility/outcome from the reference no-sweep observation."""
    q=obj(v.get("range_research"))
    if not (q.get("lower_sweep") is False and q.get("upper_sweep") is False and
            q.get("first_half_two_sided") is True and q.get("second_half_two_sided") is True):
        return None
    hi,lo,mid,a=[number(q[k],k) for k in ("resistance","support","midpoint","atr1h")]
    b=obj(q.get("trigger_ohlc"));o,c=[number(b[k],k) for k in ("open","close")]
    if not hi-.25*(hi-lo)<=c<hi:return None
    if c>=o:return "non_bearish_close"
    risk=max(hi+.25*a-c,.75*a)
    if risk>3*a:return "stop_too_wide"
    t1=c+(mid-c)*2/3;t2=c+(mid-c)*5/6
    if c-t1<(1-1e-9)*risk:return "insufficient_room_to_tp1"
    if not c+risk>c>t1>t2>mid>0:return "invalid_levels"
    return "proposed"


def seed_issues(seed,symbol,ts,expected_sha):
    try:
        fake=dict(range_research=seed["range_research"],plan=seed["plan"],context=seed["context"],regime="sideways",regime_model=dict(active_state=seed["active_state"]))
        errs=range_issues(fake,ts)
        if (seed["setup_id"]!=symbol+"|"+ts.isoformat() or stamp(seed["signal_time"])!=ts or
                stamp(seed["expiry"])!=ts+dt.timedelta(hours=1) or stamp(seed["feature_cutoff"])!=ts-dt.timedelta(hours=1) or
                seed["model_sha256"]!=expected_sha or seed["plan"].get("sleeve")!="range_short"):
            errs.append("retest_seed_identity_or_clock")
        return errs
    except (KeyError,ValueError,TypeError):return ["retest_seed_invalid"]


def retest_expected(seed,r,v,ts):
    """Recompute retest verdict from the recorded original seed and completed bar."""
    if ts!=stamp(seed["expiry"]):return "clock_gap",None
    model=obj(v.get("regime_model"))
    ctx=obj(v.get("context"))
    if not (model.get("active_state")=="sideways" and v.get("regime")=="sideways" and
            ctx.get("subregime")=="confirmed_range" and not model.get("reset",False)):
        return "context_invalid",None
    b=obj(r.get("retest_ohlc"))
    if not b:return "data_gap",None
    o,h,l,c=[number(b[k],k) for k in ("open","high","low","close")]
    if not (stamp(r["retest_open"])==ts-dt.timedelta(hours=1) and 0<l<=min(o,c)<=max(o,c)<=h):
        return "data_gap",None
    q=seed["range_research"];lo,hi,mid,a=[number(q[k],k) for k in ("support","resistance","midpoint","atr1h")]
    stop=number(seed["plan"]["stop"],"stop")
    if h>=number(q["trigger_ohlc"]["high"],"seed_high"):return "seed_high_invalidated",None
    if l<=mid:return "midpoint_already_touched",None
    if not (h>=hi and hi-.25*(hi-lo)<=c<hi and c<o):return "no_retest_rejection",None
    risk=stop-c;tp1=c+(mid-c)*2/3;tp2=c+(mid-c)*5/6
    if not .75*a<=risk<=3*a:return "risk_outside_frozen_atr_bounds",None
    if c-tp1<(1-1e-9)*risk:return "insufficient_room_to_tp1",None
    if not stop>c>tp1>tp2>mid>0:return "invalid_levels",None
    return "proposed",dict(sleeve="range_short",side="short",entry=c,stop=stop,tp1=tp1,tp2=tp2,tp3=mid,reason="ENTRY_CANDIDATE")


def audit_retest(events,positions,cfg,last_close,edges):
    issues=collections.Counter();examples=[];seeds={};resolved={};proposal_keys={}
    def add(err,setup=None):
        issues[err]+=1
        if len(examples)<30:examples.append(dict(issue=err,setup_id=setup))
    for symbol,ts,v,action in events:
        r=obj(v.get("range_retest"));seed=r.get("new_setup");res=r.get("resolution")
        if r.get("mode")!=RETEST_MODE or r.get("version")!=RETEST_VERSION:
            add("retest_event_contract")
        if (r.get("reference_action")=="enter")!=bool(seed):add("retest_missing_or_spurious_seed")
        if bool(res and res.get("outcome")=="proposed")!=(action=="enter"):add("retest_action_mismatch")
        if res:
            sid=res.get("setup_id");original=seeds.get(sid)
            if original is None or original!=res.get("seed") or sid in resolved:add("retest_unmatched_or_duplicate_resolution",sid)
            else:
                try:
                    if stamp(res["resolution_time"])!=ts or (sid.split("|")[0]!=symbol):add("retest_resolution_clock",sid)
                    expected,plan=retest_expected(original,res,v,ts)
                    actual=res.get("plan")
                    same=actual==plan or (isinstance(plan,dict) and isinstance(actual,dict) and set(plan)==set(actual) and
                        all(math.isclose(plan[k],actual[k],rel_tol=1e-10,abs_tol=1e-14) if isinstance(plan[k],(float,int)) and isinstance(actual[k],(float,int)) else plan[k]==actual[k] for k in plan))
                    if res.get("outcome")!=expected or not same:add("retest_resolution_verdict",sid)
                    if expected=="clock_gap":add("retest_clock_gap",sid)
                    if expected=="proposed":
                        if v.get("plan")!=actual:add("retest_trade_plan_mismatch",sid)
                        proposal_keys[(symbol,ts.isoformat())]=sid
                except (KeyError,ValueError,TypeError,ZeroDivisionError):add("retest_resolution_invalid",sid)
            resolved[sid]=res
        if seed:
            sid=seed.get("setup_id")
            if sid in seeds:add("retest_duplicate_seed",sid)
            for err in seed_issues(seed,symbol,ts,cfg.get("v2_model_sha256")):add(err,sid)
            seeds[sid]=seed
    for sid,seed in seeds.items():
        try:
            if sid not in resolved and (last_close is None or stamp(seed["expiry"])<=last_close):
                add("retest_unresolved_before_window_end",sid)
        except (ValueError,TypeError,KeyError):add("retest_expiry_invalid",sid)
    by_setup={}
    for p in positions:
        r=obj(obj(p.get("range_retest")).get("resolution"));sid=r.get("setup_id")
        try:
            d=stamp(p["decision_time"])
            if (p["sleeve"]!="range_short" or proposal_keys.get((p["symbol"],d.isoformat()))!=sid or
                not sid or sid in by_setup or r!=resolved.get(sid) or p.get("planned_levels")!=r.get("plan") or stamp(p["entry_time"])<d):
                add("retest_position_link",sid)
        except (KeyError,ValueError,TypeError):add("retest_position_clock",sid)
        if sid:by_setup[sid]=p
    if edges:add("unexpected_edge_metadata_in_retest")
    if not seeds:add("retest_unexercised")
    rows=[]
    for sid,s in sorted(seeds.items()):
        r=resolved.get(sid);p=by_setup.get(sid)
        rows.append(dict(setup_id=sid,seed_plan=s.get("plan"),outcome=r.get("outcome") if r else "window_censored",
                         proposal_time=r.get("resolution_time") if r and r.get("outcome")=="proposed" else None,
                         position=select(p,("position_id","net","net_r","tp1_hit","tp3_hit","exit_reason","hold_hours")) if p else None))
    return dict(passed=not issues,seed_count=len(seeds),proposals=len(proposal_keys),
                positions=len(by_setup),outcomes=dict(collections.Counter(r["outcome"] for r in rows)),
                issues=dict(issues),examples=examples,setup_rows=rows,
                note="Independent recorded setup, one-hour resolution and actual position link audit; window-censored final seed is not a failed trade.")


def detail_position(r):
    m = obj(r.get("metadata_json"))
    d = obj(m.get("debug"))
    v = obj(d.get("v2"))
    sg = obj(d.get("strategy_signal"))
    ctx = obj(v.get("context"))
    path = obj(m.get("research_path"))
    t0, t1 = stamp(r["entry_time"]), stamp(r["exit_time"])
    require(t1 >= t0, f"Reversed position times {r['position_id']}")
    net, fees = number(r.get("realized_pnl"), "realized_pnl"), number(r.get("fees"), "fees")
    risk = num(path.get("initial_risk"))
    if risk is None or risk <= 0:
        entry, stop, qty = num(r.get("entry_price")), num(m.get("original_stop")), num(m.get("original_qty"))
        risk = abs(entry-stop)*qty if None not in (entry, stop, qty) else None
    observed = num(path.get("observation_count")) or 0
    sleeve = v.get("sleeve") or sg.get("selected_strategy")
    model=obj(v.get("regime_model"))
    state=model.get("active_state")
    probability=num(obj(model.get("probabilities")).get(state)) if state is not None else None
    return dict(position_id=r["position_id"], symbol=label(r.get("symbol")), side=label(r.get("side")),
                sleeve=label(sleeve), regime=label(v.get("regime") or sg.get("regime") or m.get("regime")),
                subregime=label(ctx.get("subregime")), btc_context=label(v.get("btc_context")),
                btc_correlation=num(v.get("btc_return_correlation72h")),
                entry_month=t0.strftime("%Y-%m"), exit_reason=label(r.get("exit_reason")),
                net=net, fees=fees, gross=net+fees,
                net_r=net/risk if risk is not None and risk > 0 else None,
                mfe_r=num(path.get("mfe_r")) if observed else None,
                mae_r=num(path.get("mae_r")) if observed else None,
                hold_hours=(t1-t0).total_seconds()/3600, v2_metadata_present=bool(v),
                model_metadata_present=bool(model), model_sha256=model.get("model_sha256"),
                active_state=label(state), most_likely=label(model.get("most_likely")),
                structure_proxy=label(model.get("structure_proxy")),
                active_probability=probability, active_probability_band=probability_band(probability),
                compression_ratio=num(ctx.get("compression_ratio")),
                entry_time=t0.isoformat(), planned_levels=obj(v.get("plan")), decision_time=v.get("decision_time"), feature_cutoff=model.get("feature_cutoff"), entry_timing=obj(v.get("entry_timing")),range_research=obj(v.get("range_research")),range_edge_research=obj(v.get("range_edge_research")),range_retest=obj(v.get("range_retest")))


def counter_rows(c, keys):
    return [{**dict(zip(keys, k)), "observations": n} for k, n in sorted(c.items())]


def risk_reason(d):
    r = obj(d.get("risk") or d.get("guard"))
    return r.get("reason_codes") or r.get("reasons") or r.get("reason") or r.get("message") or "unknown"


TREND_STOP_VERSION = "phase19e33_trend_tp1_half_risk_v1"
TREND_STOP_REASON = "V21_TREND_TP1_MOVE_STOP_TO_HALF_RISK"


def trend_management_audit(cfg, positions, position_levels, tp1_events, stop_events, stop_orders, leg_rows, completion, update_logs):
    """Reconcile actual fills, amended order, lifecycle, original-risk R, and log counters."""
    if cfg.get("strategy_name") != V21:
        return None
    mode = cfg.get("v21_trend_management", "fixed")
    enabled = mode == "tp1_half_risk"
    issues = collections.Counter()
    examples = []
    def issue(code, pid=None):
        issues[code] += 1
        if len(examples) < 30:
            examples.append(dict(issue=code, position_id=pid))
    def eq(x, y):
        a,b=num(x),num(y)
        return a is not None and b is not None and math.isclose(a,b,rel_tol=1e-8,abs_tol=1e-12)
    if mode not in ("fixed","tp1_half_risk"):issue("unknown_mode")
    expected = {p["position_id"] for p in positions if enabled and p["sleeve"] in ("trend_long","trend_short") and p["tp1_hit"]}
    observed = set(stop_events) | set(stop_orders) | set(update_logs)
    for pid in sorted(expected-observed,key=str):issue("missing_amendment",pid)
    for pid in sorted(observed-expected,key=str):issue("amendment_outside_expected_scope",pid)
    for pid in sorted(expected,key=str):
        p=position_levels[pid]
        entry, orig, qty=p["entry"],p["original_stop"],p["original_qty"]
        if None in (entry,orig,qty) or qty<=0 or entry==orig:
            issue("invalid_original_levels",pid);continue
        candidate=(entry+orig)/2
        evs=stop_events.get(pid,[]);ords=stop_orders.get(pid,[]);logs=update_logs.get(pid,[]);fills=tp1_events.get(pid,[])
        if len(evs)!=1 or len(ords)!=1 or len(logs)!=1 or len(fills)!=1:
            issue("expected_one_fill_event_order_log",pid);continue
        e,o,l,f=evs[0],ords[0],logs[0],fills[0]
        u=obj(obj(e.get("details_json")).get("adaptive_stop_update"))
        ou=obj(obj(o.get("details_json")).get("adaptive_stop_update_tp1"))
        if not u or not ou or u!=ou or u!=l:issue("event_order_log_payload_mismatch",pid)
        try:
            if stamp(e["event_time"])!=stamp(f["event_time"]) or stamp(u["timestamp"])!=stamp(f["event_time"]) or e["sequence_index"]<=f["sequence_index"]:
                issue("amendment_not_after_confirmed_tp1",pid)
        except (KeyError,TypeError,ValueError):issue("invalid_event_clock",pid)
        side=p["side"]
        if u.get("sleeve")!=f"trend_{side}" or u.get("side")!=side or u.get("trigger_role")!="tp1" or u.get("action")!="adaptive_stop_updated" or u.get("position_id")!=pid:
            issue("scope_or_action_mismatch",pid)
        if (side=="long" and not orig<candidate<entry) or (side=="short" and not entry<candidate<orig) or not all(eq(u.get(k),v) for k,v in (("entry",entry),("original_stop",orig),("old_stop",orig),("candidate_stop",candidate),("new_stop",candidate))) or not eq(e.get("price"),candidate):
            issue("incorrect_half_risk_geometry",pid)
        remaining=num(f.get("remaining_size"))
        if remaining is None or remaining<=0 or not all(eq(x,remaining) for x in (u.get("remaining_size"),e.get("quantity"),e.get("remaining_size"))):
            issue("remaining_size_mismatch",pid)
        if e.get("order_id")!=o.get("order_id") or e.get("related_order_id")!=f.get("order_id") or obj(o.get("details_json")).get("role")!="stop_loss":
            issue("protective_order_link_mismatch",pid)
        risk=abs(entry-orig)*qty
        for leg in leg_rows.get(pid,[]):
            actual,net=num(leg.get("r_multiple")),num(leg.get("net_pnl"))
            if actual is None or net is None or not math.isclose(actual,net/risk,abs_tol=1e-7,rel_tol=1e-7):
                issue("exit_leg_r_not_original_risk",pid)
    updates = completion[0].get("adaptive_stop_updates") if len(completion)==1 else None
    skips = completion[0].get("adaptive_stop_skips") if len(completion)==1 else None
    if updates!=len(expected) or skips!=0:issue("completion_counter_mismatch")
    if enabled and not expected:issue("policy_not_exercised")
    return dict(mode=mode,passed=not issues,expected_amendments=len(expected),observed_positions=len(observed),
                update_events=sum(map(len,stop_events.values())),order_records=sum(map(len,stop_orders.values())),
                update_logs=sum(map(len,update_logs.values())),completion_updates=updates,completion_skips=skips,
                issues=dict(issues),examples=examples,note="Reconciles recorded execution; does not prove realistic stop fills or alpha.")


def pack_one(out, filename):
    with ZipFile(filename) as z:
        a = Source(z)
        run = a.read_json("run.json")
        rid = run["run_id"]
        require(str(rid) == str(a.run_id), "run.json/manifest run ID conflict")
        require(run.get("status") == "completed", f"Run {rid} not completed: {run.get('status')}")
        cfg = obj(run.get("config_json"))
        require(run.get("strategy_name") in NAMES and cfg.get("strategy_name")==run.get("strategy_name"),
                f"Run {rid}: inconsistent or unsupported V2/V2.1 strategy name (got {run.get('strategy_name')})")
        is_v21=run["strategy_name"]==V21
        expected_sha=cfg.get("v2_model_sha256")
        fast=is_v21 and cfg.get("v21_entry_timeframe")=="5m"
        range_mode=is_v21 and cfg.get("v21_range_mode") in ("sweep_reclaim",EDGE_MODE)
        edge_mode=is_v21 and cfg.get("v21_range_mode")==EDGE_MODE
        retest_mode=is_v21 and cfg.get("v21_range_mode")==RETEST_MODE
        retest_events=[];edge_outcomes=collections.Counter();range_setup_rows={};retest_unlogged_entries=0
        edge_position_keys=set()
        range_problem_counts=collections.Counter();range_examples=[];range_position_keys=set()
        def record_range_errors(errs,**detail):
            if errs:
                range_problem_counts.update(errs)
                if len(range_examples)<30:range_examples.append(dict(errors=errs,**detail))
        prefix = f"run_{rid}/"
        require(not any(x["path"].startswith(prefix) for x in out.files), f"Duplicate run ID {rid}")
        print(f"  Run #{rid}: alignment={cfg.get('v2_btc_alignment')!r}, sleeve={cfg.get('v2_sleeve')!r}", flush=True)
        out.json(prefix+"run.json", run, "Persisted run and entire recorded configuration")
        out.write(prefix+"source_manifest.json", [a.raw_manifest], "Original manifest, not for projected rows")
        # Retain existing analytics unchanged, including robustness and charts.
        for name in sorted(a.files):
            if name.startswith("analytics/") or name == "report.md":
                out.write(prefix+name, a.chunks(name), "Verified original analytics/report")
        positions, ids, missing_v2, nonclosed = [], set(), [], []
        position_levels={}
        tp1_events,stop_events,stop_orders,leg_rows,update_logs=(collections.defaultdict(list) for _ in range(5))
        position_model_issues=[]
        def position_stream():
            for r in a.rows("data/positions.ndjson"):
                pid = r["position_id"]
                require(pid not in ids, f"Duplicate position {pid}")
                ids.add(pid)
                if str(r.get("status")).lower() == "closed":
                    pr = detail_position(r)
                    positions.append(pr)
                    m=obj(r.get("metadata_json"))
                    position_levels[pid]=dict(entry=num(m.get("entry")),original_stop=num(m.get("original_stop")),
                        original_qty=num(m.get("original_qty")),side=pr["side"])
                    if range_mode and pr["sleeve"] in ("range_long","range_short"):
                        v=obj(obj(obj(r.get("metadata_json")).get("debug")).get("v2"))
                        try:
                            ts=stamp(v.get("decision_time"));key=(pr["symbol"],ts.isoformat(),pr["sleeve"])
                            is_edge=bool(v.get("range_edge_research"))
                            errs=edge_issues(v,ts) if is_edge and edge_mode else range_issues(v,ts)
                            if is_edge:
                                edge_position_keys.add(key)
                                if not edge_mode:errs.append("edge_outside_mode")
                            if stamp(r["entry_time"])<ts:errs.append("range_fill_precedes_signal")
                            if key in range_position_keys:errs.append("duplicate_range_position_signal")
                            range_position_keys.add(key)
                        except (ValueError,TypeError,KeyError):errs=["range_position_time_invalid"]
                        record_range_errors(errs,position_id=pid)
                    elif range_mode and pr["range_research"]:
                        record_range_errors(["range_debug_on_non_range_position"],position_id=pid)
                    if is_v21:
                        model=obj(obj(obj(obj(r.get("metadata_json")).get("debug")).get("v2")).get("regime_model"))
                        errs=model_errors(model,expected_sha) if model else ["missing_model_metadata"]
                        state=pr["active_state"]; sleeve=pr["sleeve"]
                        eligible={"trend_up":("trend_long",),"trend_down":("trend_short",),
                                  "sideways":("range_long","range_short"),"compression":("breakout_long","breakout_short"),
                                  "reversal_up":("breakout_long",),"reversal_down":("breakout_short",)}
                        if sleeve not in eligible.get(state,()):errs.append("active_state_sleeve_conflict")
                        if fast:
                            try:
                                v=obj(obj(obj(r.get("metadata_json")).get("debug")).get("v2"))
                                ts=stamp(v.get("decision_time"))
                                errs.extend(timing_errors(v,pr["symbol"],ts,expected_sha))
                                if stamp(r["entry_time"])<ts:errs.append("fill_precedes_trigger")
                            except (TypeError,ValueError,KeyError):errs.append("position_timing_missing")
                        if errs:position_model_issues.append(dict(position_id=pid,errors=errs))
                    if not pr["v2_metadata_present"] or pr["sleeve"] not in SLEEVES:
                        missing_v2.append(pid)
                else:
                    nonclosed.append(pid)
                yield encoded(project_position(r))
        out.write(prefix+"data/positions.ndjson", position_stream(), "All positions; retained V2 entry plan, risk and research path")
        legs, tids = collections.defaultdict(list), set()
        exit_roles=collections.defaultdict(set)
        def leg_stream():
            for r in a.rows("data/exit_legs.ndjson"):
                tid, pid = r["trade_id"], r["position_id"]
                require(tid not in tids, f"Duplicate exit leg {tid}")
                tids.add(tid)
                exit_roles[pid].add(label(r.get("exit_reason")))
                leg_rows[pid].append(select(r,("net_pnl","r_multiple","exit_reason")))
                legs[pid].append(tuple(number(r.get(k), k) for k in ("net_pnl", "gross_pnl", "fees")))
                yield encoded(project_leg(r))
        out.write(prefix+"data/exit_legs.ndjson", leg_stream(), "All exit legs, accounting retained; redundant snapshots removed")
        by_id = {r["position_id"]: r for r in positions}
        mismatches = []
        for pid, p in by_id.items():
            vals = legs[pid] if pid in legs else []
            if not vals or not all(close(math.fsum(x[i] for x in vals), p[k])
                                   for i,k in enumerate(("net","gross","fees"))):
                mismatches.append(pid)
        orphan = sorted(set(legs)-ids, key=str)
        for p in positions:
            for role in ("TP1","TP2","TP3"):
                p[role.lower()+"_hit"]=role in exit_roles[p["position_id"]]
        exit_progress=[]
        for sleeve in SLEEVES:
            ps=[p for p in positions if p["sleeve"]==sleeve]
            hit=[p for p in ps if p["tp1_hit"]]
            exit_progress.append(dict(sleeve=sleeve,positions=len(ps),tp1_hit=len(hit),
                tp2_hit=sum(p["tp2_hit"] for p in ps),tp3_hit=sum(p["tp3_hit"] for p in ps),
                no_tp1=len(ps)-len(hit),tp1_hit_net_loss=sum(p["net"]<0 for p in hit)))
        s = summarize(positions)
        net = number(run.get("net_pnl"), "run.net_pnl")
        ledger = dict(closed_positions=len(positions), exit_legs=len(tids),
                      nonclosed_position_ids=nonclosed, missing_v2_position_ids=missing_v2,
                      position_accounting_mismatch_ids=mismatches, orphan_leg_position_ids=orphan,
                      net_vs_run_delta=s["net_pnl"]-net,
                      reconciled=not (nonclosed or mismatches or orphan) and close(s["net_pnl"],net))
        # Preserve the whole compact execution ledger. Only redundant raw windows removed.
        order_counts = collections.Counter()
        def orders():
            for r in a.rows("data/orders.ndjson"):
                d = obj(r.get("details_json"))
                role = obj(d.get("order_lifecycle")).get("role")
                if obj(d.get("adaptive_stop_update_tp1")).get("version")==TREND_STOP_VERSION:
                    stop_orders[d.get("position_id")].append(r)
                order_counts[(label(role),label(r.get("status")),label(r.get("reason")))] += 1
                yield encoded(trim(r))
        out.write(prefix+"data/orders.ndjson", orders(), "All order rows; raw histories/execution slot arrays omitted")
        event_types = collections.Counter()
        def events():
            for r in a.rows("data/position_events.ndjson"):
                event_types[label(r.get("event_type"))] += 1
                if r.get("event_type")=="TP1_FILLED":tp1_events[r.get("position_id")].append(r)
                if r.get("reason")==TREND_STOP_REASON or obj(obj(r.get("details_json")).get("adaptive_stop_update")).get("version")==TREND_STOP_VERSION:
                    stop_events[r.get("position_id")].append(r)
                yield encoded(trim(r))
        out.write(prefix+"data/position_events.ndjson", events(), "All lifecycle events; raw histories omitted")
        out.write(prefix+"data/metrics.ndjson", (encoded(trim(r)) for r in a.rows("data/metrics.ndjson")), "Stored metrics")
        equity = dict(points=0, minimum=None, maximum=None, max_drawdown_pct=None, final=None)
        daily = {}
        first_equity=None;last_regular_equity=None
        def equities():
            nonlocal first_equity,last_regular_equity
            for r in a.rows("data/equity_curve.ndjson"):
                val = number(r.get("equity"), "equity")
                dd = number(r.get("drawdown_pct"), "drawdown_pct")
                equity["points"] += 1
                ts=stamp(r["timestamp"])
                if first_equity is None:first_equity=ts
                if ts.microsecond==0:last_regular_equity=ts
                equity["minimum"] = val if equity["minimum"] is None else min(val,equity["minimum"])
                equity["maximum"] = val if equity["maximum"] is None else max(val,equity["maximum"])
                equity["max_drawdown_pct"] = dd if equity["max_drawdown_pct"] is None else max(dd,equity["max_drawdown_pct"])
                equity["final"] = val
                date = stamp(r["timestamp"]).date().isoformat()
                daily[date] = select(r, ("timestamp","equity","cash","realized_pnl","unrealized_pnl","drawdown_pct"))
                yield encoded(r)
        out.write(prefix+"data/equity_curve.ndjson", equities(), "All equity points, not chart samples")
        equity["final_vs_run_delta"] = equity["final"]-number(run["final_equity"],"final_equity") if equity["final"] is not None else None
        out.json(prefix+"daily_equity.json",daily,"Last persisted point per UTC day")
        print("  Streaming logs and hourly router observations ...",flush=True)
        router, detailed_router, monthly_router, event_counts, gates = (collections.Counter() for _ in range(5))
        seen = set()
        coverage = collections.Counter()
        completion = []
        model_states, model_reasons, model_proxy, active_funnel, active_month, model_issues, transitions = (
            collections.Counter() for _ in range(7))
        issue_examples=[]; model_last={}; model_probabilities=collections.defaultdict(list)
        hourly_digest=hashlib.sha256();price_digest=hashlib.sha256()
        hourly_models={}; timing_proposals={}; setup_ids=set(); timing_issues=collections.Counter(); timing_examples=[]
        range_proposals=set();range_routes=collections.Counter()
        def audit_proposal(v,dec,ts):
            symbol=label(dec.get("symbol"))
            key=(symbol,ts.isoformat(),label(v.get("sleeve")))
            model=obj(v.get("regime_model"))
            timing=obj(v.get("entry_timing"))
            errs=timing_errors(v,symbol,ts,expected_sha)
            if key in timing_proposals:errs.append("duplicate_logged_proposal")
            setup=timing.get("setup_id")
            if setup in setup_ids:errs.append("duplicate_hourly_setup_proposal")
            setup_ids.add(setup)
            if model and hourly_models.get((ts.replace(minute=0,second=0,microsecond=0).isoformat(),symbol))!=model_fingerprint(model):
                errs.append("frozen_hourly_model_mismatch")
            if cfg.get("v2_compression_enabled") is False and model.get("active_state")=="compression":
                errs.append("disabled_compression_proposal")
            timing_proposals[key]=dict(clock="hourly" if ts.minute==0 else "off_hour",active_state=label(model.get("active_state")),sleeve=key[2])
            if errs:
                timing_issues.update(errs)
                if len(timing_examples)<30:timing_examples.append(dict(symbol=symbol,timestamp=ts.isoformat(),errors=errs))
        def logs():
            nonlocal retest_unlogged_entries
            for r in a.rows("data/logs.ndjson"):
                event = label(r.get("event_type"))
                event_counts[event] += 1
                d = obj(r.get("details_json"))
                if event != "CYCLE_DECISIONS":
                    if event in ("RISK_ENTRY_REJECTED","GUARDIAN_ENTRY_REJECTED"):
                        reasons = risk_reason(d)
                        if not isinstance(reasons,list): reasons=[reasons]
                        for reason in reasons:gates[(event,label(reason))] += 1
                    if event == "BACKTEST_COMPLETED": completion.append(trim(d))
                    if event == "ADAPTIVE_STOP_UPDATED":
                        u=obj(d.get("adaptive_stop_update"))
                        if u.get("version")==TREND_STOP_VERSION:update_logs[u.get("position_id")].append(u)
                    yield encoded(trim(r))
                    continue
                ts = stamp(d["timestamp"])
                hourly = ts.minute == ts.second == ts.microsecond == 0
                decisions = []
                if hourly:
                    price_digest.update(json.dumps([ts.isoformat(),obj(d.get("snapshot")).get("closes")],sort_keys=True,separators=(",",":"),allow_nan=False).encode())
                for dec in d.get("decisions",[]):
                    coverage["logged_decisions"] += 1
                    v = obj(obj(dec.get("diagnostics")).get("v2"))
                    reason = label(v.get("reason") or dec.get("reason"))
                    if not hourly:
                        coverage["off_hour_decisions"] += 1
                        if dec.get("action")=="enter":coverage["off_hour_entry_proposals_observed"] += 1
                        if (range_mode or retest_mode) and cfg.get("v2_sleeve")=="range_short" and dec.get("action")=="enter":
                            record_range_errors(["nonhourly_isolated_proposal"],timestamp=ts.isoformat(),symbol=label(dec.get("symbol")))
                            if retest_mode:retest_unlogged_entries+=1
                        if fast and dec.get("action")=="enter":
                            audit_proposal(v,dec,ts)
                            decisions.append({**select(dec,("symbol","action","side","reason","score","confidence","reason_tags")),"v2":trim(v)})
                            coverage["off_hour_entry_proposals_retained"]+=1
                        continue
                    key=(ts.isoformat(),label(dec.get("symbol")))
                    ctx=obj(v.get("context"))
                    state,sub,sleeve,action=(label(v.get("regime")),label(ctx.get("subregime")),label(v.get("sleeve")),label(dec.get("action")))
                    if key in seen:
                        coverage["duplicate_hourly_observations"] += 1
                    else:
                        seen.add(key)
                        coverage["hourly_observations"] += 1
                        if not v:coverage["hourly_missing_v2_debug"] += 1
                        model = obj(v.get("regime_model"))
                        hourly_digest.update(json.dumps([key,model],sort_keys=True,separators=(",",":"),allow_nan=False).encode())
                        if model:
                            coverage["hourly_regime_model_observations"] += 1
                            errs=model_errors(model,expected_sha,ts) if is_v21 else []
                            if errs:
                                coverage["hourly_invalid_regime_model_observations"]+=1
                                model_issues.update(errs)
                                if len(issue_examples)<25:issue_examples.append(dict(timestamp=key[0],symbol=key[1],errors=errs))
                                model_last.pop(key[1],None)
                                active="invalid_telemetry"
                            else:
                                coverage["hourly_valid_regime_model_observations"]+=1
                                if fast:hourly_models[key]=model_fingerprint(model)
                                active=model.get("active_state") or "cash_uncertain"
                                model_states[(label(model.get("most_likely")),active)] += 1
                                model_reasons[label(model.get("allocator_reason"))] += 1
                                model_proxy[(label(model.get("structure_proxy")),active)] += 1
                                probs=obj(model.get("probabilities"))
                                p=num(probs.get(model.get("active_state")))
                                if p is not None: model_probabilities[active].append(p)
                                prev=model_last.get(key[1])
                                if prev is not None and ts-prev[0]==dt.timedelta(hours=1) and not model.get("reset"):
                                    transitions[(prev[1],active)]+=1
                                model_last[key[1]]=(ts,active)
                                if model.get("reset"):coverage["allocator_resets"]+=1
                            active_funnel[(active,sleeve,reason,action)]+=1
                            active_month[(ts.strftime("%Y-%m"),active)]+=1
                        elif is_v21:
                            coverage["hourly_regime_model_not_available"] += 1
                            active_funnel[("model_unavailable",sleeve,reason,action)]+=1
                            active_month[(ts.strftime("%Y-%m"),"model_unavailable")]+=1
                            model_last.pop(key[1],None)
                        router[(state,sub,sleeve,reason,action)] += 1
                        detailed_router[(key[1],state,sub,sleeve,reason,action)] += 1
                        monthly_router[(ts.strftime("%Y-%m"),state,sleeve,reason)] += 1
                    if retest_mode:
                        if v.get("range_edge_research"):edge_outcomes["unexpected"]+=1
                        if v.get("range_retest"):
                            retest_events.append((key[1],ts,v,action))
                        elif action=="enter":retest_unlogged_entries+=1
                    if range_mode:
                        if cfg.get("v2_sleeve")=="range_short" and action=="enter" and (v.get("sleeve")!="range_short" or v.get("regime")!="sideways"):
                            record_range_errors(["nonisolated_proposal"],timestamp=ts.isoformat(),symbol=key[1])
                        q=obj(v.get("range_research"))
                        if edge_mode and v.get("regime")=="sideways":
                            try:
                                expected=edge_expected(v);recorded=obj(v.get("range_edge_research")).get("outcome")
                                if expected!=recorded or (expected is not None and (expected=="proposed")!=(action=="enter")):
                                    record_range_errors(["edge_outcome_mismatch"],timestamp=ts.isoformat(),symbol=key[1])
                            except (KeyError,ValueError,TypeError,ZeroDivisionError):
                                record_range_errors(["edge_outcome_invalid"],timestamp=ts.isoformat(),symbol=key[1])
                        if v.get("range_edge_research"):
                            edge_outcomes[label(obj(v.get("range_edge_research")).get("outcome"))]+=1
                            if not edge_mode:record_range_errors(["edge_outside_mode"],timestamp=ts.isoformat(),symbol=key[1])
                        if v.get("regime")=="sideways":
                            range_routes[(label(v.get("sleeve")),reason,label(dec.get("action")))]+=1
                            if q.get("mode")!="sweep_reclaim":record_range_errors(["range_mode_missing_in_routed_decision"],timestamp=ts.isoformat(),symbol=key[1])
                            if dec.get("action")=="enter":
                                is_edge=bool(v.get("range_edge_research"))
                                errs=edge_issues(v,ts) if is_edge and edge_mode else range_issues(v,ts)
                                proposal=(key[1],ts.isoformat(),label(v.get("sleeve")))
                                if cfg.get("v2_sleeve")=="range_short" and proposal[2]!="range_short":errs.append("nonisolated_proposal")
                                if proposal[2]=="range_short":
                                    setup_id=key[1]+"|"+ts.isoformat()
                                    range_setup_rows[setup_id]=dict(setup_id=setup_id,subtype="upper_edge_no_sweep" if is_edge else "sweep_reclaim",
                                        plan=v.get("plan"),position=None)
                                if proposal in range_proposals:errs.append("duplicate_range_proposal")
                                range_proposals.add(proposal)
                                record_range_errors(errs,timestamp=ts.isoformat(),symbol=key[1])
                        elif q:record_range_errors(["range_debug_on_non_range_decision"],timestamp=ts.isoformat(),symbol=key[1])
                    if fast and dec.get("action")=="enter":audit_proposal(v,dec,ts)
                    decisions.append({**select(dec,("symbol","action","side","reason","score","confidence","reason_tags")),
                                      "v2":trim(v)})
                if hourly:
                    coverage["hourly_cycles"] += 1
                    yield encoded({**select(r,("log_id","run_id","timestamp","event_type","level")),
                        "details_json":{**select(d,("cycle_index","timestamp","equity","open_positions")),
                            "snapshot":select(obj(d.get("snapshot")),("closes","warmup_ready","symbols")),
                            "decisions":decisions}})
                elif fast and decisions:
                    coverage["off_hour_proposal_cycles_retained"]+=1
                    yield encoded({**select(r,("log_id","run_id","timestamp","event_type","level")),
                        "details_json":{**select(d,("cycle_index","timestamp","equity","open_positions")),
                            "decisions":decisions}})
                else:
                    coverage["off_hour_cycles_omitted"] += 1
        out.write(prefix+"data/logs_compact.ndjson", logs(), "Hourly decisions, non-cycle events, and every 5m entry proposal; sampled off-hour skips omitted")
        # Verify everything else in the source manifest, without sending unknown files.
        for name in sorted(set(a.files)-a.verified):
            if name.endswith(".ndjson"):
                for _ in a.rows(name):pass
            else:
                for _ in a.chunks(name):pass
        require(a.verified == set(a.files), "Source verification incomplete")
        notes=[]
        if type(cfg.get("v2_btc_alignment")) is not bool:notes.append("Missing/non-boolean recorded BTC alignment; do not infer from filename")
        if cfg.get("v2_sleeve") not in ("all","none",*SLEEVES):notes.append("Missing/unrecognized recorded sleeve configuration")
        if missing_v2:notes.append("Some closed positions have absent/unrecognized V2 sleeve metadata")
        if not ledger["reconciled"]:notes.append("Ledger discrepancy: investigate, do not treat PnL attribution as validated")
        if not coverage["hourly_observations"] or coverage["hourly_missing_v2_debug"]:notes.append("Hourly V2 decision coverage incomplete or missing")
        if coverage["duplicate_hourly_observations"]:notes.append("Duplicate logged symbol-hours counted once in router aggregates; raw compact log retained")
        if len(completion)!=1:notes.append(f"Found {len(completion)} BACKTEST_COMPLETED logs (expected 1)")
        if is_v21:
            if not coverage["hourly_valid_regime_model_observations"]:notes.append("No valid V2.1 regime telemetry; inspect source model diagnostics.")
            if model_issues:notes.append("Invalid V2.1 hourly model telemetry; excluded from valid model counts.")
            if position_model_issues:notes.append("One or more closed positions have missing or conflicting model metadata; inspect position_model_issues.")
        trend_audit=trend_management_audit(cfg,positions,position_levels,tp1_events,stop_events,stop_orders,leg_rows,completion,update_logs)
        if trend_audit and not trend_audit["passed"]:notes.append("Trend-management audit requires review.")
        window_coverage=None
        if is_v21 and cfg.get("cycle_timeframe")=="5m" and cfg.get("start_time") and cfg.get("end_time"):
            lo,hi=stamp(cfg["start_time"]),stamp(cfg["end_time"])
            expected=int((hi-lo).total_seconds()//300)+1
            cycles=completion[0].get("cycle_count") if len(completion)==1 else None
            hourly_expected=int((hi+dt.timedelta(minutes=5)).timestamp()//3600)-int(lo.timestamp()//3600)
            window_coverage=dict(expected_inclusive_open_cycles=expected,recorded_cycles=cycles,
                first_equity_close=first_equity.isoformat() if first_equity else None,
                last_regular_equity_close=last_regular_equity.isoformat() if last_regular_equity else None,
                expected_hourly_cycles=hourly_expected,observed_hourly_cycles=coverage["hourly_cycles"],
                passed=(cycles==expected and first_equity==lo+dt.timedelta(minutes=5) and last_regular_equity==hi+dt.timedelta(minutes=5)
                        and coverage["hourly_cycles"]==hourly_expected and coverage["hourly_observations"]==hourly_expected*len(cfg["symbols"])
                        and equity["points"]==expected+1),
                note="Checks expected full requested 5m clock and logged symbol-hours; not underlying candle integrity.")
            if not window_coverage["passed"]:notes.append("Requested full-window coverage not established.")
        range_audit=None
        if range_mode:
            if fast:record_range_errors(["incompatible_timing_mode"])
            if not range_routes:record_range_errors(["range_router_not_exercised"])
            missing=range_position_keys-range_proposals
            if missing:
                range_problem_counts["range_position_without_proposal"]+=len(missing)
                for symbol,ts,sleeve in sorted(missing)[:5]:
                    if len(range_examples)<30:range_examples.append(dict(errors=["range_position_without_proposal"],symbol=symbol,timestamp=ts,sleeve=sleeve))
            range_audit=dict(passed=not range_problem_counts,eligible_proposals=len(range_proposals),
                closed_positions=len(range_position_keys),routes=counter_rows(range_routes,("sleeve","reason","action")),
                issues=dict(range_problem_counts),examples=range_examples,
                note="Audits recorded causal clock and geometry; does not validate the underlying raw candles or profitability.")
            if not range_audit["passed"]:notes.append("Range reconstruction audit requires review; see range_research_audit.")
        if range_mode and cfg.get("v2_sleeve")=="range_short":
            for p in positions:
                try:
                    key=p["symbol"]+"|"+stamp(p["decision_time"]).isoformat()
                    row=range_setup_rows.get(key)
                    if not row or p["sleeve"]!="range_short" or row["position"] is not None:
                        record_range_errors(["isolated_position_link"],position_id=p["position_id"])
                    else:
                        row["position"]=select(p,("position_id","net","net_r","tp1_hit","tp3_hit","exit_reason","hold_hours"))
                        if (row["subtype"]=="upper_edge_no_sweep")!=bool(p["range_edge_research"]):
                            record_range_errors(["edge_position_subtype_mismatch"],position_id=p["position_id"])
                        if row["plan"]!=p["planned_levels"]:
                            record_range_errors(["range_position_plan_mismatch"],position_id=p["position_id"])
                except (KeyError,ValueError,TypeError):record_range_errors(["isolated_position_clock"],position_id=p["position_id"])
            range_audit.update(passed=not range_problem_counts,issues=dict(range_problem_counts),examples=range_examples,
                               edge_outcomes=dict(edge_outcomes),edge_positions=len(edge_position_keys),
                               setup_rows=list(range_setup_rows.values()))
            if range_problem_counts:notes.append("Isolated range setup audit requires review.")
        retest_audit=audit_retest(retest_events,positions,cfg,last_regular_equity,edge_outcomes) if retest_mode else None
        if retest_audit and (retest_unlogged_entries or not retest_audit["passed"]):
            if retest_unlogged_entries:
                retest_audit["issues"]["entry_without_retest_event"]=retest_unlogged_entries
                retest_audit["passed"]=False
            notes.append("Retest setup audit requires review.")
        timing_audit=None
        if fast:
            summary=obj(completion[0].get("v21_entry_timing")) if len(completion)==1 else {}
            rows=summary.get("rows") or []
            counted=collections.Counter()
            total=0
            for q in rows:
                n=q.get("observations")
                if type(n) is not int or n<0:
                    timing_issues["invalid_summary_count"]+=1;continue
                total+=n
                if q.get("action")=="enter":
                    counted[(q.get("clock"),q.get("active_state"),q.get("sleeve"))]+=n
            logged=collections.Counter((q["clock"],q["active_state"],q["sleeve"]) for q in timing_proposals.values())
            if not summary or summary.get("mode")!="5m" or not rows:timing_issues["timing_summary_missing"]+=1
            if counted!=logged:timing_issues["summary_vs_logged_proposals_mismatch"]+=1
            if len(completion)==1 and total!=completion[0].get("decision_count"):timing_issues["summary_vs_decision_count_mismatch"]+=1
            position_keys=set()
            for p in positions:
                key=(p["symbol"],p["decision_time"],p["sleeve"])
                if key not in timing_proposals:timing_issues["position_without_logged_proposal"]+=1
                if key in position_keys:timing_issues["duplicate_position_proposal"]+=1
                position_keys.add(key)
            timing_audit=dict(passed=not timing_issues and not position_model_issues,decision_count=total,
                proposal_count=len(timing_proposals),hourly_proposals=sum(q["clock"]=="hourly" for q in timing_proposals.values()),
                off_hour_proposals=sum(q["clock"]=="off_hour" for q in timing_proposals.values()),
                summary_rows=rows,issues=dict(timing_issues),examples=timing_examples)
            if not timing_audit["passed"]:notes.append("5m entry-timing audit requires review; see entry_timing_audit and position_model_issues.")
        regime_funnel=[]
        if is_v21:
            counts=collections.Counter(); proposals=collections.Counter()
            for (active,sleeve,reason,action),n in active_funnel.items():
                counts[active]+=n
                if action=="enter":proposals[active]+=n
            if fast:
                # Hourly-only observation/occupancy counts, but all logged proposals.
                proposals=collections.Counter(q["active_state"] for q in timing_proposals.values())
            for active in sorted(set(counts)|{p["active_state"] for p in positions}):
                ps=[p for p in positions if p["active_state"]==active]
                prob=model_probabilities[active]
                regime_funnel.append(dict(active_state=active,symbol_hours=counts[active],entry_proposals=proposals[active],
                    avg_active_probability=statistics.fmean(prob) if prob else None,**summarize(ps)))
        elapsed=None
        if run.get("started_at") and run.get("completed_at"):
            elapsed=(stamp(run["completed_at"])-stamp(run["started_at"])).total_seconds()
        report=dict(run_id=rid,source_filename=filename.name,strategy_name=run["strategy_name"],strategy_version=run.get("strategy_version"),
            model_sha256=expected_sha,elapsed_seconds=elapsed,
            alignment=cfg.get("v2_btc_alignment"),sleeve_mode=cfg.get("v2_sleeve"),config=cfg,
            window=[run.get("start_time"),run.get("end_time")],run_metrics=select(run,("starting_capital","final_equity","gross_pnl","net_pnl","max_drawdown_pct","total_trades","profit_factor","win_rate")),
            position_summary=s,ledger=ledger,equity=equity,source_members_verified=len(a.verified),
            breakdowns={"sleeve":[dict(sleeve=k,**summarize([p for p in positions if p["sleeve"]==k])) for k in (*SLEEVES,*sorted({p["sleeve"] for p in positions}-set(SLEEVES)))],
                        **{"_".join(k):grouped(positions,k) for k in (("regime","subregime"),("symbol",),("side",),("entry_month",),("sleeve","exit_reason"),("sleeve","entry_month"),("sleeve","btc_context"),("sleeve","subregime"),("subregime","exit_reason"),("subregime","symbol"),("subregime","entry_month"),("subregime","side"),("active_state",),("active_state","active_probability_band"),("active_state","exit_reason"),("active_state","structure_proxy"))}},
            regime_funnel=regime_funnel,entry_timing_audit=timing_audit,range_research_audit=range_audit,range_retest_audit=retest_audit,exit_progress_by_sleeve=exit_progress,
            trend_management_audit=trend_audit,window_coverage=window_coverage,
            position_model_issues=position_model_issues,
            hourly_model_digest=hourly_digest.hexdigest(),hourly_price_digest=price_digest.hexdigest(),
            model_telemetry_issues=dict(model_issues),model_telemetry_issue_examples=issue_examples,
            active_state_funnel=counter_rows(active_funnel,("active_state","sleeve","reason","action")),
            active_state_by_month=counter_rows(active_month,("month","active_state")),
            adjacent_active_state_transitions=counter_rows(transitions,("previous_state","active_state")),
            model_state_counts=counter_rows(model_states,("most_likely","active_state")),
            model_allocator_reasons=dict(model_reasons),
            model_proxy_vs_active=counter_rows(model_proxy,("structure_proxy","active_state")),
            router=counter_rows(router,("regime","subregime","sleeve","reason","action")),
            router_by_symbol=counter_rows(detailed_router,("symbol","regime","subregime","sleeve","reason","action")),
            router_by_month=counter_rows(monthly_router,("month","regime","sleeve","reason")),
            router_coverage=dict(coverage),gate_reasons=counter_rows(gates,("event_type","reason")),
            event_counts=dict(event_counts),order_counts=counter_rows(order_counts,("role","status","reason")),
            lifecycle_event_counts=dict(event_types),completion=completion,notes=notes)
        out.json(prefix+"position_facts.json",positions,"Whole-position research records used for aggregation")
        out.json(prefix+"diagnostics.json",report,"Computed diagnostics; router counts are logged proposals, not executed fills")
        print(f"  {len(positions)} closed positions, {len(tids)} exit legs; ledger {'reconciled' if ledger['reconciled'] else 'REVIEW REQUIRED'}",flush=True)
        return report


def compare(reports):
    base=reports[0]["config"]
    result=[]
    for r in reports[1:]:
        other=r["config"]
        diff={k:{"baseline":base.get(k),"other":other.get(k),"baseline_present":k in base,"other_present":k in other}
              for k in sorted(set(base)|set(other)) if base.get(k)!=other.get(k) or (k in base)!=(k in other)}
        result.append(dict(baseline_run=reports[0]["run_id"],other_run=r["run_id"],
            config_differences=diff,only_btc_alignment_differs=set(diff)=={"v2_btc_alignment"},
            window_matches=reports[0]["window"]==r["window"]))
    # Compare reference-versus-edge proposal cohort and actual positions separately.
    a0=reports[0]
    for cmp,other in zip(result,reports[1:]):
        if (a0["config"].get("v2_sleeve")==other["config"].get("v2_sleeve")=="range_short" and
            a0["config"].get("v21_range_mode")=="sweep_reclaim"):
            ra=obj(a0.get("range_research_audit"));rb=obj(other.get("range_research_audit"));rt=obj(other.get("range_retest_audit"))
            left={q["setup_id"]:q for q in ra.get("setup_rows",[])}
            right={q["setup_id"]:q for q in (rb or rt).get("setup_rows",[])}
            shared=left.keys()&right.keys()
            is_retest=bool(rt and not rb)
            def fact(rows):
                ps=[q["position"] for q in rows if q.get("position") is not None]
                return dict(proposals=len(rows),positions=len(ps),positive=sum(p["net"]>0 for p in ps),
                            negative=sum(p["net"]<0 for p in ps),net=sum(p["net"] for p in ps),
                            expectancy_r=statistics.fmean(p["net_r"] for p in ps if p.get("net_r") is not None) if any(p.get("net_r") is not None for p in ps) else None)
            if rb or rt:
                changed=[k for k in shared if left[k]["plan"]!=right[k].get("seed_plan" if is_retest else "plan")]
                extra=right.keys()-left.keys();missing=left.keys()-right.keys()
                both=[k for k in shared if left[k].get("position") and right[k].get("position")]
                cmp["range_setup_comparison"]=dict(reference_seeds=len(left),comparison_seeds=len(right),
                    shared=len(shared),missing_reference_count=len(missing),extra_count=len(extra),changed_seed_plan_count=len(changed),
                    extra_subtypes=dict(collections.Counter(right[k].get("subtype") for k in extra)),
                    reference_common=fact([left[k] for k in shared]),comparison_common=fact([right[k] for k in shared]),
                    comparison_extra=fact([right[k] for k in extra]),reference_missing=fact([left[k] for k in missing]),
                    paired_both_filled=len(both),
                    paired_net_r_diff_mean=statistics.fmean(right[k]["position"]["net_r"]-left[k]["position"]["net_r"] for k in both if None not in (right[k]["position"]["net_r"],left[k]["position"]["net_r"])) if any(None not in (right[k]["position"]["net_r"],left[k]["position"]["net_r"]) for k in both) else None,
                    reference_outcomes_for_unproposed_retests=fact([left[k] for k in shared if is_retest and right[k].get("outcome") not in ("proposed","window_censored")]),
                    config_only_range_mode=set(cmp["config_differences"])=={"v21_range_mode"},
                    hourly_model_parity=bool(a0.get("hourly_model_digest")) and a0.get("hourly_model_digest")==other.get("hourly_model_digest"),
                    hourly_price_parity=bool(a0.get("hourly_price_digest")) and a0.get("hourly_price_digest")==other.get("hourly_price_digest"),
                    common_seed_parity_pass=not missing and not changed and (not extra if is_retest else all(right[k].get("subtype")=="upper_edge_no_sweep" for k in extra)),
                    note="Compare realized outcomes only where filled; no zero-return imputation for rejected/unfilled proposals. Portfolio interactions change fill availability and size.")
    return result


def fmt(x):
    return "n/a" if x is None else f"{x:.3f}" if isinstance(x,(float,int)) else str(x)


def markdown(reports, comparisons):
    lines=["# Phase 19E — integrated portfolio backtest exchange","",
           "Closed-position outcomes are distinct from exit-leg metrics. Router counts are logged observations before risk/exposure gates, not fills. No probability calibration or out-of-sample claim.","",
           "| Run | BTC alignment | Positions | Net PnL | Position PF | Expectancy | Max DD % | Ledger |",
           "|---|---|---:|---:|---:|---:|---:|---|"]
    for r in reports:
        p=r["position_summary"]
        lines.append(f"| {r['run_id']} | {r['alignment']} | {p['positions']} | {fmt(p['net_pnl'])} | {fmt(p['position_pf'])} | {fmt(p['expectancy_net'])} | {fmt(r['run_metrics'].get('max_drawdown_pct'))} | {'OK' if r['ledger']['reconciled'] else 'REVIEW'} |")
    for r in reports:
        lines.extend(["",f"## Run {r['run_id']} — sleeve results","","| Sleeve | Positions | Net PnL | Position PF | Expectancy |","|---|---:|---:|---:|---:|"])
        for s in r["breakdowns"]["sleeve"]:
            lines.append(f"| {s['sleeve']} | {s['positions']} | {fmt(s['net_pnl'])} | {fmt(s['position_pf'])} | {fmt(s['expectancy_net'])} |")
        lines.extend(["",f"Strategy: {r['strategy_name']} ({r['strategy_version']}); elapsed seconds: {fmt(r['elapsed_seconds'])}",
                      f"Model SHA-256: {r['model_sha256'] or 'not applicable'}",
                      "", "| Sub-regime | Sleeve | Positions | Net PnL | PF | Expectancy |",
                      "|---|---|---:|---:|---:|---:|"])
        for q in r["breakdowns"]["sleeve_subregime"]:
            lines.append(f"| {q['subregime']} | {q['sleeve']} | {q['positions']} | {fmt(q['net_pnl'])} | {fmt(q['position_pf'])} | {fmt(q['expectancy_net'])} |")
        if r["regime_funnel"]:
            lines.extend(["","| Allocated state | Symbol-hours | Entry proposals | Closed positions | Net PnL | PF | Expectancy |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
            for q in r["regime_funnel"]:
                lines.append(f"| {q['active_state']} | {q['symbol_hours']} | {q['entry_proposals']} | {q['positions']} | {fmt(q['net_pnl'])} | {fmt(q['position_pf'])} | {fmt(q['expectancy_net'])} |")
        if r.get("range_research_audit"):
            a=r["range_research_audit"]
            lines.extend(["",f"Range reconstruction audit: {'PASS' if a['passed'] else 'REVIEW'}; {a['eligible_proposals']} proposals, {a['closed_positions']} closed positions; issues: {a['issues']}",
                          "", "| Sleeve | TP1 hit | No TP1 | TP1 hit but net loss |","|---|---:|---:|---:|"])
            for q in r["exit_progress_by_sleeve"]:
                lines.append(f"| {q['sleeve']} | {q['tp1_hit']} | {q['no_tp1']} | {q['tp1_hit_net_loss']} |")
        if r.get("range_retest_audit"):
            a=r["range_retest_audit"]
            lines.extend(["",f"Retest audit: {'PASS' if a['passed'] else 'REVIEW'}; seeds {a['seed_count']}; proposals {a['proposals']}; outcomes {a['outcomes']}; issues {a['issues']}"])
        if r.get("range_research_audit",{} ) and r["range_research_audit"].get("edge_outcomes"):
            lines.extend(["",f"Upper-edge extension outcomes: {r['range_research_audit']['edge_outcomes']}; executed edge positions {r['range_research_audit']['edge_positions']}"])
        if r.get("trend_management_audit"):
            a=r["trend_management_audit"]
            lines.extend(["",f"Trend management audit: {'PASS' if a['passed'] else 'REVIEW'}; mode {a['mode']}; expected/observed {a['expected_amendments']}/{a['observed_positions']}; issues: {a['issues']}"])
        if r.get("window_coverage"):
            a=r["window_coverage"]
            lines.extend(["",f"Full-window coverage: {'PASS' if a['passed'] else 'REVIEW'}; recorded/expected 5m cycles {a['recorded_cycles']}/{a['expected_inclusive_open_cycles']}"])
        if r.get("entry_timing_audit"):
            a=r["entry_timing_audit"]
            lines.extend(["",f"5m timing audit: {'PASS' if a['passed'] else 'REVIEW'}; {a['proposal_count']} proposals ({a['off_hour_proposals']} off-hour); {a['decision_count']} decisions; issues: {a['issues']}"])
        lines.extend(["",f"Router coverage: {r['router_coverage']}",*("- "+n for n in r["notes"])])
    for c in comparisons:
        lines.extend(["",f"Run {c['baseline_run']} vs {c['other_run']}: only BTC alignment differs = {c['only_btc_alignment_differs']}; same window = {c['window_matches']}.",
                      "Changed config fields: "+", ".join(c["config_differences"])])
        if c.get("range_setup_comparison"):
            q=c["range_setup_comparison"]
            lines.extend([f"Range setup parity: {q['common_seed_parity_pass']}; reference {q['reference_seeds']}, common {q['shared']}, extra {q['extra_count']}, changed {q['changed_seed_plan_count']}.",
                          f"Hourly model parity: {q['hourly_model_parity']}; hourly price parity: {q['hourly_price_parity']}; only range mode differs: {q['config_only_range_mode']}.",
                          f"Added cohort realized outcomes: {q['comparison_extra']}. Both filled: {q['paired_both_filled']}."])
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives",type=Path,nargs="+",help="Original complete V2.0/V2.1 backtest ZIPs")
    p.add_argument("--out",type=Path,default=Path("phase19e35_C1_research.zip"))
    p.add_argument("--training-report",type=Path,help="Optionally embed the successful training report for a matching model SHA")
    args=p.parse_args()
    out=args.out.resolve()
    if out.exists():p.error(f"Output already exists: {out}; choose a new filename")
    if any(not x.is_file() for x in args.archives):p.error("One or more input ZIPs do not exist")
    if not out.parent.is_dir():p.error("Output directory must exist")
    tmp=None
    try:
        fd,name=tempfile.mkstemp(prefix=".phase19e-",suffix=".zip",dir=out.parent)
        os.close(fd)
        tmp=Path(name)
        reports=[]
        with ZipFile(tmp,"w",compression=ZIP_DEFLATED,compresslevel=6) as z:
            writer=Output(z)
            for source in args.archives:
                print(f"Reading {source.name} ...",flush=True)
                reports.append(pack_one(writer,source))
            if args.training_report:
                training=finite_json(args.training_report.read_bytes())
                require(isinstance(training,dict) and training.get("ok") is True,"Training report is not marked successful")
                digest=training.get("model_sha256")
                require(isinstance(digest,str) and digest in {r["model_sha256"] for r in reports if r["strategy_name"]==V21},
                        "Training report model SHA does not match an included V2.1 run")
                writer.json("training_report.json",training,"User-provided successful training report; SHA matches an included run")
            comparisons=compare(reports)
            writer.json("comparison.json",dict(runs=[select(r,("run_id","source_filename","strategy_name","strategy_version","model_sha256","elapsed_seconds","alignment","sleeve_mode","window","run_metrics","position_summary","ledger","notes")) for r in reports],comparisons=comparisons),"Pair comparison and exact configuration differences")
            writer.write("summary.md",[markdown(reports,comparisons).encode("utf-8")],"Readable summary")
            manifest={"schema":"tradetower_phase19e_v21_compact_exchange_v2","complete":False,
                      "note":"Compact analytical exchange, not a replacement for the complete source export.",
                      "sources":[dict(file=a.name,bytes=a.stat().st_size,run_id=r["run_id"]) for a,r in zip(args.archives,reports)],
                      "files":writer.files}
            z.writestr("research_manifest.json",encoded(manifest))
        with ZipFile(tmp) as z:
            require(z.testzip() is None,"Output ZIP CRC verification failed")
            for m in manifest["files"]:
                h=hashlib.sha256()
                with z.open(m["path"]) as f:
                    for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
                require(h.hexdigest()==m["sha256"],f"Output SHA-256 mismatch {m['path']}")
        # Atomic publish without overwriting existing input/output.
        os.link(tmp,out)
        original=sum(x.stat().st_size for x in args.archives)
        print(f"Done: {out.name} ({out.stat().st_size/1048576:.2f} MiB; original {original/1048576:.2f} MiB)",flush=True)
        if any(r["notes"] for r in reports):print("Review warnings in summary.md; send the compact ZIP anyway.",flush=True)
    except (OSError,ValueError,KeyError,TypeError,BadZipFile) as e:
        p.exit(1,f"ERROR: {e}\nOriginal archives unchanged. No partial output published.\n")
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)


if __name__=="__main__":
    main()
