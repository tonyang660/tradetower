"""V2-only run config contract. V1 and other models unchanged."""
from .core import NAME,VERSION,MODES
KEYS=("v2_sleeve","v2_btc_alignment")
DEFAULTS={"v2_sleeve":"all","v2_btc_alignment":False}
# Fixed reference exit/entry experiment: keep protective orders & guardian/risk, no legacy strategy-specific exits.
FIXED={"protective_orders_enabled":True,"partial_tp_enabled":True,"tp1_close_pct":50.0,"tp2_close_pct":30.0,"tp3_close_pct":20.0,
       "entry_order_preference":"limit","entry_market_fallback_enabled":False,"entry_limit_max_wait_attempts":15,
       "sl2_enabled":False,"adaptive_stop_enabled":False,"adaptive_stop_after_tp1_enabled":False,"adaptive_stop_after_tp2_enabled":False,
       "regime_change_exit_enabled":False,"volatility_spike_exit_enabled":False,"near_tp_reversal_enabled":False,
       "research_experiment_enabled":False}
def normalize_v2_payload(payload):
    if payload.get("strategy_name") not in (NAME,"tradetower_portfolio_v21"):return payload
    return {**DEFAULTS,**({"v2_compression_enabled":True,"v21_entry_timeframe":"1h","v21_range_mode":"legacy","v21_trend_management":"fixed","v21_trend_long_mode":"ema_reclaim"} if payload.get("strategy_name")=="tradetower_portfolio_v21" else {}),**payload,**FIXED,**({"strategy_version":"0.2.0"} if payload.get("strategy_name")=="tradetower_portfolio_v21" and not payload.get("strategy_version") else {})}
def persisted_v2_fields(payload):
    if payload.get("strategy_name")=="tradetower_portfolio_v21":
        return {**{k:payload[k] for k in KEYS},"v2_model_sha256":payload.get("v2_model_sha256"),"v2_compression_enabled":payload.get("v2_compression_enabled",True),"v21_entry_timeframe":payload.get("v21_entry_timeframe","1h"),"v21_range_mode":payload.get("v21_range_mode","legacy"),"v21_trend_management":payload.get("v21_trend_management","fixed"),"v21_trend_long_mode":payload.get("v21_trend_long_mode","ema_reclaim")}
    return {k:payload[k] for k in KEYS} if payload.get("strategy_name")==NAME else {}
def v2_errors(payload):
    if payload.get("strategy_name") not in (NAME,"tradetower_portfolio_v21"):return []
    errors=[]
    if payload.get("v2_sleeve","all") not in MODES:errors.append("invalid_v2_sleeve")
    if type(payload.get("v2_btc_alignment",False)) is not bool:errors.append("v2_btc_alignment_must_be_boolean")
    if payload.get("strategy_name")=="tradetower_portfolio_v21" and type(payload.get("v2_compression_enabled",True)) is not bool:errors.append("v2_compression_enabled_must_be_boolean")
    if payload.get("strategy_name")=="tradetower_portfolio_v21" and payload.get("v21_entry_timeframe","1h") not in ("1h","5m"):errors.append("invalid_v21_entry_timeframe")
    if payload.get("strategy_name")=="tradetower_portfolio_v21":
        mode=payload.get("v21_trend_long_mode","ema_reclaim")
        if mode not in ("ema_reclaim","channel_break_24h","channel_break_24h_expansion"):errors.append("invalid_v21_trend_long_mode")
        if mode in ("channel_break_24h","channel_break_24h_expansion") and (payload.get("v2_sleeve","all")!="trend_long" or
                payload.get("v21_entry_timeframe","1h")!="1h" or payload.get("v21_trend_management","fixed")!="fixed" or
                payload.get("v2_btc_alignment",False) is not True):
            errors.append("v21_channel_break_requires_isolated_trend_long_hourly_fixed_btc_alignment")
        if payload.get("v21_trend_management","fixed") not in ("fixed","tp1_half_risk"):errors.append("invalid_v21_trend_management")
        if payload.get("v21_trend_management","fixed")=="tp1_half_risk" and payload.get("v21_entry_timeframe","1h")!="1h":errors.append("v21_trend_management_requires_hourly_entry")
        if payload.get("v21_range_mode","legacy") not in ("legacy","sweep_reclaim","sweep_retest_short","sweep_or_edge_short"):errors.append("invalid_v21_range_mode")
        if payload.get("v21_range_mode","legacy") in ("sweep_reclaim","sweep_retest_short","sweep_or_edge_short") and payload.get("v21_entry_timeframe","1h")!="1h":errors.append("v21_sweep_reclaim_requires_hourly_entry")
        if payload.get("v21_range_mode") in ("sweep_retest_short","sweep_or_edge_short") and (payload.get("v2_sleeve","all")!="range_short" or payload.get("v21_trend_management","fixed")!="fixed"):
            errors.append("v21_range_reconstruction_requires_isolated_range_short_fixed_management")
    if payload.get("data_mode")!="local_historical_dataset":errors.append("v2_requires_local_historical_dataset")
    syms=payload.get("symbols",[])
    if isinstance(syms,str):syms=[syms]
    if not isinstance(syms,list) or "BTCUSDT" not in {str(s).upper().replace("/","").replace("-","") for s in syms}:errors.append("v2_requires_BTCUSDT_in_symbol_universe")
    tfs=payload.get("timeframes") or []
    if isinstance(tfs,str):tfs=[tfs]
    if not isinstance(tfs,list) or not {"5m","15m","1h","4h"}.issubset(tfs):errors.append("v2_requires_5m_15m_1h_4h")
    return errors
