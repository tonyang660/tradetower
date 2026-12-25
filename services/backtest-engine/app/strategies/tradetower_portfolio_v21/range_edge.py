"""Phase 19E.3.5C: expand the reference short sleeve to no-sweep upper-edge
bearish rejection. This is a distinct research hypothesis, not a revised
retest threshold. Keep every E3.2 reference entry and only consider the
reference router's balanced, valid NO_BOUNDARY_SWEEP observations.
"""
from math import isfinite
from . import range_reversion as R

MODE = "sweep_or_edge_short"
VERSION = "phase19e35_range_short_edge_v1"
NO_SWEEP = "V21_RANGE_NO_BOUNDARY_SWEEP"


def extend(plan, q):
    """Return (route, telemetry). q is the unchanged reference R.route data."""
    if plan.get("reason") != NO_SWEEP:
        return plan, None
    # All pre-trigger context/geometry/balance checks have already passed R.route.
    hi,lo,mid,a=q["resistance"],q["support"],q["midpoint"],q["atr1h"]
    b=q["trigger_ohlc"];entry=b["close"]
    # Do not emit research metadata for the rest of the range. They were not
    # considered this subtype's setup; reference telemetry stays available.
    if not hi-.25*(hi-lo) <= entry < hi:
        return plan,None
    d=dict(mode=MODE,version=VERSION,reference_reason=NO_SWEEP,
           subtype="upper_edge_no_sweep",outcome="non_bearish_close")
    def skip(reason):
        d["outcome"]=reason
        return dict(sleeve="range_short",reason="V21_EDGE_"+reason.upper()),d
    if entry>=b["open"]:
        return skip("non_bearish_close")
    structural=hi+.25*a
    risk=max(structural-entry,.75*a)
    stop=entry+risk
    targets=[entry+(mid-entry)*f for f in R.TARGET_FRACTIONS]
    targets[-1]=mid
    d.update(structural_stop=structural,risk_atr=risk/a,tp1_r=(entry-targets[0])/risk)
    if risk>3*a:
        return skip("stop_too_wide")
    if entry-targets[0]<(1-1e-9)*risk:
        return skip("insufficient_room_to_tp1")
    if not (all(isfinite(x) and x>0 for x in (entry,stop,*targets)) and stop>entry>targets[0]>targets[1]>targets[2]):
        return skip("invalid_levels")
    d["outcome"]="proposed"
    return dict(sleeve="range_short",side="short",entry=entry,stop=stop,
                tp1=targets[0],tp2=targets[1],tp3=targets[2],reason="ENTRY_CANDIDATE"),d
