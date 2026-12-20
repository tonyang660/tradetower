"""Causal event accounting shared by subsequent D4 strategy studies.

No service dependencies. All prices use a per-unit ledger. The observation
boundary censors a position; it is not an actual strategy exit.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import struct

STEP = 300

def require(ok, message):
    if not ok:
        raise ValueError(message)

def utc(t):
    return datetime.fromtimestamp(t, timezone.utc)

def epoch(value):
    d = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(d.tzinfo is not None and not d.microsecond, "invalid candle timestamp")
    return int(d.timestamp())

@dataclass
class Series:
    first: int
    step: int
    bars: list
    sha256: str = ""

    @property
    def end(self):
        return self.first + len(self.bars) * self.step

    def index(self, t):
        require((t-self.first) % self.step == 0 and self.first <= t < self.end,
                f"open timestamp out of grid {utc(t)}")
        return (t-self.first)//self.step

    def completed(self, t, n):
        """Bars ending by t, never the bar opening at t."""
        require((t-self.first)%self.step == 0 and self.first+n*self.step <= t <= self.end,
                f"insufficient closed lookback {utc(t)}")
        i=(t-self.first)//self.step
        return self.bars[i-n:i]

    def bar(self, t):
        return self.bars[self.index(t)]

def series_from_rows(rows, first, end, step, label):
    require(end > first and (end-first)%step == 0, "invalid interval")
    arr=[]; digest=hashlib.sha256()
    for i,r in enumerate(rows):
        t=epoch(r.timestamp)
        require(t==first+i*step and t<end,
                f"{label}: grid mismatch row {i}: got {utc(t)}, expected {utc(first+i*step)}")
        b=tuple(map(float,(r.open,r.high,r.low,r.close)))
        o,h,l,c=b
        require(all(math.isfinite(x) and x>0 for x in b) and h>=max(o,l,c) and l<=min(o,h,c),
                f"{label}: invalid OHLC {utc(t)}")
        arr.append(b);digest.update(struct.pack("<qdddd",t,*b))
    require(len(arr)==(end-first)//step,
            f"{label}: row-count mismatch {len(arr)} vs {(end-first)//step}")
    return Series(first,step,arr,digest.hexdigest())

def crosscheck(five, fifteen):
    require(five.step==300 and fifteen.step==900 and five.first<=fifteen.first and five.end==fifteen.end,
            "crosscheck grid mismatch")
    for j,bar in enumerate(fifteen.bars):
        t=fifteen.first+900*j
        i=five.index(t);g=five.bars[i:i+3]
        a=(g[0][0],max(x[1] for x in g),min(x[2] for x in g),g[-1][3])
        require(all(math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-12) for x,y in zip(a,bar)),
                f"5m/15m OHLC mismatch at {utc(t)}: aggregated {a}, stored {bar}")
    return len(fifteen.bars)

def aggregate_15m(five):
    """UTC-aligned aggregation of strictly validated, contiguous 5m bars.
    The resulting candle becomes available only at its closing timestamp."""
    require(five.step == 300 and five.first % 900 == 0 and five.end % 900 == 0
            and len(five.bars) % 3 == 0, "5m series not aligned to 15m grid")
    digest=hashlib.sha256(); arr=[]
    for i in range(0,len(five.bars),3):
        g=five.bars[i:i+3]; t=five.first+i*300
        b=(g[0][0],max(x[1] for x in g),min(x[2] for x in g),g[-1][3])
        arr.append(b);digest.update(struct.pack("<qdddd",t,*b))
    return Series(five.first,900,arr,digest.hexdigest())

def audit_15m(derived, native, limit=10):
    """Compare the independently stored reference without substituting any
    native fields into the canonical execution grid. Preserve exact counts,
    maxima, first samples and largest discrepancies; close disagreement blocks."""
    require(derived.step==native.step==900 and derived.first==native.first
            and derived.end==native.end, "reference audit grid mismatch")
    fields=("open","high","low","close")
    counts={k:0 for k in fields}; max_abs={k:0. for k in fields}; max_bps={k:0. for k in fields}
    first=[];worst=[];months={};n=0
    for i,(a,b) in enumerate(zip(derived.bars,native.bars)):
        diff=[j for j in range(4) if not math.isclose(a[j],b[j],rel_tol=1e-9,abs_tol=1e-12)]
        if not diff:continue
        n+=1;t=derived.first+i*900; m=utc(t).strftime("%Y-%m")
        months[m]=months.get(m,0)+1
        bps=[10000*(a[j]-b[j])/b[j] for j in range(4)]
        for j in diff:
            k=fields[j];counts[k]+=1
            max_abs[k]=max(max_abs[k],abs(a[j]-b[j]));max_bps[k]=max(max_bps[k],abs(bps[j]))
        row=dict(open_time_utc=utc(t).isoformat(),derived_ohlc=list(a),native_ohlc=list(b),
                 different_fields=[fields[j] for j in diff],signed_diff_bps=bps,max_abs_bps=max(abs(bps[j]) for j in diff))
        if len(first)<limit:first.append(row)
        worst.append(row);worst.sort(key=lambda v:(-v["max_abs_bps"],v["open_time_utc"]))
        if len(worst)>limit:worst.pop()
    return dict(checked=len(native.bars),exact_within_tolerance=len(native.bars)-n,
                mismatch_bars=n,field_mismatch_counts=counts,max_abs_price_difference=max_abs,
                max_abs_diff_bps=max_bps,mismatch_bars_by_month=months,
                first_mismatches=first,worst_mismatches=worst)

def breakout_trigger(five, setup, side, bars=12, lookback=3):
    """First strictly closed 5m breakout of preceding three fully closed bars.
    Returns the decision timestamp (next candle open is the candidate fill).
    This is a control, not an approved strategy.
    """
    require(side in (-1,1) and bars>0 and lookback>0, "invalid trigger")
    for k in range(1,bars+1):
        t=setup+k*STEP
        if t>=five.end: return None
        history=five.completed(t,lookback+1)
        close=history[-1][3];prior=history[:-1]
        if (side==1 and close>max(b[1] for b in prior)) or (side==-1 and close<min(b[2] for b in prior)):
            return t
    return None

@dataclass(frozen=True)
class Bracket:
    stop: float
    target: float

    @classmethod
    def relative(cls, reference, side, distance, reward_r):
        return cls(reference-side*distance,reference+side*distance*reward_r)

def path(five, entry_t, deadline, side, bracket):
    """Determine threshold order independently from costs.

    Stop wins same-candle ambiguity. If the open gaps through a threshold,
    the open precedes later extremes. A stop gap uses the adverse open,
    a target gap receives no favorable improvement. No fabricated intrabar
    ticks. Excursions include completed pre-exit bars and observed open /
    threshold at exit, not unknown extremes after an intrabar exit.
    """
    require(side in (-1,1) and five.step==STEP and entry_t<deadline<=five.end
            and (deadline-entry_t)%STEP==0,"invalid path interval")
    stop,target=bracket.stop,bracket.target
    ref=five.bar(entry_t)[0]
    require(all(math.isfinite(v) and v>0 for v in (stop,target,ref)),"nonpositive bracket")
    require(side*(ref-stop)>0 and side*(target-ref)>0,"entry outside bracket")
    hi=lo=ref
    for t in range(entry_t,deadline,STEP):
        o,h,l,c=five.bar(t)
        hi=max(hi,o);lo=min(lo,o)
        gap_stop=side*(o-stop)<=0
        gap_target=side*(o-target)>=0
        stop_hit=(l<=stop if side==1 else h>=stop)
        target_hit=(h>=target if side==1 else l<=target)
        ambiguous=False
        if gap_stop: status,raw="stop_gap",o
        elif gap_target: status,raw="target_gap",target
        elif stop_hit:
            status,raw="stop",stop
            ambiguous=target_hit
        elif target_hit:status,raw="target",target
        else:
            hi=max(hi,h);lo=min(lo,l)
            continue
        hi=max(hi,raw);lo=min(lo,raw)
        return dict(status=status,exit_bar_open=t,exit_observed_by=t+STEP,raw_exit=raw,
                    ambiguous=ambiguous,exit_timing="open" if gap_stop or gap_target else "within_bar_unknown",
                    mfe_price=max(0,hi-ref if side==1 else ref-lo),
                    mae_price=max(0,ref-lo if side==1 else hi-ref))
    return dict(status="right_censored",exit_bar_open=None,exit_observed_by=deadline,
                raw_exit=five.completed(deadline,1)[0][3],ambiguous=False,exit_timing="observation_mark_only",
                mfe_price=max(0,hi-ref if side==1 else ref-lo),
                mae_price=max(0,ref-lo if side==1 else hi-ref))

def price_ledger(ref, raw_exit, side, risk, costs):
    """Nominal planned R = reference entry to frozen stop (before costs).
    1 base unit, explicit fees both sides on executed price; adverse slip both sides.
    Censored marks use hypothetical liquidation cost solely for comparable diagnostics.
    """
    fee=costs["fee_bps"]/10000; slip=costs["slip_bps"]/10000
    require(0<=fee<1 and 0<=slip<1 and risk>0,"invalid friction/risk")
    fill=ref*(1+side*slip); exit_fill=raw_exit*(1-side*slip)
    fees=fee*(fill+exit_fill)
    gross=side*(raw_exit-ref)/risk
    slip_r=side*((fill-ref)+(raw_exit-exit_fill))/risk
    fee_r=fees/risk
    net=side*(exit_fill-fill)/risk-fee_r
    require(math.isclose(gross-slip_r-fee_r,net,rel_tol=1e-10,abs_tol=1e-10),"R ledger mismatch")
    return dict(entry_fill=fill,exit_fill_or_mark=exit_fill,gross_r=gross,
                slip_r=slip_r,fee_r=fee_r,net_r=net)

def evaluate(five, entry_t, deadline, side, bracket, scenarios):
    """Reusable absolute stop/target simulator. Plans must be decided from
    closed bars; a quoted next open outside the bracket is rejected as an
    idealized prefill guard. No actual order or guarantee of a fill.
    """
    ref=five.bar(entry_t)[0]
    stop,target=bracket.stop,bracket.target
    risk=side*(ref-stop)
    if not (all(math.isfinite(v) and v>0 for v in (stop,target,ref))
            and risk>0 and side*(target-ref)>0):
        return dict(status="invalid_bracket_at_open",entry_reference=ref,stop=stop,target=target)
    observed=path(five,entry_t,deadline,side,bracket)
    alt=target if observed["ambiguous"] else observed["raw_exit"]
    result=dict(**observed,entry_reference=ref,stop=stop,target=target,nominal_risk_price=risk,
                nominal_risk_pct=100*risk/ref,mfe_r=observed["mfe_price"]/risk,
                mae_r=observed["mae_price"]/risk,scenarios={})
    for name,cost in scenarios.items():
        fill=ref*(1+side*cost["slip_bps"]/10000)
        if side*(target-fill)<=0 or side*(fill-stop)<=0:
            result["scenarios"][name]={"status":"invalid_bracket_after_slip"}
            continue
        ledger=price_ledger(ref,observed["raw_exit"],side,risk,cost)
        ledger.update(status=observed["status"],
                      optimistic_if_ambiguous_net_r=price_ledger(ref,alt,side,risk,cost)["net_r"])
        result["scenarios"][name]=ledger
    return result
