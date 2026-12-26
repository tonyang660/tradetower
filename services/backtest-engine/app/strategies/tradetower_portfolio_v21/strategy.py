"""Backtest-only adapter for the pure V2 decision core."""
from collections import Counter
from datetime import timezone
from math import isclose
from market_snapshot import MarketSnapshot
from strategies.base import StrategyMetadata,StrategyDecision,StrategyContext,risk_quantity
from strategies.tradetower_portfolio_v2 import core as C
from . import model as M
from . import entry_timing as T
from . import range_reversion as R
from . import range_retest as RR
from . import range_edge as RE
from . import trend_long as TL
from . import management as MG
from strategies.tradetower_portfolio_v2.settings import DEFAULTS

class TradeTowerPortfolioV21Strategy:
    metadata=StrategyMetadata(name=M.NAME,version=M.VERSION,family="regime_portfolio_research",
        description="V2.1 market-only Gaussian Markov regime filter; persistent exclusive allocator; opt-in range sleeve research variants. Research only.",
        required_timeframes=["5m","15m","1h","4h"],required_indicators=["EMA20/50 (4h)","EMA20 (1h)","ATR14","price efficiency","range boundaries"],
        tags=["phase19e","experimental","no_live","one_regime_one_sleeve"])
    def __init__(self,config=None):
        self.config={**DEFAULTS,"v2_compression_enabled":True,"v21_entry_timeframe":"1h","v21_range_mode":"legacy","v21_trend_long_mode":TL.REFERENCE,**(config or {})}
        if self.config["v2_sleeve"] not in C.MODES or type(self.config["v2_btc_alignment"]) is not bool:raise ValueError("invalid V2 config")
        if type(self.config["v2_compression_enabled"]) is not bool:raise ValueError("v2_compression_enabled_must_be_boolean")
        if self.config["v21_entry_timeframe"] not in ("1h","5m"):raise ValueError("invalid_v21_entry_timeframe")
        if self.config["v21_range_mode"] not in (*R.MODES,RR.MODE,RE.MODE):raise ValueError("invalid_v21_range_mode")
        if self.config["v21_range_mode"] in (R.MODE,RR.MODE,RE.MODE) and self.config["v21_entry_timeframe"]!="1h":raise ValueError("v21_sweep_reclaim_requires_hourly_entry")
        if self.config["v21_range_mode"] in (RR.MODE,RE.MODE) and self.config["v2_sleeve"]!="range_short":
            raise ValueError("v21_range_reconstruction_requires_isolated_range_short")
        if self.config["v21_trend_long_mode"] not in TL.MODES:raise ValueError("invalid_v21_trend_long_mode")
        if MG.active(self.config,"trend_long") and self.config["v21_trend_long_mode"] in TL.CHANNEL_MODES and self.config["v21_entry_timeframe"]!="1h":
            raise ValueError("v21_channel_break_requires_hourly_trend_long")
        if problems := MG.errors(self.config):
            raise ValueError("; ".join(problems))
        self.management=MG.resolve(self.config)
        self._range_retest=RR.Router() if self.config["v21_range_mode"]==RR.MODE else None
        self._timing_setups={};self._timing_counts=Counter()
        self._decision_timestamp=None;self._cycle_decisions={}
        self.model_sha=self.config.get("v2_model_sha256")
        self.allocator=M.Allocator(M.GaussianFilter(M.load_model(self.model_sha)))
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
        if self.config["v21_entry_timeframe"]=="1h":
            if self._range_retest is None:
                return self._evaluate_symbol(snapshot,symbol,context)
            t=snapshot.timestamp.astimezone(timezone.utc);symbol=str(symbol).upper()
            if t.minute or t.second or t.microsecond:
                return self._evaluate_symbol(snapshot,symbol,context)
            # Cache hourly decisions, including arm/expiry, for repeated consumers.
            if self._decision_timestamp!=t:
                self._cycle_decisions={};self._decision_timestamp=t
            if symbol not in self._cycle_decisions:
                reference=self._evaluate_symbol(snapshot,symbol,context)
                bar=C.window(self._rows(snapshot,symbol,"1h"),t,C.H,1) if symbol in self._range_retest.pending else None
                self._cycle_decisions[symbol]=self._range_retest.evaluate(reference,t,bar[-1] if bar else None)
            return self._cycle_decisions[symbol]
        # Idempotent per-symbol per-cycle evaluation; repeated consumers see the same result.
        t=snapshot.timestamp.astimezone(timezone.utc);symbol=str(symbol).upper()
        if self._decision_timestamp!=t:
            self._cycle_decisions={};self._decision_timestamp=t
        if symbol not in self._cycle_decisions:
            dec=self._evaluate_symbol(snapshot,symbol,context)
            self._cycle_decisions[symbol]=dec
            v=dec.debug["v2"];state=v.get("regime_model",{}).get("active_state")
            self._timing_counts[("hourly" if t.minute==0 else "off_hour",state or "none",v.get("sleeve") or "none",dec.reason,dec.action)]+=1
        return self._cycle_decisions[symbol]

    def entry_timing_diagnostics(self):
        return {"mode":"5m","one_proposal_per_symbol_hour":True,"classifier_clock":"1h",
                "rows":[dict(clock=k[0],active_state=k[1],sleeve=k[2],reason=k[3],action=k[4],observations=n)
                        for k,n in sorted(self._timing_counts.items())]}

    def _evaluate_symbol(self,snapshot:MarketSnapshot,symbol:str,context:StrategyContext|None=None):
        fast=self.config["v21_entry_timeframe"]=="5m"
        t=snapshot.timestamp.astimezone(timezone.utc);symbol=str(symbol).upper()
        def decision(reason,regime="unknown",macro="neutral",sleeve=None,debug=None,plan=None):
            enter=plan is not None;score=75.0 if enter else 0.0
            # Compatibility eligibility marker, NOT estimated probability or ranked confidence.
            sig=dict(v2_decision="enter" if enter else "skip",decision_side=plan["side"] if enter else None,
                score=score,confidence=None,regime=regime,selected_strategy=sleeve or "none",reason=reason,reason_tags=[reason],
                btc_macro_policy={"position_size_mult":1.0})
            data={"strategy_signal":sig,"v2":{"version":M.VERSION,"decision_time":t.isoformat(),"sleeve":sleeve,
                "regime":regime,"btc_context":macro,"btc_alignment_enabled":self.config["v2_btc_alignment"],"reason":reason,**(debug or {})}}
            if fast:
                data["v2"].setdefault("entry_timing",{"mode":"5m","hourly_anchor":t.replace(minute=0,second=0,microsecond=0).isoformat()})
            if enter:data["v2"]["plan"]=plan
            return StrategyDecision(symbol,"enter" if enter else "skip",plan["side"] if enter else None,score,None,regime,macro,sleeve or "none",reason,
                [reason,"V2_SLEEVE:"+sleeve] if sleeve else [reason],data)
        def finish(prior,trigger,ctx,macro,debug,state,record=None):
            if fast:
                # Freeze the context, but require exact adjacent completed 5m bars at this cycle.
                debug={**debug,"entry_timing":{"mode":"5m","hourly_anchor":record["anchor"].isoformat(),
                                               "setup_id":symbol+"|"+record["anchor"].isoformat()}}
                if record["used"]:return decision("V21_5M_SETUP_ALREADY_PROPOSED",ctx["regime"],macro,debug=debug)
                pair=T.completed_pair(snapshot,symbol,t)
                if pair is None:
                    # Fail closed for the remainder of this hour; never resurrect a stale setup.
                    self._timing_setups.pop(symbol,None)
                    return decision("V21_5M_TRIGGER_DATA_GAP",ctx["regime"],macro,debug=debug)
                previous,trigger=pair
                debug["entry_timing"].update(previous_open=previous.opened.isoformat(),
                    trigger_open=trigger.opened.isoformat(),trigger_close=t.isoformat())
                plan=T.route(prior,previous,trigger,ctx)
            elif state=="sideways" and self.config["v21_range_mode"] in (R.MODE,RR.MODE,RE.MODE):
                plan,range_debug=R.route(prior,trigger,ctx)
                debug={**debug,"range_research":range_debug}
                if self.config["v21_range_mode"]==RE.MODE:
                    plan,edge_debug=RE.extend(plan,range_debug)
                    if edge_debug is not None:debug["range_edge_research"]=edge_debug
            elif state=="trend_up" and MG.active(self.config,"trend_long") and self.config["v21_trend_long_mode"] in TL.CHANNEL_MODES:
                plan=TL.route(trigger,ctx,atr_floor=1.5 if self.management["trend_long"]=="atr_floor_1_5" else 0.75)
            else:
                plan=C.route(prior,trigger,ctx)
            if not fast and state=="trend_up" and MG.active(self.config,"trend_long"):
                debug={**debug,"trend_long_research":TL.telemetry(self.config["v21_trend_long_mode"],prior,trigger,ctx,plan)}
            sleeve=plan.get("sleeve")
            if plan["reason"]!="ENTRY_CANDIDATE":return decision(plan["reason"],ctx["regime"],macro,sleeve,debug)
            debug["proposed_sleeve"]=sleeve
            if self.config["v2_sleeve"] not in ("all",sleeve):return decision("V2_SLEEVE_DISABLED",ctx["regime"],macro,sleeve,debug)
            # Channel Long always retains its researched BTC alignment, even
            # when global alignment is off for the other portfolio sleeves.
            channel_long = sleeve=="trend_long" and self.config["v21_trend_long_mode"] in TL.CHANNEL_MODES
            if (self.config["v2_btc_alignment"] or channel_long) and symbol!="BTCUSDT" and not sleeve.startswith("range_") and macro!=("bullish" if plan["side"]=="long" else "bearish"):
                return decision("V2_BTC_ALIGNMENT_REJECTED",ctx["regime"],macro,sleeve,debug)
            if state=="trend_up" and sleeve=="trend_long" and self.config["v21_trend_long_mode"]==TL.EXPANSION_MODE:
                reason, gate=TL.volatility_gate(debug.get("volatility"),t)
                debug["trend_long_research"]["volatility_gate"]=gate
                if reason is not None:return decision(reason,ctx["regime"],macro,sleeve,debug)
            if state=="compression" and not self.config["v2_compression_enabled"]:
                debug["compression_ablation"]=True
                return decision("V21_COMPRESSION_DISABLED",ctx["regime"],macro,sleeve,debug)
            debug["management"]={"version":MG.VERSION,"sleeve":sleeve,"profile":self.management[sleeve]}
            if fast:record["used"]=True
            return decision("V2_ENTRY_CANDIDATE",ctx["regime"],macro,sleeve,debug,plan)

        if fast:
            if t.minute%5 or t.second or t.microsecond:return decision("V21_5M_INVALID_CLOCK")
            if t.minute:
                record=self._timing_setups.get(symbol)
                if (record is None or record["anchor"]!=t.replace(minute=0)
                        or not snapshot.warmup_ready.get(symbol,False)):
                    self._timing_setups.pop(symbol,None)
                    return decision("V21_5M_NO_ACTIVE_HOURLY_SETUP")
                return finish(record["prior"],None,record["ctx"],record["macro"],record["debug"],record["state"],record)
            # At an exact hour, invalidate previous setup before any hourly data/model checks.
            self._timing_setups.pop(symbol,None)
        elif t.minute or t.second or t.microsecond:return decision("V2_WAIT_FOR_HOURLY_CLOSE")
        if not snapshot.warmup_ready.get(symbol,False):
            self.allocator.reset(symbol);return decision("WARMUP_NOT_READY")
        prior_t=t-C.H
        raw=self._rows(snapshot,symbol,"1h")
        full=C.window(raw,t,C.H,73)
        htf=C.window(self._rows(snapshot,symbol,"4h"),prior_t,C.FOUR,72)
        btc=C.window(self._rows(snapshot,"BTCUSDT","4h"),prior_t,C.FOUR,72)
        if full is None or htf is None or btc is None:self.allocator.reset(symbol);return decision("V2_HISTORY_GAP_OR_WARMUP")
        if not isclose(full[-1].close,float(snapshot.closes.get(symbol,0)),rel_tol=1e-9,abs_tol=0):self.allocator.reset(symbol);return decision("V2_HOURLY_5M_CLOSE_MISMATCH")
        # Native 4h closes must reconcile with available hourly closes at their shared timestamps.
        hc={r.opened+C.H:r.close for r in full}
        for b in htf:
            ct=b.opened+C.FOUR
            if ct in hc and not isclose(hc[ct],b.close,rel_tol=1e-9,abs_tol=0):
                self.allocator.reset(symbol);return decision("V2_4H_HOURLY_CLOSE_MISMATCH")
        ctx=C.classify(full[:-1],C.trend_context(htf));macro_ctx=C.trend_context(btc)
        macro={1:"bullish",-1:"bearish",0:"neutral"}[macro_ctx["direction"]]
        vol=C.volatility_context(C.window(raw,t,C.H,169))
        btc1=C.window(self._rows(snapshot,"BTCUSDT","1h"),t,C.H,73)
        corr=C.correlation(full,btc1)
        debug=dict(context=ctx,btc_ema_direction=macro_ctx["direction"],btc_return_correlation72h=corr,volatility=vol)
        btc_prior=C.window(self._rows(snapshot,"BTCUSDT","1h"),prior_t,C.H,72)
        if btc_prior is None:
            self.allocator.reset(symbol);return decision("V21_BTC_HISTORY_GAP",debug=debug)
        # Cross-clock checks also apply to BTC's market-only context.
        bc={r.opened+C.H:r.close for r in btc_prior}
        if any(b.opened+C.FOUR in bc and not isclose(bc[b.opened+C.FOUR],b.close,rel_tol=1e-9,abs_tol=0) for b in btc):
            self.allocator.reset(symbol);return decision("V21_BTC_CROSS_CLOCK_MISMATCH",debug=debug)
        x=M.extract(full[:-1],ctx,macro_ctx,btc_prior)
        if x is None:
            self.allocator.reset(symbol);return decision("V21_FEATURES_UNAVAILABLE",debug=debug)
        d=self.allocator.update(symbol,t,x)
        state=d["active_state"]
        debug.update(regime_model={**d,"model_sha256":self.model_sha,"structure_proxy":M.structure_state(ctx),
                     "features":dict(zip(M.FEATURES,x))}, observed_context=ctx)
        if state is None:return decision("V21_"+d["allocator_reason"],"unknown",macro,debug=debug)
        if state=="chop":return decision("V21_CHOP_NO_TRADE","chop",macro,debug=debug)
        routed=M.route_context(state,ctx)
        if routed is None:return decision("V21_STRUCTURE_CONFLICT","unknown",macro,debug=debug)
        ctx=routed;debug["context"]=ctx
        record=None
        if fast:
            record=dict(anchor=t,prior=full[:-1],ctx=ctx,macro=macro,debug=debug,state=state,used=False)
            self._timing_setups[symbol]=record
        return finish(full[:-1],full[-1],ctx,macro,debug,state,record)
    def build_entry_plan(self,snapshot,decision,equity,risk_per_trade_pct):
        if decision.action!="enter":return None
        p=decision.debug["v2"]["plan"]
        qty=risk_quantity(p["entry"],p["stop"],equity,risk_per_trade_pct)
        if qty<=0:return None
        # Exact float OHLC-based levels; avoid old 2-decimal smart_round collapse on small assets.
        return dict(symbol=decision.symbol,side=p["side"],entry=p["entry"],stop=p["stop"],tp1=p["tp1"],tp2=p["tp2"],tp3=p["tp3"],qty=qty,
            regime=decision.regime,score=decision.score,confidence=0.0,reason_tags=decision.reason_tags,debug=decision.debug)
