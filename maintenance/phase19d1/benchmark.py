#!/usr/bin/env python3
"""TradeTower Phase 19D.1: read-only, matched signal benchmark.
Run within the existing backtest container (PYTHONPATH=/app/app).
JSON reference from stdin; JSON results to stdout; progress/errors to stderr.
No orders, backtest jobs, cache writes, or database modifications.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import random
import statistics
import sys

VERSION = "phase19d1_signal_benchmark_v1"
STEP = 300
HORIZONS = (6, 12)
PRIMARY = 6
WARMUP = 12 * 3600
TREND_LOOKBACK = 4 * 3600
ATR_PERIOD = 14
ATR_MULTIPLE = 3.0
SESSION_HOURS = 6
VOL_LOW, VOL_HIGH = 0.8, 1.25
MIN_POOL = 50
TRIALS = 1000
SEED = 190401
CONTROLS = ("signal", "same_time_long", "same_time_short", "same_time_momentum",
            "same_time_coin", "matched_time_same_side", "matched_time_coin",
            "matched_time_momentum", "matched_time_long", "matched_time_short")
RANDOM_CONTROLS = ("same_time_coin", "matched_time_same_side", "matched_time_coin",
                   "matched_time_momentum", "matched_time_long", "matched_time_short")


def fail(msg):
    raise ValueError(msg)


def epoch(value):
    d = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None or d.microsecond:
        fail(f"Timestamp must be aware, integral seconds: {value}")
    return int(d.timestamp())


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc)


def iso(t):
    return utc(t).isoformat()


def group_time(t):
    d = utc(t)
    return (d.strftime("%Y-%m"), d.hour // SESSION_HOURS)


def finite_positive(x):
    return math.isfinite(x) and x > 0


def match_price(a, b):
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)


def pctile(values, p):
    v = sorted(values)
    i = (len(v) - 1) * p
    lo, hi = int(i), math.ceil(i)
    return v[lo] + (v[hi] - v[lo]) * (i-lo)


def mean(values):
    return statistics.fmean(values)


def read_rows(dataset_id, symbol, start, end):
    # Existing project's range-aware, serial parquet decoder, using the
    # dataset catalog. PGOPTIONS should force read-only connections.
    from datasets.local_dataset import load_candles
    return load_candles(dataset_id=dataset_id, symbol=symbol, timeframe="5m",
                        start_time=utc(start), end_time=utc(end))


def build_market(rows, start, end):
    bars = {}
    digest = hashlib.sha256()
    for row in rows:
        t = epoch(row.timestamp)
        if t in bars:
            fail(f"duplicate candle: {iso(t)}")
        o,h,l,c = map(float, (row.open, row.high, row.low, row.close))
        if not all(map(finite_positive, (o,h,l,c))) or h < max(o,c,l) or l > min(o,c,h):
            fail(f"invalid OHLC: {iso(t)}")
        bars[t] = (o,h,l,c)
    expected = set(range(start-WARMUP, end+STEP, STEP))
    if set(bars) != expected:
        missing = sorted(expected - set(bars))
        fail(f"non-contiguous price grid: missing={len(missing)}, extra={len(set(bars)-expected)}, first_missing={iso(missing[0]) if missing else None}")
    # Hash the exact OHLC range used, including warmup. This does not claim
    # equality to unarchived candle bytes from C1.
    for t, b in sorted(bars.items()):
        digest.update((str(t)+","+",".join(float.hex(x) for x in b)+"\n").encode())
    # Aggregate only completed UTC-aligned 15m bars. A trailing SMA of true
    # ranges is a conservative, transparent volatility proxy, not exact
    # production Wilder ATR.
    atr_at = {}
    tr = []
    prior = None
    first = start-WARMUP
    aligned = first + (-first % 900)
    for t in range(aligned, end-900+1, 900):
        if any(t+k*STEP not in bars for k in range(3)):
            fail("missing 15m component")
        b = [bars[t+k*STEP] for k in range(3)]
        high, low, close = max(x[1] for x in b), min(x[2] for x in b), b[-1][3]
        if prior is not None:
            tr.append(max(high-low, abs(high-prior), abs(low-prior)))
            if len(tr) >= ATR_PERIOD:
                atr_at[t+900] = mean(tr[-ATR_PERIOD:])
        prior = close
    # All features use bars closing at or before t. Entry and exit outcomes
    # use subsequent bar OPENS. Only the range ending at end is analyzed.
    features = {}
    groups = defaultdict(list)
    max_h = max(HORIZONS)*3600
    for t in range(start+STEP, end-max_h+1, STEP):
        close = bars[t-STEP][3]
        atr = atr_at.get(t - t%900)
        if not finite_positive(atr or 0):
            continue
        prior_close = bars[t-STEP-TREND_LOOKBACK][3]
        # Ties use long to keep opportunity counts identical.
        side = 1 if close >= prior_close else -1
        risk_frac = ATR_MULTIPLE*atr/close
        returns = tuple(bars[t+h*3600][0]/bars[t][0]-1 for h in HORIZONS)
        features[t] = (risk_frac, side, returns)
        groups[group_time(t)].append(t)
    return bars, features, groups, digest.hexdigest()


def pnl(notional, raw_ret, side, entry_fee, exit_fee, entry_slip, exit_slip):
    # Unit size targets identical reference-price notional. All bps rates
    # are fractions, not percentages. Fees use actual adverse fill values.
    x = 1 + side*entry_slip
    y = (1+raw_ret)*(1-side*exit_slip)
    return notional*(side*(y-x) - entry_fee*x - exit_fee*y)


def costs(ref, scenario="taker"):
    maker = float(ref["maker_fee_bps"])/10000
    taker = float(ref["taker_fee_bps"])/10000
    mult = 2 if scenario == "double_slippage" else 1
    half_spread = float(ref["spread_bps"])/20000
    entry_slip = mult*float(ref["entry_slippage_bps"])/10000 + half_spread
    exit_slip = mult*float(ref["exit_slippage_bps"])/10000 + half_spread
    if scenario == "frictionless":
        return (0,0,0,0)
    return (maker if scenario == "maker_taker" else taker, taker, entry_slip, exit_slip)


def fixed_controls(returns, momentum, side, notional, cfg):
    long = pnl(notional, returns, 1, *cfg)
    short = pnl(notional, returns, -1, *cfg)
    return (long if side == 1 else short, long, short,
            long if momentum == 1 else short, (long+short)/2)


def pool_controls(returns, momentum, side, notional, cfg):
    long = pnl(notional, returns, 1, *cfg)
    short = pnl(notional, returns, -1, *cfg)
    return (long if side == 1 else short, (long+short)/2,
            long if momentum == 1 else short, long, short)


def cluster_interval(events, horizon, control):
    # Conditional exploratory weekly block resampling. Both sides of each
    # pair are resampled together. Not an iid trade-level confidence interval.
    by_week = defaultdict(list)
    for event in events:
        week = utc(epoch(event["decision_at"])).isocalendar()[:2]
        r = event["horizons"][str(horizon)]["r"]
        by_week[week].append(r["signal"]-r[control])
    blocks = [(math.fsum(x), len(x)) for x in by_week.values()]
    rng = random.Random(SEED + horizon)
    estimates = []
    for _ in range(TRIALS):
        resample = rng.choices(blocks, k=len(blocks))
        estimates.append(math.fsum(x[0] for x in resample)/sum(x[1] for x in resample))
    return {"weeks": len(blocks), "p025": pctile(estimates,.025), "p975": pctile(estimates,.975)}


def summarize(events, trial_sums):
    results = {}
    for h in HORIZONS:
        key = str(h)
        metrics = {}
        for c in CONTROLS:
            values = [e["horizons"][key]["r"][c] for e in events]
            net = [e["horizons"][key]["net"][c] for e in events]
            item = {
                "mean_r": mean(values), "mean_net_per_event": mean(net),
                "sum_net_nonportfolio": math.fsum(net),
                "positive_event_fraction": (sum(x>0 for x in values)/len(values)
                                            if c in CONTROLS[:4] else None),
            }
            if c != "signal":
                item["signal_minus_control_mean_r"] = mean(
                    e["horizons"][key]["r"]["signal"]-e["horizons"][key]["r"][c] for e in events)
                item["paired_week_resample_interval"] = cluster_interval(events, h, c)
            if c in RANDOM_CONTROLS:
                trials = [x/len(events) for x in trial_sums[key][c]]
                signal_mean = mean(e["horizons"][key]["r"]["signal"] for e in events)
                item["conditional_randomization"] = {
                    "trials": TRIALS, "p05_mean_r": pctile(trials,.05),
                    "median_mean_r": pctile(trials,.5), "p95_mean_r": pctile(trials,.95),
                    "fraction_at_or_above_signal": sum(x>=signal_mean for x in trials)/TRIALS,
                }
            metrics[c] = item
        sensitivities = {}
        for scenario in ("frictionless", "maker_taker", "double_slippage"):
            sensitivities[scenario] = {
                c: mean(e["horizons"][key]["sensitivity_mean_r"][scenario][c] for e in events)
                for c in CONTROLS
            }
        by_group = {}
        for field in ("month", "regime", "side", "symbol"):
            groups = defaultdict(list)
            for e in events:
                groups[e[field]].append(e)
            by_group[field] = {group: {"n": len(rows), "mean_r": {
                c: mean(e["horizons"][key]["r"][c] for e in rows) for c in CONTROLS
            }} for group, rows in sorted(groups.items())}
        results[key] = {"controls": metrics, "cost_sensitivity_mean_r": sensitivities, "groups": by_group}
    return results


def analyze(ref, loader=read_rows):
    if ref.get("schema") != "phase19d1_reference_v1":
        fail("unsupported reference schema")
    start, end = epoch(ref["start_time"]), epoch(ref["end_time"])
    if start%900 or end%900 or end-start < 86400 or end-start > 366*86400:
        fail("Use UTC 15m-aligned bounded research window, <= 366 days")
    symbols = ref["symbols"]
    if len(symbols) != len(set(symbols)) or not symbols or len(symbols)>50:
        fail("invalid universe")
    risk_budget = float(ref["starting_capital"])*float(ref["risk_per_trade_pct"])/100
    max_notional = float(ref["starting_capital"])*float(ref["risk_max_leverage"])
    if not finite_positive(risk_budget) or not finite_positive(max_notional):
        fail("invalid risk assumptions")
    configs = {s:costs(ref,s) for s in ("taker","frictionless","maker_taker","double_slippage")}
    if any(not math.isfinite(x) or x<0 or x>=1 for cfg in configs.values() for x in cfg):
        fail("invalid cost rates")
    refs = ref["events"]
    if len(refs) != ref["reference_summary"]["positions"] or len(refs) != len({e["position_id"] for e in refs}):
        fail("invalid reference count/IDs")
    if any(e["symbol"] not in symbols or e["side"] not in ("long","short") or not start<epoch(e["decision_at"])<=end for e in refs):
        fail("invalid reference event")
    trial_sums = {str(h): {c:[0.0]*TRIALS for c in RANDOM_CONTROLS} for h in HORIZONS}
    by_symbol = {}
    included = []
    excluded = []
    verified_marks = 0
    for symbol in symbols:
        print(f"Reading {symbol}", file=sys.stderr, flush=True)
        bars, features, groups, digest = build_market(loader(ref["dataset_id"],symbol,start-WARMUP,end),start,end)
        for when, closes in ref["sampled_closes"]:
            t = epoch(when)
            if t-STEP not in bars or symbol not in closes or not match_price(bars[t-STEP][3], closes[symbol]):
                fail(f"Historical price anchor mismatch: {symbol} {when}")
            verified_marks += 1
        by_symbol[symbol] = {"ohlc_sha256":digest,"rows":len(bars),"eligible_times":len(features)}
        for event in (x for x in refs if x["symbol"]==symbol):
            t = epoch(event["decision_at"])
            if t-STEP not in bars or not match_price(bars[t-STEP][3],event["entry_close"]):
                fail(f"Entry decision close mismatch: {symbol} {iso(t)}")
            if t not in features:
                excluded.append({"position_id":event["position_id"],"reason":"horizon_outside_window" if t+max(HORIZONS)*3600>end else "past_volatility_unavailable"})
                continue
            risk_frac, momentum, returns = features[t]
            pool = [u for u in groups[group_time(t)] if abs(u-t)>=max(HORIZONS)*3600
                    and VOL_LOW<=features[u][0]/risk_frac<=VOL_HIGH]
            if len(pool)<MIN_POOL:
                excluded.append({"position_id":event["position_id"],"reason":"insufficient_matched_times","pool_size":len(pool)})
                continue
            notional = min(risk_budget/risk_frac,max_notional)
            side = 1 if event["side"]=="long" else -1
            rng = random.Random(SEED+int(event["position_id"]))
            choices = [rng.randrange(len(pool)) for _ in range(TRIALS)]
            coin = [rng.randrange(2) for _ in range(TRIALS)]
            coin_time = [rng.randrange(2) for _ in range(TRIALS)]
            out = {k:event[k] for k in ("position_id","symbol","side","regime","decision_at")}
            out.update(month=group_time(t)[0],matched_pool=len(pool),notional=notional,
                       target_risk=risk_budget,estimated_signal_risk=notional*risk_frac,
                       mean_matched_estimated_risk=notional*mean(features[u][0] for u in pool),
                       notional_capped=notional<risk_budget/risk_frac,
                       horizon_minutes=[h*60 for h in HORIZONS],horizons={})
            for hi,h in enumerate(HORIZONS):
                key=str(h)
                values={}
                sensitivities={}
                for scenario,cfg in configs.items():
                    fixed = fixed_controls(returns[hi],momentum,side,notional,cfg)
                    pooled=[pool_controls(features[u][2][hi],features[u][1],side,notional,cfg) for u in pool]
                    expected = tuple(mean(row[j] for row in pooled) for j in range(5))
                    control_values=dict(zip(CONTROLS,fixed+expected))
                    if scenario!="taker":
                        sensitivities[scenario]={c:x/risk_budget for c,x in control_values.items()}
                        continue
                    values=control_values
                    long0, short0=fixed[1],fixed[2]
                    for j,idx in enumerate(choices):
                        same, _, mom, long, short = pooled[idx]
                        realized=(long0 if coin[j] else short0,same,long if coin_time[j] else short,mom,long,short)
                        for c,x in zip(RANDOM_CONTROLS,realized):
                            trial_sums[key][c][j]+=x/risk_budget
                out["horizons"][key]={"net":values,"r":{c:x/risk_budget for c,x in values.items()},"sensitivity_mean_r":sensitivities}
            included.append(out)
        del bars,features,groups
    if not included:
        fail("No matched eligible events")
    included.sort(key=lambda e:(e["decision_at"],e["symbol"],e["position_id"]))
    coverage=len(included)/len(refs)
    return {
        "ok":True,"version":VERSION,
        "coverage_status":"review_required" if coverage<.9 else "coverage_at_least_90pct_not_an_edge_gate",
        "reference_run_id":ref["run_id"], "reference_summary":ref["reference_summary"],
        "reference_archive_sha256":ref["source_archive_sha256"],"reference_config_sha256":ref["config_sha256"],
        "dataset_id":ref["dataset_id"],"start_time":ref["start_time"],"end_time":ref["end_time"],
        "spec":{"primary_hours":PRIMARY,"sensitivity_hours":12,"warmup_hours":WARMUP/3600,
                "momentum_lookback_hours":TREND_LOOKBACK/3600,"atr":"3 x SMA(14) true range of fully closed 15m bars",
                "risk_budget":risk_budget,"max_notional":max_notional,"session_utc_hours":SESSION_HOURS,
                "matched_volatility_ratio":[VOL_LOW,VOL_HIGH],"min_pool":MIN_POOL,"seed":SEED,"trials":TRIALS,
                "cost_rates_entry_fee_exit_fee_entry_slip_exit_slip":configs},
        "integrity":{"sampled_price_anchors_verified":verified_marks,"asset_ranges":by_symbol,
                     "signal_decision_closes_verified":len(refs)},
        "counts":{"reference_events":len(refs),"included":len(included),"excluded":len(excluded),"coverage":coverage,
                  "median_matching_pool":statistics.median(e["matched_pool"] for e in included),
                  "notional_capped":sum(e["notional_capped"] for e in included)},
        "limitations":[
            "Retrospective conditional event study on filled, approved C1 entries; not an all-opportunity classifier test.",
            "Fixed horizon, matched per-event notional and target risk unit, no simulated stops, partial TPs, SL2, dynamic sizing, portfolio limits or cash compounding. Realized losses can exceed one R.",
            "Uses next available 5m bar open on exact boundary and adverse taker costs. Maker/taker scenario is lower-cost sensitivity only; not a claim of limit-order execution.",
            "Random matched times share asset, month, UTC session, approximate trailing volatility, time horizon and notional; sampling with replacement. Market paths and events overlap; all controls inherit retrospective C1 population.",
            "Mean-R randomization fractions and weekly resampling intervals are descriptive, not independent statistical proof or p-values. No funding or liquidation model.",
            "No OOS claim, no future candle inputs to direction/volatility, no parameter search. Later full-engine tests must preserve execution and risk policies."
        ],
        "results":summarize(included,trial_sums),"excluded":sorted(excluded,key=lambda e:e["position_id"]),"events":included,
    }


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference",default="-",help="JSON path or - for stdin")
    args=p.parse_args()
    try:
        if args.reference=="-":
            ref=json.load(sys.stdin)
        else:
            with open(args.reference,encoding="utf-8") as f: ref=json.load(f)
        result=analyze(ref)
        json.dump(result,sys.stdout,indent=2,allow_nan=False)
        print()
    except Exception as exc:
        print(f"BENCHMARK FAILED: {exc}",file=sys.stderr)
        sys.exit(2)
