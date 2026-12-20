#!/usr/bin/env python3
"""Phase 19D.2 independent crypto-market context, read-only historical study.
The pure classify() function is research-only. It is not installed in production.
JSON reference via stdin, complete report JSON via stdout, progress via stderr.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import random
import statistics
import sys

VERSION="phase19d2_crypto_macro_v1"
STEP=4*3600
DAY=86400
FAST=7*DAY
SLOW=30*DAY
HORIZONS=(12,24,72)
PRIMARY=24
SEED=190402
TRIALS=2000
MIN_STATE_DAYS=30
BTC="BTCUSDT"
MODELS=("btc_7d","btc_30d","btc7_breadth7")
STATES=("bullish","bearish","neutral")

def require(condition,message):
    if not condition: raise ValueError(message)

def epoch(s):
    d=s if isinstance(s,datetime) else datetime.fromisoformat(s.replace("Z","+00:00"))
    require(d.tzinfo is not None and d.microsecond==0,"timestamp must be aware and integral")
    return int(d.timestamp())

def utc(t):return datetime.fromtimestamp(t,timezone.utc)
def iso(t):return utc(t).isoformat()
def pct(now,old):return 100*(now/old-1)
def positive(x):return math.isfinite(x) and x>0
def sign(x):return 1 if x>0 else -1 if x<0 else 0
def state(s):return "bullish" if s>0 else "bearish" if s<0 else "neutral"
def direction(label):return 1 if label=="bullish" else -1 if label=="bearish" else 0
def avg(x):return statistics.fmean(x) if x else None
def med(x):return statistics.median(x) if x else None
def quantile(x,p):
    a=sorted(x)
    if not a:return None
    i=(len(a)-1)*p;lo=int(i);hi=math.ceil(i)
    return a[lo]+(a[hi]-a[lo])*(i-lo)

def classify(now, lag7, btc_lag30):
    """All closes passed in must be fully observed at the as-of boundary.
    BTC 7d direction confirmed by >=2/3 ex-BTC 7d breadth. No fitting or sizing.
    Missing or nonpositive data fails closed; never converts missing to neutral.
    """
    require(BTC in now and set(now)==set(lag7) and len(now)>1,"incomplete macro universe")
    require(all(positive(float(v)) for prices in (now,lag7) for v in prices.values()) and (btc_lag30 is None or positive(float(btc_lag30))),"invalid macro close")
    b7=pct(now[BTC],lag7[BTC]);b30=pct(now[BTC],btc_lag30) if btc_lag30 is not None else None
    alts=[pct(now[s],lag7[s]) for s in sorted(now) if s!=BTC]
    n=len(alts);up=sum(x>0 for x in alts);down=sum(x<0 for x in alts)
    btc_dir=sign(b7)
    if btc_dir==1 and 3*up>=2*n:
        broad="bullish";reason="BTC_UP_BREADTH_CONFIRMED"
    elif btc_dir==-1 and 3*down>=2*n:
        broad="bearish";reason="BTC_DOWN_BREADTH_CONFIRMED"
    else:
        broad="neutral"
        reason=("BTC_FLAT" if btc_dir==0 else
                "BREADTH_OPPOSES_BTC" if (btc_dir==1 and 3*down>=2*n) or (btc_dir==-1 and 3*up>=2*n) else
                "BREADTH_NOT_CONFIRMED")
    return {"btc_return_7d_pct":b7,"btc_return_30d_pct":b30,"breadth_up_n":up,
            "breadth_down_n":down,"breadth_flat_n":n-up-down,"breadth_n":n,
            "breadth_up_frac":up/n,"breadth_down_frac":down/n,
            "alt_median_7d_pct":med(alts),"alt_mean_7d_pct":avg(alts),
            "btc_7d":state(btc_dir),"btc_30d":state(sign(b30)) if b30 is not None else None,
            "btc7_breadth7":broad,"reason":reason}

def read_rows(dataset,symbol,start,end):
    from datasets.local_dataset import load_candles
    return load_candles(dataset_id=dataset,symbol=symbol,timeframe="4h",
                        start_time=utc(start),end_time=utc(end))

def market_series(rows,start,end,required_start=None):
    """Map original 4h open times to closes known at open+4h."""
    data={}
    for r in rows:
        t=epoch(r.timestamp); o,h,l,c=map(float,(r.open,r.high,r.low,r.close))
        require(t not in data,f"duplicate 4h candle {iso(t)}")
        require(all(positive(v) for v in (o,h,l,c)) and h>=max(o,c,l) and l<=min(o,c,h),f"invalid 4h OHLC {iso(t)}")
        data[t]=(o,h,l,c)
    requested=set(range(start,end+STEP,STEP))
    require(bool(data),"no candles")
    first=min(data)
    # Only a contiguous missing prefix inside the optional BTC 30d warmup
    # is permitted. All 7d warmup and evaluation candles must exist.
    required_start=start if required_start is None else required_start
    require(first<=required_start,"required 7d warmup unavailable")
    expected=set(range(max(start,first),end+STEP,STEP))
    missing=expected-set(data);extra=set(data)-requested
    require(not missing and not extra,f"4h grid mismatch: missing {len(missing)}, extra {len(extra)}, first_missing {iso(min(missing)) if missing else None}")
    digest=hashlib.sha256()
    for t,bar in sorted(data.items()):
        digest.update((str(t)+","+",".join(float.hex(v) for v in bar)+"\n").encode())
    return {t+STEP:v[3] for t,v in data.items()},digest.hexdigest()

def forward(prices,alts,t,h):
    u=t+h*3600
    out=[pct(prices[s][u],prices[s][t]) for s in alts]
    return {"alt_mean_pct":avg(out),"alt_median_pct":med(out),
            "alt_up_frac":sum(x>0 for x in out)/len(out),
            "btc_pct":pct(prices[BTC][u],prices[BTC][t])}

def period(t):
    d=utc(t)
    return f"{d.year}-Q{(d.month-1)//3+1}"

def mean_return(rows,h):
    f=[r["forward"][str(h)] for r in rows]
    target=[v["alt_mean_pct"] for v in f]
    return {"n":len(f),"alt_mean_pct":avg(target),"alt_median_pct":med(target),
            "alt_up_fraction":avg([float(x>0) for x in target]),
            "mean_forward_asset_breadth_up":avg([v["alt_up_frac"] for v in f]),
            "btc_mean_pct":avg([v["btc_pct"] for v in f])}

def metrics(rows,h,model):
    known=[r for r in rows if r[model] in STATES]
    dirs=[r for r in known if direction(r[model])]
    def signed(r):return direction(r[model])*r["forward"][str(h)]["alt_mean_pct"]
    return {"n":len(rows),"known_n":len(known),"directional_n":len(dirs),"directional_coverage":len(dirs)/len(rows) if rows else None,
            "states":{s:mean_return([r for r in known if r[model]==s],h) for s in STATES},
            "mean_signed_pct_directional":avg([signed(r) for r in dirs]),
            "direction_hit_fraction":avg([float(signed(r)>0) for r in dirs]),
            "zero_return_directional_n":sum(signed(r)==0 for r in dirs),
            "mean_signed_score_pct_known_dates_neutral_zero":avg([signed(r) for r in known])}

def confirmed(row):return row["btc7_breadth7"]!="neutral"

def btc_signed(r,h):return direction(r["btc_7d"])*r["forward"][str(h)]["alt_mean_pct"]

def confirm_delta(rows,h,side=None):
    population=[r for r in rows if direction(r["btc_7d"]) and (side is None or r["btc_7d"]==side)]
    yes=[btc_signed(r,h) for r in population if confirmed(r)]
    no=[btc_signed(r,h) for r in population if not confirmed(r)]
    a,b=avg(yes),avg(no)
    return {"confirmed_n":len(yes),"unconfirmed_n":len(no),"confirmed_mean_signed_pct":a,
            "unconfirmed_mean_signed_pct":b,"difference_pct":a-b if a is not None and b is not None else None}

def comparison(rows,h):
    result={"no_macro_unconditional":mean_return(rows,h),
            "models":{m:metrics(rows,h,m) for m in MODELS},
            "confirmation_increment":{s:confirm_delta(rows,h,None if s=="both" else s) for s in ("both","bullish","bearish")}}
    # Abstention = zero score, not a portfolio/account return or comparable
    # capital exposure. Use per-state and confirmed/unconfirmed outcomes first.
    dif=[(direction(r["btc7_breadth7"])-direction(r["btc_7d"]))*r["forward"][str(h)]["alt_mean_pct"] for r in rows]
    result["paired_neutral_zero_score_delta_vs_btc7_pct"]=avg(dif)
    common=[r for r in rows if r["btc_30d"] in STATES]
    result["common_dates_with_slow_comparator"]={"n":len(common),"models":{m:metrics(common,h,m) for m in MODELS}}
    return result

def block_intervals(rows,h):
    # Resample calendar-week clusters (all days, shared cross-asset outcomes).
    # Descriptive uncertainty; long horizon / overlapping regime episodes remain dependent.
    weeks=defaultdict(list)
    for r in rows:weeks[utc(epoch(r["asof"])).isocalendar()[:2]].append(r)
    blocks=list(weeks.values());rng=random.Random(SEED+h)
    dists={k:[] for k in ("confirmed_minus_unconfirmed_both","confirmed_minus_unconfirmed_bullish",
                           "confirmed_minus_unconfirmed_bearish","paired_neutral_zero_score_delta")}
    for _ in range(TRIALS):
        sample=[r for block in rng.choices(blocks,k=len(blocks)) for r in block]
        for s in ("both","bullish","bearish"):
            d=confirm_delta(sample,h,None if s=="both" else s)["difference_pct"]
            if d is not None:dists["confirmed_minus_unconfirmed_"+s].append(d)
        dists["paired_neutral_zero_score_delta"].append(avg([(direction(r["btc7_breadth7"])-direction(r["btc_7d"]))*r["forward"][str(h)]["alt_mean_pct"] for r in sample]))
    return {"calendar_week_clusters":len(blocks),"resamples":TRIALS,
            "intervals":{k:{"valid_resamples":len(v),"p025":quantile(v,.025),"p975":quantile(v,.975)} for k,v in dists.items()}}

def alignment(side,label):
    return "neutral" if label=="neutral" else "aligned" if (side=="long")== (label=="bullish") else "opposed"

def join_positions(reference,states):
    out=[]
    for p in reference:
        t=epoch(p["decision_at"]);m=states[t-t%STEP]
        out.append({**p,"macro_asof":m["asof"],"macro_state":m["btc7_breadth7"],
                    "btc_only_state":m["btc_7d"],"macro_alignment":alignment(p["side"],m["btc7_breadth7"]),
                    "btc_alignment":alignment(p["side"],m["btc_7d"]),
                    "quarter":period(t),"month":utc(t).strftime("%Y-%m")})
    return out

def ledger_stats(rows):
    n=len(rows)
    return {"n":n,"net_pnl_sum_observed":math.fsum(r["net_pnl"] for r in rows),
            "mean_realized_r":avg([r["realized_r"] for r in rows]),
            "win_fraction":avg([float(r["net_pnl"]>0) for r in rows])}

def event_stats(rows):
    result={"n":len(rows)}
    for h in ("6","12"):
        s=[p["event_r"][h]["signal"] for p in rows]
        result[h]={"mean_signal_r":avg(s),"positive_fraction":avg([float(x>0) for x in s]),
                   "signal_minus_same_time_coin_r":avg([p["event_r"][h]["signal"]-p["event_r"][h]["same_time_coin"] for p in rows]),
                   "signal_minus_same_time_momentum_r":avg([p["event_r"][h]["signal"]-p["event_r"][h]["same_time_momentum"] for p in rows]),
                   "signal_minus_matched_time_same_side_r":avg([p["event_r"][h]["signal"]-p["event_r"][h]["matched_time_same_side"] for p in rows])}
    return result

def group_stats(rows,fn):
    output={"all":fn(rows)}
    for key in ("macro_state","macro_alignment","btc_alignment","quarter","regime","side","symbol"):
        groups=defaultdict(list)
        for p in rows:groups[p[key]].append(p)
        output[key]={k:fn(v) for k,v in sorted(groups.items())}
    mixed=defaultdict(list)
    for p in rows:mixed["|".join((p["regime"],p["side"],p["macro_alignment"]))].append(p)
    output["regime_side_alignment"]={k:fn(v) for k,v in sorted(mixed.items())}
    q=defaultdict(list)
    for p in rows:q[p["quarter"]+"|"+p["macro_alignment"]].append(p)
    output["quarter_alignment"]={k:fn(v) for k,v in sorted(q.items())}
    return output

def state_timelines(timeline):
    episodes=[]; current=None
    for row in timeline:
        label=row["btc7_breadth7"]
        if current is None or label!=current["state"]:
            if current is not None:episodes.append(current)
            current={"state":label,"start_asof":row["asof"],"last_asof":row["asof"],"bars":1}
        else:current["last_asof"]=row["asof"];current["bars"]+=1
    episodes.append(current)
    groups=defaultdict(list)
    for row in timeline:groups[row["asof"][:7]].append(row)
    return {"four_hour_counts":dict(Counter(x["btc7_breadth7"] for x in timeline)),
            "transitions":len(episodes)-1,"episodes_n":len(episodes),
            "median_episode_hours":med([e["bars"]*4 for e in episodes]),
            "month_state_counts":{k:dict(Counter(x["btc7_breadth7"] for x in v)) for k,v in sorted(groups.items())},
            "episodes":episodes}

def analyze(ref,loader=read_rows):
    require(ref.get("schema")=="phase19d2_reference_v1","bad reference schema")
    start,end=epoch(ref["start_time"]),epoch(ref["end_time"])
    require(start%DAY==end%DAY==0 and end-start>=90*DAY and end-start<=366*DAY,"research window must be bounded, UTC-day aligned")
    symbols=ref["symbols"];alts=[s for s in symbols if s!=BTC]
    require(len(symbols)==len(set(symbols))==18 and BTC in symbols,"require frozen 18-asset cohort")
    prices={};integrity={}
    required_first=start-FAST-STEP;last=end-STEP
    for s in symbols:
        print(f"Reading 4h {s}",file=sys.stderr,flush=True)
        first=start-SLOW-STEP if s==BTC else required_first
        try:prices[s],digest=market_series(loader(ref["dataset_id"],s,first,last),first,last,required_start=required_first)
        except Exception as exc:raise ValueError(f"{s}: {exc}") from exc
        integrity[s]={"rows":len(prices[s]),"first_close":iso(min(prices[s])),"last_close":iso(max(prices[s])),"ohlc_sha256":digest}
    for s,opened,close in ref["anchors"]:
        t=epoch(opened)+STEP
        require(t in prices[s] and math.isclose(prices[s][t],float(close),rel_tol=1e-9,abs_tol=1e-12),f"4h price anchor mismatch {s} {opened}")
    states={}
    for t in range(start,end,STEP):
        context=classify({s:prices[s][t] for s in symbols},{s:prices[s][t-FAST] for s in symbols},prices[BTC].get(t-SLOW))
        states[t]={"asof":iso(t),**context}
    # Common daily 00:00 UTC sample, 24h primary nonoverlapping; 72h sensitivity overlaps.
    daily=[]
    for t in range(start,end-max(HORIZONS)*3600+1,DAY):
        daily.append({**states[t],"quarter":period(t),"forward":{str(h):forward(prices,alts,t,h) for h in HORIZONS}})
    reports={}
    for h in HORIZONS:
        reports[str(h)]={"full_year":comparison(daily,h),
                         "quarters":{q:comparison([r for r in daily if r["quarter"]==q],h) for q in sorted(set(r["quarter"] for r in daily))},
                         "weekly_resampling":block_intervals(daily,h)}
    c1=join_positions(ref["C1_D1_events"],states)
    annual=join_positions(ref["annual_positions"],states)
    require(len(c1)==ref["archives"]["C1"]["matched_count"] and len(annual)==ref["archives"]["annual"]["positions"],"archive position counts differ")
    primary=reports[str(PRIMARY)]["full_year"]
    stats=primary["models"]["btc7_breadth7"]["states"]
    inc=primary["confirmation_increment"]
    flags={"all_three_states_at_least_30_days":all(stats[s]["n"]>=MIN_STATE_DAYS for s in STATES),
           "bullish_positive_mean_alt_return":stats["bullish"]["alt_mean_pct"] is not None and stats["bullish"]["alt_mean_pct"]>0,
           "bearish_negative_mean_alt_return":stats["bearish"]["alt_mean_pct"] is not None and stats["bearish"]["alt_mean_pct"]<0,
           "confirmed_direction_signed_mean_positive":primary["models"]["btc7_breadth7"]["mean_signed_pct_directional"] is not None and primary["models"]["btc7_breadth7"]["mean_signed_pct_directional"]>0,
           "confirmation_increment_positive_both_signs":all(inc[s]["difference_pct"] is not None and inc[s]["difference_pct"]>0 for s in ("bullish","bearish"))}
    return {"ok":True,"version":VERSION,"source_hashes":ref["source_hashes"],"archives":ref["archives"],
            "dataset_id":ref["dataset_id"],"symbols":symbols,"start_time":ref["start_time"],"end_time":ref["end_time"],
            "spec":{"primary_model":"btc7_breadth7","btc_fast_days":7,"btc_slow_comparator_days":30,
                    "breadth_lookback_days":7,"breadth_threshold":"at least 2/3 ex-BTC assets",
                    "min_primary_days_per_state":MIN_STATE_DAYS,"primary_forward_hours":PRIMARY,
                    "sensitivity_hours":[12,72],"classification_clock":"4h closed bars UTC",
                    "warmup":"7d required for all; BTC 30d optional leading contiguous prefix only; explicit unavailable slow labels",
                    "evaluation_clock":"00:00 UTC daily; common sample for all horizons",
                    "target":"equal-weight mean simple forward price returns of ex-BTC cohort",
                    "bootstrap_seed":SEED,"bootstrap_samples":TRIALS},
            "integrity":{"unique_4h_price_anchors_verified":len(ref["anchors"]),
                         "C1_5m_boundary_checks_in_anchors":ref["C1_4h_boundary_price_checks"],
                         "asset_ranges":integrity},
            "counts":{"4h_states":len(states),"daily_evaluation_points":len(daily),"C1_D1":len(c1),"annual_positions":len(annual)},
            "primary_descriptive_flags_not_acceptance_gate":flags,"state_timeline_stats":state_timelines(list(states.values())),
            "market_evaluation":reports,"C1_D1_conditional_event_stats":group_stats(c1,event_stats),
            "annual_91_conditional_ledger_stats":group_stats(annual,ledger_stats),
            "timeline":list(states.values()),"daily_market_outcomes":daily,"C1_D1_joined":c1,"annual_91_joined":annual,
            "limitations":[
                "Crypto-market context over fixed reference futures universe, not global macroeconomic regime. Cohort chosen historically, not a point-in-time market-cap universe; survivorship/selection bias remains.",
                "2025 already examined; all quarters retrospective development/diagnostic, never untouched OOS. No rule sweep or fitting in this study.",
                "4h context uses candle closes at or before decision. Forward outcomes are price measures, not executable strategy fills. No fees, funding, leverage or portfolio returns in market target.",
                "BTC 7d-only and 30d-only comparators. Primary model cannot reverse BTC7 direction, only abstain when breadth fails. On confirmed dates their directions are identical. Neutral does not mean tradable sideways.",
                "Confirmed vs nonconfirmed comparisons condition on BTC sign; score with neutral=zero is a descriptive abstention measure, not matched market exposure.",
                "One observation per UTC day on common 363-day reference grid; 24h target intervals nonoverlap but market returns/regimes dependent. 72h horizons overlap. Weekly resampling is descriptive, not formal significance.",
                "C1 event studies and earlier annual ledger overlap; separate attribution only, not independent samples or counterfactual macro-gated portfolio replay. Annual outcomes reflect historical execution; C1 6h/12h event R uses D1's different fixed-horizon cost/risk contract.",
                "No integration, strategy modifications or approval of a macro gate. Missing primary data are errors, not neutral. Only an optional BTC slow warmup prefix may be unavailable; slow comparisons explicitly report common dates. Current market classification is not inferred from 2025 data."
            ]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--reference",default="-")
    args=p.parse_args()
    try:
        if args.reference=="-":ref=json.load(sys.stdin)
        else:
            with open(args.reference,encoding="utf-8") as f:ref=json.load(f)
        json.dump(analyze(ref),sys.stdout,allow_nan=False,separators=(",",":"));print()
    except Exception as exc:
        print(f"MACRO STUDY FAILED: {exc}",file=sys.stderr);sys.exit(2)
