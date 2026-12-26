#!/usr/bin/env python3
"""Run inside the idle backtest-engine container. Read-only native candle probe."""
import json,sys
from collections import Counter,defaultdict
from datetime import datetime,timedelta,timezone
sys.path.insert(0,"/app/app")
from datasets.local_feed import LocalHistoricalDatasetFeed
from datasets.local_dataset import load_candles
from strategies.tradetower_portfolio_v2 import core as C
from strategies.tradetower_portfolio_v21 import trend_long as TL

# Exact proposals unavailable in Run 119 (timestamp, symbol from verified export).
UNKNOWN = [['XRPUSDT', '2025-01-03T03:00:00+00:00'], ['ADAUSDT', '2025-01-03T03:00:00+00:00'], ['XLMUSDT', '2025-01-03T03:00:00+00:00'], ['XRPUSDT', '2025-01-03T04:00:00+00:00'], ['ADAUSDT', '2025-01-03T04:00:00+00:00'], ['ADAUSDT', '2025-01-03T07:00:00+00:00'], ['SOLUSDT', '2025-01-03T10:00:00+00:00'], ['ADAUSDT', '2025-01-03T12:00:00+00:00'], ['DOGEUSDT', '2025-01-03T12:00:00+00:00'], ['SOLUSDT', '2025-01-03T12:00:00+00:00'], ['ADAUSDT', '2025-01-03T13:00:00+00:00'], ['DOGEUSDT', '2025-01-03T13:00:00+00:00'], ['HBARUSDT', '2025-01-03T13:00:00+00:00'], ['DOTUSDT', '2025-01-03T15:00:00+00:00'], ['SOLUSDT', '2025-01-03T15:00:00+00:00'], ['DOGEUSDT', '2025-01-03T16:00:00+00:00'], ['DOGEUSDT', '2025-01-03T17:00:00+00:00'], ['ETHUSDT', '2025-01-03T19:00:00+00:00'], ['ETHUSDT', '2025-01-03T20:00:00+00:00'], ['ADAUSDT', '2025-01-03T21:00:00+00:00'], ['DOGEUSDT', '2025-01-03T22:00:00+00:00'], ['SUIUSDT', '2025-01-04T00:00:00+00:00'], ['DOGEUSDT', '2025-01-04T04:00:00+00:00'], ['SUIUSDT', '2025-01-04T08:00:00+00:00'], ['SEIUSDT', '2025-01-04T08:00:00+00:00'], ['SUIUSDT', '2025-01-04T11:00:00+00:00'], ['ETHUSDT', '2025-01-04T13:00:00+00:00'], ['ARBUSDT', '2025-01-04T13:00:00+00:00'], ['SEIUSDT', '2025-01-04T13:00:00+00:00'], ['ARBUSDT', '2025-01-04T14:00:00+00:00'], ['ARBUSDT', '2025-01-04T15:00:00+00:00'], ['SEIUSDT', '2025-01-04T15:00:00+00:00'], ['SUIUSDT', '2025-01-04T23:00:00+00:00']]
def stamp(s):return datetime.fromisoformat(s.replace("Z","+00:00")).astimezone(timezone.utc)
def require(ok,msg):
    if not ok:raise SystemExit("STOP: "+msg)
def bars(rows):
    return [C.Bar(r.timestamp,r.open,r.high,r.low,r.close) for r in rows]
def main():
    t=stamp("2025-01-01T00:00:00Z")
    cfg=dict(strategy_name="tradetower_portfolio_v21",dataset_id=1,symbols=["BTCUSDT"],
             timeframes=["5m","15m","1h","4h"],cycle_timeframe="5m",start_time=t,end_time=t,max_cycles=1)
    feed=LocalHistoricalDatasetFeed(cfg)
    require(feed.warmup_rows("1h")==169 and all(feed.warmup_rows(tf)==72 for tf in ("5m","15m","4h")),"patched history policy is not installed")
    require(LocalHistoricalDatasetFeed({**cfg,"strategy_name":"tradetower_baseline_v1"}).warmup_rows("1h")==72,"V1 history policy changed")
    history=feed.bootstrap_history()
    counts=Counter(r.timeframe for r in history)
    require(counts=={"5m":72,"15m":72,"1h":169,"4h":72},f"actual BTC prehistory incomplete: {dict(counts)}")
    require(all(r.timestamp+timedelta(minutes={"5m":5,"15m":15,"1h":60,"4h":240}[r.timeframe])<=t for r in history),"future seed row")
    require(C.window(bars([r for r in history if r.timeframe=="1h"]),t,C.H,169) is not None,"BTC 169-hour prehistory not contiguous/valid")
    print(json.dumps(dict(seed_probe="pass",symbol="BTCUSDT",start=t.isoformat(),counts=dict(counts))),flush=True)
    groups=defaultdict(list)
    for s,ts in UNKNOWN:groups[s].append(stamp(ts))
    outcomes=Counter();unavailable=[]
    for s,ts in groups.items():
        # Bounded native reads covering the precise causal windows; no interpolating missing bars.
        raw=bars(load_candles(dataset_id=1,symbol=s,timeframe="1h",start_time=min(ts)-169*C.H,end_time=max(ts)-C.H))
        for cutoff in ts:
            vol=C.volatility_context(C.window(raw,cutoff,C.H,169))
            _,g=TL.volatility_gate(vol,cutoff)
            outcomes[g["outcome"]]+=1
            if g["outcome"]=="unavailable":unavailable.append(dict(symbol=s,time=cutoff.isoformat()))
    print(json.dumps(dict(run119_unavailable_recheck=dict(outcomes),still_unavailable=unavailable,
                          conditional_raw_channel_funnel=dict(passed=661+outcomes["passed"],contracting=230+outcomes["contracting"],unavailable=outcomes["unavailable"]),
                          note="Raw candle gate only, conditional on unchanged other 891 proposals. Not a replay of the strategy or realized PnL."),separators=(",",":")),flush=True)
    require(sum(outcomes.values())==33,"33 archived keys not exercised")
    if unavailable:print("REVIEW: actual native history gaps remain; runtime correctly fails closed.")
    else:print("All 33 previously unavailable candidate ratios can now be calculated from native history.")
if __name__=="__main__":main()
