"""Phase 19E.3.5B: replace the isolated hourly Trend Long trigger, not the classifier."""
from math import isfinite

VERSION = "phase19e35b_trend_long_channel_v1"
EMA_MODE = "ema_reclaim"
MODE = "channel_break_24h"
EXPANSION_MODE = "channel_break_24h_expansion"
REFERENCE = EXPANSION_MODE
CHANNEL_MODES = (MODE, EXPANSION_MODE)
MODES = (EMA_MODE, *CHANNEL_MODES)
GATE_VERSION = "phase19e35c_local_rms_expansion_v1"


def volatility_gate(vol, cutoff):
    """Completed local 24h RMS vs preceding disjoint 6d RMS, no additional data.
    Returns a reason and audit record; no changes to features or geometry.
    """
    def positive(key):
        value = vol.get(key) if isinstance(vol, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0:
            return value
        return None
    recent = positive("recent_hourly_rms_pct")
    slow = positive("prior6d_hourly_rms_pct")
    ratio = recent / slow if recent is not None and slow is not None else None
    if ratio is None or not isfinite(ratio) or ratio <= 0:
        ratio = None
        outcome, reason = "unavailable", "V21_TREND_LONG_VOLATILITY_UNAVAILABLE"
    elif ratio < 1.0:
        outcome, reason = "contracting", "V21_TREND_LONG_VOLATILITY_CONTRACTING"
    else:
        outcome, reason = "passed", None
    return reason, dict(version=GATE_VERSION, cutoff=cutoff.isoformat(),
                        recent_hourly_rms_pct=recent, prior6d_hourly_rms_pct=slow,
                        ratio=ratio, threshold=1.0, outcome=outcome)


def route(trigger, ctx, *, atr_floor=0.75):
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
    risk = max(p - (hi - .5 * scale), atr_floor * scale)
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
