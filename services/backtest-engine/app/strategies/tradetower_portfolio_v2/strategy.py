"""Backtest-only adapter for the pure V2 decision core."""
from datetime import timezone
from math import isclose
from market_snapshot import MarketSnapshot
from strategies.base import StrategyMetadata,StrategyDecision,StrategyContext,risk_quantity
from . import core as C
from .settings import DEFAULTS

class TradeTowerPortfolioV2Strategy:
    metadata=StrategyMetadata(name=C.NAME,version=C.VERSION,family="regime_portfolio_research",
        description="Six mutually exclusive 1h sleeves; prior 4h EMA context; optional BTC alignment. Research only.",
        required_timeframes=["5m","15m","1h","4h"],required_indicators=["EMA20/50 (4h)","EMA20 (1h)","ATR14","price efficiency","range boundaries"],
        tags=["phase19e","experimental","no_live","one_regime_one_sleeve"])
    def __init__(self,config=None):
        self.config={**DEFAULTS,**(config or {})}
        if self.config["v2_sleeve"] not in C.MODES or type(self.config["v2_btc_alignment"]) is not bool:raise ValueError("invalid V2 config")
        self._cache_timestamp=None;self._rows_cache={}
    def _rows(self,snapshot,symbol,tf):
        if snapshot.timestamp!=self._cache_timestamp:
            self._rows_cache={};self._cache_timestamp=snapshot.timestamp
        key=(symbol,tf)
        if key not in self._rows_cache:
            x=snapshot.timeframe_history.get(symbol,{}).get(tf,[])
            self._rows_cache[key]=[C.Bar(b.timestamp.astimezone(timezone.utc),float(b.open),float(b.high),float(b.low),float(b.close)) for b in x if b.timestamp.tzinfo is not None]
        return self._rows_cache[key]
    def evaluate_symbol(self,snapshot:MarketSnapshot,symbol:str,context:StrategyContext|None=None):
        t=snapshot.timestamp.astimezone(timezone.utc);symbol=str(symbol).upper()
        def decision(reason,regime="unknown",macro="neutral",sleeve=None,debug=None,plan=None):
            enter=plan is not None;score=75.0 if enter else 0.0
            # Compatibility eligibility marker, NOT estimated probability or ranked confidence.
            sig=dict(v2_decision="enter" if enter else "skip",decision_side=plan["side"] if enter else None,
                score=score,confidence=None,regime=regime,selected_strategy=sleeve or "none",reason=reason,reason_tags=[reason],
                btc_macro_policy={"position_size_mult":1.0})
            data={"strategy_signal":sig,"v2":{"version":C.VERSION,"decision_time":t.isoformat(),"sleeve":sleeve,
                "regime":regime,"btc_context":macro,"btc_alignment_enabled":self.config["v2_btc_alignment"],"reason":reason,**(debug or {})}}
            if enter:data["v2"]["plan"]=plan
            return StrategyDecision(symbol,"enter" if enter else "skip",plan["side"] if enter else None,score,None,regime,macro,sleeve or "none",reason,
                [reason,"V2_SLEEVE:"+sleeve] if sleeve else [reason],data)
        if t.minute or t.second or t.microsecond:return decision("V2_WAIT_FOR_HOURLY_CLOSE")
        if not snapshot.warmup_ready.get(symbol,False):return decision("WARMUP_NOT_READY")
        prior_t=t-C.H
        raw=self._rows(snapshot,symbol,"1h")
        full=C.window(raw,t,C.H,73)
        htf=C.window(self._rows(snapshot,symbol,"4h"),prior_t,C.FOUR,72)
        btc=C.window(self._rows(snapshot,"BTCUSDT","4h"),prior_t,C.FOUR,72)
        if full is None or htf is None or btc is None:return decision("V2_HISTORY_GAP_OR_WARMUP")
        if not isclose(full[-1].close,float(snapshot.closes.get(symbol,0)),rel_tol=1e-9,abs_tol=0):return decision("V2_HOURLY_5M_CLOSE_MISMATCH")
        # Native 4h closes must reconcile with available hourly closes at their shared timestamps.
        hc={r.opened+C.H:r.close for r in full}
        for b in htf:
            ct=b.opened+C.FOUR
            if ct in hc and not isclose(hc[ct],b.close,rel_tol=1e-9,abs_tol=0):
                return decision("V2_4H_HOURLY_CLOSE_MISMATCH")
        ctx=C.classify(full[:-1],C.trend_context(htf));macro_ctx=C.trend_context(btc)
        macro={1:"bullish",-1:"bearish",0:"neutral"}[macro_ctx["direction"]]
        vol=C.volatility_context(C.window(raw,t,C.H,169))
        btc1=C.window(self._rows(snapshot,"BTCUSDT","1h"),t,C.H,73)
        corr=C.correlation(full,btc1)
        debug=dict(context=ctx,btc_ema_direction=macro_ctx["direction"],btc_return_correlation72h=corr,volatility=vol)
        plan=C.route(full[:-1],full[-1],ctx);sleeve=plan.get("sleeve")
        if plan["reason"]!="ENTRY_CANDIDATE":return decision(plan["reason"],ctx["regime"],macro,sleeve,debug)
        debug["proposed_sleeve"]=sleeve
        if self.config["v2_sleeve"] not in ("all",sleeve):return decision("V2_SLEEVE_DISABLED",ctx["regime"],macro,sleeve,debug)
        if self.config["v2_btc_alignment"] and symbol!="BTCUSDT" and not sleeve.startswith("range_") and macro!=("bullish" if plan["side"]=="long" else "bearish"):
            return decision("V2_BTC_ALIGNMENT_REJECTED",ctx["regime"],macro,sleeve,debug)
        return decision("V2_ENTRY_CANDIDATE",ctx["regime"],macro,sleeve,debug,plan)
    def build_entry_plan(self,snapshot,decision,equity,risk_per_trade_pct):
        if decision.action!="enter":return None
        p=decision.debug["v2"]["plan"]
        qty=risk_quantity(p["entry"],p["stop"],equity,risk_per_trade_pct)
        if qty<=0:return None
        # Exact float OHLC-based levels; avoid old 2-decimal smart_round collapse on small assets.
        return dict(symbol=decision.symbol,side=p["side"],entry=p["entry"],stop=p["stop"],tp1=p["tp1"],tp2=p["tp2"],tp3=p["tp3"],qty=qty,
            regime=decision.regime,score=decision.score,confidence=0.0,reason_tags=decision.reason_tags,debug=decision.debug)
