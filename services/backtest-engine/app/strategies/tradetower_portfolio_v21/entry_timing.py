"""Phase 19E.3.1: causal five-minute trigger adapter, not a new classifier.
The hourly setup (native prior bars, route context, ATR and macro) is frozen.
Reuse the existing pure router for price geometry, then require a fresh
five-minute close crossing for momentum entries. No fitted parameters.
"""
from datetime import timedelta, timezone
from math import isclose, isfinite

from strategies.tradetower_portfolio_v2 import core as C

FIVE = timedelta(minutes=5)


def completed_pair(snapshot, symbol, t):
    """Latest two exact, adjacent, valid completed 5m candles; never future data."""
    rows = snapshot.timeframe_history.get(symbol, {}).get("5m", ())
    if len(rows) < 2:
        return None
    out = []
    for item, expected in zip(rows[-2:], (t-2*FIVE, t-FIVE)):
        if item.timestamp.tzinfo is None or item.timestamp.astimezone(timezone.utc) != expected:
            return None
        o,h,l,c = (float(item.open),float(item.high),float(item.low),float(item.close))
        if not all(isfinite(x) and x>0 for x in (o,h,l,c)) or h<max(o,c,l) or l>min(o,c,h):
            return None
        out.append(C.Bar(expected,o,h,l,c))
    if not isclose(out[-1].close,float(snapshot.closes.get(symbol,0)),rel_tol=1e-9,abs_tol=0):
        return None
    return out


def route(prior, previous, trigger, ctx):
    """Original 1h setup, original stop/TP rules, current 5m OHLC as trigger.
    The trend's prior-hour EMA test remains in C.route; also require a fresh
    crossing from the immediately preceding 5m close. Breakout similarly must
    newly cross the pre-trigger 12h channel + original ATR buffer.
    For ranges C.route's wick rejection and directional close on this 5m bar
    already constitute a fresh event. No new 15m or P&L-tuned gate.
    """
    plan = C.route(prior,trigger,ctx)
    if plan["reason"] != "ENTRY_CANDIDATE":
        return plan
    sleeve,side = plan["sleeve"],plan["side"]
    if sleeve.startswith("trend_"):
        # Prior EMA threshold: match the actual direction test in C.route.
        level = C.ema([x.close for x in prior],20)
    elif sleeve.startswith("breakout_"):
        lo,hi = C.bounds(prior[-12:])
        level = hi+.10*ctx["atr1h"] if side=="long" else lo-.10*ctx["atr1h"]
    else:
        return plan
    fresh = previous.close<=level<trigger.close if side=="long" else trigger.close<level<=previous.close
    if not fresh:
        return dict(sleeve=sleeve,reason="V21_5M_NO_FRESH_CROSS")
    return plan
