"""Phase19E initial hypotheses. Pure completed-bar features and exclusive router.
No production dependencies, no future candles, no parameter search. Research only.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite, log, sqrt, fsum
from statistics import fmean

NAME="tradetower_portfolio_v2"
VERSION="0.1.0"
SLEEVES=("trend_long","trend_short","range_long","range_short","breakout_long","breakout_short")
MODES=("all","none",*SLEEVES)
H=timedelta(hours=1)
FOUR=timedelta(hours=4)
@dataclass(frozen=True)
class Bar:
    opened: datetime
    open: float
    high: float
    low: float
    close: float

def window(rows, cutoff, duration, count):
    """Exactly latest completed contiguous bars; fail closed for holes/staleness."""
    actual=[r for r in rows if r.opened+duration<=cutoff][-count:]
    expected=cutoff.replace(minute=0,second=0,microsecond=0)
    if duration==FOUR:expected=expected.replace(hour=expected.hour//4*4)
    if len(actual)!=count or actual[-1].opened+duration!=expected:
        return None
    first=expected-count*duration
    for i,r in enumerate(actual):
        o,h,l,c=r.open,r.high,r.low,r.close
        if r.opened!=first+i*duration or not all(isfinite(v) and v>0 for v in (o,h,l,c)) or h<max(o,c,l) or l>min(o,c,h):
            return None
    return actual

def ema(values,n):
    a=2/(n+1);value=fmean(values[:n])
    for x in values[n:]:value+=a*(x-value)
    return value

def tr(rows):
    return [max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)) for a,b in zip(rows,rows[1:])]

def atr(rows,n=14):return fmean(tr(rows)[-n:])

def efficiency(values):
    total=fsum(abs(b-a) for a,b in zip(values,values[1:]))
    return abs(values[-1]-values[0])/total if total>0 else 0.

def trend_context(rows):
    """Use 72 native 4h bars; last 12 increments for direction efficiency."""
    c=[b.close for b in rows];fast,slow=ema(c,20),ema(c,50);scale=atr(rows)
    slope=fast-ema(c[:-3],20)
    d=1 if fast>slow and slope>0 and c[-1]>fast else -1 if fast<slow and slope<0 and c[-1]<fast else 0
    e=efficiency(c[-13:])
    qualified=d if scale>0 and abs(fast-slow)>=.25*scale and e>=.30 else 0
    return dict(direction=d,qualified=qualified,ema20=fast,ema50=slow,slope=slope,atr4h=scale,efficiency4h=e)

def bounds(rows):return min(x.low for x in rows),max(x.high for x in rows)

def touches(rows,lo,hi):
    """Count separate lower/upper visits, rearmed only on crossing midpoint."""
    width=hi-lo;mid=(hi+lo)/2;lower=upper=0;la=ua=True
    for b in rows:
        if b.close>=mid:la=True
        if b.close<=mid:ua=True
        if la and b.low<=lo+.15*width:lower+=1;la=False
        if ua and b.high>=hi-.15*width:upper+=1;ua=False
    return lower,upper

def classify(prior,context):
    """Prior 1h bars only (excludes the trigger). Priority: transition, trend, range, chop."""
    c=[b.close for b in prior];scale=atr(prior);lo,hi=bounds(prior[-24:])
    er=efficiency(c[-25:]);lower,upper=touches(prior[-24:],lo,hi)
    rr=tr(prior);slow=fmean(rr[-48:-12]);ratio=fmean(rr[-12:])/slow if slow>0 else None
    move=c[-1]-c[-7];short_eff=efficiency(c[-7:])
    # Directional reversal requires a material opposite impulse against the established EMA direction.
    reversal=context["direction"]!=0 and move*context["direction"]<0 and abs(move)>=scale and short_eff>=.40
    compression=ratio is not None and ratio<=.75
    if scale<=0 or hi<=lo:regime,sub="chop","flat"
    elif compression:regime,sub="transition","compression"
    elif reversal:regime,sub="transition","reversal"
    elif context["qualified"]:regime,sub="trending","up" if context["qualified"]>0 else "down"
    elif er<=.30 and 2*scale<=hi-lo<=10*scale and lower>=2 and upper>=2:
        regime,sub="sideways","confirmed_range"
    else:regime,sub="chop","unresolved"
    return dict(regime=regime,subregime=sub,atr1h=scale,range_low=lo,range_high=hi,range_er=er,lower_touches=lower,upper_touches=upper,
                compression_ratio=ratio,reversal_direction=-context["direction"] if reversal else 0,**context)

def volatility_context(rows):
    # Same disjoint 24h / prior6d hourly log-return RMS blend as D.
    if rows is None or len(rows)<169:return None
    c=[100*log(b.close) for b in rows[-169:]]
    increments=[b-a for a,b in zip(c,c[1:])]
    recent=max(1e-8,sqrt(fmean(x*x for x in increments[-24:])))
    slow=max(1e-8,sqrt(fmean(x*x for x in increments[:-24])))
    return dict(recent_hourly_rms_pct=recent,prior6d_hourly_rms_pct=slow,blend_hourly_rms_pct=sqrt(recent*slow))
def correlation(a,b):
    if a is None or b is None or len(a)!=len(b) or any(x.opened!=y.opened for x,y in zip(a,b)):return None
    ar=[log(y.close/x.close) for x,y in zip(a,a[1:])];br=[log(y.close/x.close) for x,y in zip(b,b[1:])]
    am,bm=fmean(ar),fmean(br);ac=[x-am for x in ar];bc=[x-bm for x in br]
    den=sqrt(fsum(x*x for x in ac)*fsum(x*x for x in bc))
    return max(-1.,min(1.,fsum(x*y for x,y in zip(ac,bc))/den)) if den>0 else None

def route(prior,trigger,ctx):
    """Single sleeve, no fallback. Return side, stop and three ordered targets or explicit skip."""
    mode=ctx["regime"];p=trigger.close;scale=ctx["atr1h"];lo,hi=ctx["range_low"],ctx["range_high"]
    sleeve=None;d=0;stop=None;targets=None
    if mode=="trending":
        direction=ctx["qualified"];cl=[b.close for b in prior]
        prev,now=ema(cl,20),ema(cl[1:]+[p],20)
        if direction==1 and cl[-1]<=prev and p>now and p>trigger.open:
            sleeve,d="trend_long",1
        elif direction==-1 and cl[-1]>=prev and p<now and p<trigger.open:
            sleeve,d="trend_short",-1
        if sleeve:
            a=prior[-2:]+[trigger]
            stop=min(b.low for b in a)-.25*scale if d==1 else max(b.high for b in a)+.25*scale
    elif mode=="sideways":
        width=hi-lo
        # Reject/return from outer 15% into inner range; never buy a close below support.
        if trigger.low<=lo+.15*width and lo+.15*width<p<=lo+.35*width and p>trigger.open:
            sleeve,d,stop="range_long",1,min(lo,trigger.low)-.25*scale
        if trigger.high>=hi-.15*width and hi-.35*width<=p<hi-.15*width and p<trigger.open:
            sleeve,d,stop="range_short",-1,max(hi,trigger.high)+.25*scale
        if sleeve:
            mid=(lo+hi)/2;far=hi if d==1 else lo
            targets=[mid,(mid+far)/2,mid+.8*(far-mid)]
    elif mode=="transition":
        # Pre-trigger channel; confirmed close outside, not wick; reversal only opposite former direction.
        lo12,hi12=bounds(prior[-12:])
        allowed=ctx["reversal_direction"] if ctx["subregime"]=="reversal" else 0
        if allowed in (0,1) and p>hi12+.10*scale and p>trigger.open:
            sleeve,d,stop="breakout_long",1,hi12-.50*scale
        elif allowed in (0,-1) and p<lo12-.10*scale and p<trigger.open:
            sleeve,d,stop="breakout_short",-1,lo12+.50*scale
    if not sleeve:return dict(sleeve=None,reason="CHOP_NO_TRADE" if mode=="chop" else "NO_ENTRY_TRIGGER")
    # Do not invent a tighter stop than invalidation; add floor; reject stretched entries.
    risk=max(d*(p-stop),.75*scale)
    stop=p-d*risk
    if risk>3*scale:return dict(sleeve=sleeve,reason="STOP_TOO_WIDE")
    if targets is None:targets=[p+d*risk*x for x in (1.,2.,3.)]
    if d*(targets[0]-p)<(1-1e-9)*risk:
        return dict(sleeve=sleeve,reason="INSUFFICIENT_ROOM_TO_FIRST_TARGET")
    if not all(isfinite(x) and x>0 for x in [p,stop,*targets]) or not (d*(p-stop)>0 and d*(targets[0]-p)>0 and d*(targets[1]-targets[0])>0 and d*(targets[2]-targets[1])>0):
        return dict(sleeve=sleeve,reason="INVALID_LEVELS")
    return dict(sleeve=sleeve,side="long" if d==1 else "short",entry=p,stop=stop,tp1=targets[0],tp2=targets[1],tp3=targets[2],reason="ENTRY_CANDIDATE")
