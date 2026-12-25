"""Phase 19E.3.2: hourly failed-auction mean reversion, research only.

Do not change model.py or core.py: those define the fitted classifier contract.
Inputs are the SAME completed 72 prior hourly bars and single trigger bar as
the legacy entry. No additional 5m confirmation, no future prices or P&L.
"""
from math import isfinite
from strategies.tradetower_portfolio_v2 import core as C

MODE = "sweep_reclaim"
MODES = ("legacy", MODE)
VERSION = "phase19e32_failed_auction_v1"
TARGET_FRACTIONS = (2/3, 5/6, 1.0)


def route(prior, trigger, ctx):
    """Return (plan, diagnostic); no fallback to the legacy range sleeve.

    Only a routed sideways state may call this function. Range geometry is
    frozen from the same 24 pre-trigger hourly bars used by the classifier.
    Demand auction around the center in each half of that window; then a
    single completed hourly failed breach and a close in the reclaimed outer
    quartile. Target the center, not the entire trip across the range.
    """
    d = dict(mode=MODE, version=VERSION, trigger_open=trigger.opened.isoformat(),
             trigger_close=(trigger.opened+C.H).isoformat(),
             trigger_ohlc=dict(open=trigger.open, high=trigger.high, low=trigger.low, close=trigger.close))

    def skip(reason, sleeve=None):
        return dict(sleeve=sleeve, reason=reason), d

    if ctx.get("regime") != "sideways" or len(prior)<24:
        return skip("V21_RANGE_INVALID_CONTEXT")
    window=prior[-24:]
    # Explicitly protect the single-bar research interface from stale/future data.
    if any(b.opened != trigger.opened-(24-i)*C.H for i,b in enumerate(window)):
        return skip("V21_RANGE_HISTORY_GAP")
    a=ctx.get("atr1h",0.0)
    lo,hi=C.bounds(window); width=hi-lo; mid=(lo+hi)/2
    d.update(range_start=window[0].opened.isoformat(), range_end=trigger.opened.isoformat(),
             support=lo,resistance=hi,midpoint=mid,atr1h=a)
    if not all(isfinite(x) and x>0 for x in (lo,hi,a,mid)) or width<=0 or not 2*a<=width<=10*a:
        return skip("V21_RANGE_INVALID_GEOMETRY")
    # Use exactly the same boundaries as the state classifier; don't silently
    # substitute or shift levels on the trigger bar.
    if lo!=ctx.get("range_low") or hi!=ctx.get("range_high"):
        return skip("V21_RANGE_BOUNDARY_MISMATCH")
    d["width_atr"]=width/a
    p=trigger.close
    if not all(isfinite(x) and x>0 for x in (trigger.open,trigger.high,trigger.low,p)) or trigger.high<max(trigger.open,p,trigger.low) or trigger.low>min(trigger.open,p,trigger.high):
        return skip("V21_RANGE_INVALID_TRIGGER")
    balance=lambda bars: min(b.close for b in bars)<mid<max(b.close for b in bars)
    d["first_half_two_sided"]=balance(window[:12]);d["second_half_two_sided"]=balance(window[12:])
    lower=trigger.low<lo;upper=trigger.high>hi
    d.update(lower_sweep=lower,upper_sweep=upper,close_location=(p-lo)/width)
    if not (d["first_half_two_sided"] and d["second_half_two_sided"]):
        return skip("V21_RANGE_UNBALANCED")
    if lower and upper:
        # Cannot infer which excursion came first from one OHLC candle.
        return skip("V21_RANGE_DOUBLE_SWEEP")
    sleeve="range_long" if lower else "range_short" if upper else None
    if sleeve is None:
        return skip("V21_RANGE_NO_BOUNDARY_SWEEP")
    direction=1 if lower else -1
    # A touch alone is not a failure of a breakout. Require an inside close
    # on the same candle, with the mean still meaningfully ahead.
    if not (lo<p<=lo+.25*width if lower else hi-.25*width<=p<hi):
        return skip("V21_RANGE_NO_QUARTILE_RECLAIM",sleeve)
    structural_stop=(trigger.low-.25*a) if lower else (trigger.high+.25*a)
    risk=max(direction*(p-structural_stop),.75*a)
    stop=p-direction*risk
    d.update(structural_stop=structural_stop,risk_atr=risk/a,
             planned_stop=stop,center_distance_atr=direction*(mid-p)/a)
    if risk>3*a:
        return skip("STOP_TOO_WIDE",sleeve)
    targets=[p+(mid-p)*f for f in TARGET_FRACTIONS]
    targets[-1]=mid
    d.update(target_fractions=list(TARGET_FRACTIONS),planned_targets=targets,
             tp1_r=direction*(targets[0]-p)/risk,
             midpoint_r=direction*(mid-p)/risk,
             full_target_gross_r=sum(w*direction*(q-p)/risk for w,q in zip((.50,.30,.20),targets)))
    if direction*(targets[0]-p)<(1-1e-9)*risk:
        return skip("INSUFFICIENT_ROOM_TO_FIRST_TARGET",sleeve)
    if not all(isfinite(q) and q>0 for q in (p,stop,*targets)) or not (
        direction*(p-stop)>0 and direction*(targets[0]-p)>0
        and direction*(targets[1]-targets[0])>0 and direction*(targets[2]-targets[1])>0):
        return skip("INVALID_LEVELS",sleeve)
    return dict(sleeve=sleeve,side="long" if lower else "short",entry=p,stop=stop,
                tp1=targets[0],tp2=targets[1],tp3=targets[2],reason="ENTRY_CANDIDATE"),d
