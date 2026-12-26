"""Phase 19E.3.5B: replace the isolated hourly Trend Long trigger, not the classifier."""
from math import isfinite

VERSION = "phase19e35b_trend_long_channel_v1"
REFERENCE = "ema_reclaim"
MODE = "channel_break_24h"
MODES = (REFERENCE, MODE)


def route(trigger, ctx):
    """All context excludes trigger; trigger is one completed 1h candle.
    No direction/volatility lookahead, no fallback to EMA reclaim.
    """
    if ctx["regime"] != "trending" or ctx["qualified"] != 1:
        return dict(sleeve=None, reason="V21_TREND_LONG_CONTEXT_REJECTED")
    p, hi, scale = trigger.close, ctx["range_high"], ctx["atr1h"]
    if not all(isfinite(x) and x > 0 for x in (p, hi, scale)):
        return dict(sleeve="trend_long", reason="INVALID_LEVELS")
    if p <= hi:
        return dict(sleeve=None, reason="V21_TREND_LONG_NO_CHANNEL_BREAK")
    risk = max(p - (hi - .5 * scale), .75 * scale)
    stop = p - risk
    if risk > 3 * scale:
        return dict(sleeve="trend_long", reason="STOP_TOO_WIDE")
    levels = [p + risk * n for n in (1., 2., 3.)]
    if not all(isfinite(x) and x > 0 for x in (stop, *levels)) or not stop < p < levels[0] < levels[1] < levels[2]:
        return dict(sleeve="trend_long", reason="INVALID_LEVELS")
    return dict(sleeve="trend_long", side="long", entry=p, stop=stop,
                tp1=levels[0], tp2=levels[1], tp3=levels[2], reason="ENTRY_CANDIDATE")


def telemetry(mode, prior, trigger, ctx, plan):
    """Only for an isolated Trend Long research run; no feedback to classifier or plan."""
    return dict(version=VERSION, mode=mode, trigger_open=trigger.opened.isoformat(),
                previous_close=prior[-1].close, open=trigger.open, high=trigger.high,
                low=trigger.low, close=trigger.close, prior24_high=ctx["range_high"],
                prior_atr1h=ctx["atr1h"], prior_cutoff=trigger.opened.isoformat(),
                router_outcome=plan["reason"])
