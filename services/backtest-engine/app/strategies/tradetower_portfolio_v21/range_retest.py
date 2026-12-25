"""Phase 19E.3.5: isolated one-hour range-short retest, research only.

Every eligible E3.2 reference short proposal arms a setup, irrespective of
account state. Resolve it once on the immediately following completed hour.
No five-minute confirmation, lookahead, live use, or model/core edits.
"""
from dataclasses import replace
from datetime import datetime
from math import isfinite

from strategies.tradetower_portfolio_v2 import core as C
from . import range_reversion as R

MODE = "sweep_retest_short"
VERSION = "phase19e35_range_short_retest_v1"


def seed_from_reference(decision, timestamp):
    """Only an actual reference-router proposal can initiate the experiment."""
    if decision.action != "enter":
        return None
    v = decision.debug["v2"]
    if v.get("sleeve") != "range_short" or v.get("regime") != "sideways":
        raise ValueError("retest_mode_requires_isolated_range_short")
    q, p = v["range_research"], v["plan"]
    return dict(setup_id=decision.symbol+"|"+timestamp.isoformat(),
                signal_time=timestamp.isoformat(), expiry=(timestamp+C.H).isoformat(),
                plan=dict(p), range_research=dict(q),
                context=dict(range_low=v["context"]["range_low"], range_high=v["context"]["range_high"]),
                model_sha256=v["regime_model"]["model_sha256"],
                active_state=v["regime_model"]["active_state"],
                feature_cutoff=v["regime_model"]["feature_cutoff"])


def resolve(seed, timestamp, trigger, context_ok):
    """Deterministic single-bar test. Seed boundaries, ATR and stop are frozen.
    No order is proposed until the retest candle has closed.
    """
    d = dict(setup_id=seed["setup_id"], seed=seed, resolution_time=timestamp.isoformat())
    def finish(outcome):
        return {**d, "outcome": outcome}
    if timestamp != datetime.fromisoformat(seed["expiry"]):
        return finish("clock_gap")
    if not context_ok:
        return finish("context_invalid")
    if (trigger is None or trigger.opened+C.H != timestamp or
            not all(isfinite(x) and x>0 for x in (trigger.open,trigger.high,trigger.low,trigger.close)) or
            trigger.high<max(trigger.open,trigger.low,trigger.close) or
            trigger.low>min(trigger.open,trigger.high,trigger.close)):
        return finish("data_gap")
    d["retest_ohlc"] = dict(open=trigger.open, high=trigger.high, low=trigger.low, close=trigger.close)
    d["retest_open"] = trigger.opened.isoformat()
    q, p = seed["range_research"], seed["plan"]
    hi,lo,mid,a = q["resistance"],q["support"],q["midpoint"],q["atr1h"]
    entry, stop = trigger.close,p["stop"]
    # A second sweep beyond the seed high negates the initial rejection.
    # If the range mean has already traded through, do not chase the old thesis.
    # Check both against the whole completed bar, regardless of intrabar ordering.
    if trigger.high >= q["trigger_ohlc"]["high"]:
        return finish("seed_high_invalidated")
    if trigger.low <= mid:
        return finish("midpoint_already_touched")
    if not (trigger.high >= hi and hi-.25*(hi-lo) <= entry < hi and entry < trigger.open):
        return finish("no_retest_rejection")
    risk = stop-entry
    targets = [entry+(mid-entry)*f for f in R.TARGET_FRACTIONS]
    targets[-1] = mid
    d.update(risk_atr=risk/a, tp1_r=(entry-targets[0])/risk if risk>0 else None)
    if not .75*a <= risk <= 3*a:
        return finish("risk_outside_frozen_atr_bounds")
    if entry-targets[0] < (1-1e-9)*risk:
        return finish("insufficient_room_to_tp1")
    if not (all(isfinite(x) and x>0 for x in (stop,entry,*targets)) and stop>entry>targets[0]>targets[1]>targets[2]):
        return finish("invalid_levels")
    d["plan"] = dict(sleeve="range_short",side="short",entry=entry,stop=stop,
                     tp1=targets[0],tp2=targets[1],tp3=targets[2],reason="ENTRY_CANDIDATE")
    return finish("proposed")


class Router:
    """One pending seed per symbol; the caller caches decisions per exact hour."""
    def __init__(self):
        self.pending = {}

    def evaluate(self, base, timestamp, trigger):
        symbol = base.symbol
        previous = self.pending.pop(symbol,None)
        v = base.debug["v2"]
        context_ok = (v.get("regime_model",{}).get("active_state")=="sideways" and
                      v.get("regime")=="sideways" and v.get("context",{}).get("subregime")=="confirmed_range" and
                      not v.get("regime_model",{}).get("reset",False))
        resolution = resolve(previous,timestamp,trigger,context_ok) if previous else None
        seed = seed_from_reference(base,timestamp)
        if seed is not None:
            # A new reference candidate may coincide with a previous seed's resolution.
            # Record both independently, never emit more than one actual proposal.
            self.pending[symbol] = seed
        if seed is None and resolution is None:
            return base
        plan = resolution.get("plan") if resolution else None
        reason = "V2_ENTRY_CANDIDATE" if plan else (
            "V21_RETEST_"+resolution["outcome"].upper() if resolution else "V21_RETEST_ARMED")
        tags = [reason,"V2_SLEEVE:range_short"]
        v = dict(v)
        v.pop("plan",None)
        v.pop("proposed_sleeve",None)
        # The current-hour reference router's range metadata is NOT the accepted
        # retest geometry. Preserve it under an explicitly separate field.
        reference_range = v.pop("range_research",None)
        v.update(sleeve="range_short",reason=reason,
            range_retest=dict(mode=MODE,version=VERSION,reference_action=base.action,
                reference_reason=base.reason,reference_range_research=reference_range,
                new_setup=seed,resolution=resolution))
        if plan:
            v.update(plan=plan,proposed_sleeve="range_short")
        sig = dict(base.debug["strategy_signal"],v2_decision="enter" if plan else "skip",
                   decision_side="short" if plan else None,score=75.0 if plan else 0.0,
                   selected_strategy="range_short",reason=reason,reason_tags=[reason])
        return replace(base,action="enter" if plan else "skip",side="short" if plan else None,
                       score=75.0 if plan else 0.0,confidence=None,selected_strategy="range_short",
                       reason=reason,reason_tags=tags,debug={**base.debug,"strategy_signal":sig,"v2":v})
