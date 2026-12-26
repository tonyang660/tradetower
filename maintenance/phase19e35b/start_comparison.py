#!/usr/bin/env python3
"""Start one isolated 2025 Trend Long backtest, or clone an already completed baseline.
Print/validate first; submit only with --start. No retry on uncertain submission.
"""
import argparse,json
from pathlib import Path
from urllib.request import Request,urlopen
from datetime import datetime,timezone
BASE="http://localhost:8114"
HERE=Path(__file__).resolve().parent
def call(path,payload=None):
    req=Request(BASE+path,data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type":"application/json"} if payload is not None else {})
    with urlopen(req,timeout=30) as r:return json.load(r)
def require(ok,msg):
    if not ok: raise SystemExit("STOP: "+msg)
def utc(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"));return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
def cloned(reference):
    result=call("/backtests/run/summary?run_id="+str(reference))
    r=result.get("run") or {};require(result.get("ok") and r.get("status")=="completed" and str(r.get("run_id"))==str(reference),"reference is not a completed run")
    cfg=r.get("config_json");cfg=json.loads(cfg) if isinstance(cfg,str) else cfg
    require(isinstance(cfg,dict),"reference missing config")
    checks={"strategy_name":"tradetower_portfolio_v21","v2_sleeve":"trend_long","v2_btc_alignment":True,"v21_entry_timeframe":"1h","v21_trend_management":"fixed","cycle_timeframe":"5m","data_mode":"local_historical_dataset"}
    for k,v in checks.items():require(cfg.get(k)==v,f"reference {k}={cfg.get(k)!r}, expected {v!r}; do not compare mismatched experiments")
    require(cfg.get("v21_trend_long_mode","ema_reclaim")=="ema_reclaim","reference must be original EMA reclaim")
    require(utc(cfg["start_time"])==utc("2025-01-01T00:00:00Z"),"reference must start Jan 1 2025 UTC")
    require(utc(cfg["end_time"]) in (utc("2025-12-31T23:55:00Z"),utc("2026-01-01T00:00:00Z")),"reference must cover full 2025")
    # Config is normalized persisted runner input; fee override is the one differently named input.
    if cfg.get("fee_bps_override") is not None:cfg["fee_bps"]=cfg["fee_bps_override"]
    cfg["v21_trend_long_mode"]="channel_break_24h"
    print(f"Cloning completed EMA reference #{reference}; net PnL {r.get('net_pnl')}. Exact persisted window retained.",flush=True)
    return cfg
def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True);g.add_argument("--reference-run",type=int);g.add_argument("--variant",choices=("A","B"));p.add_argument("--start",action="store_true");a=p.parse_args()
    cfg=cloned(a.reference_run) if a.reference_run is not None else json.loads((HERE/f"run_2025_{a.variant}.json").read_text())
    result=call("/strategies/validate-run",cfg)
    require(result.get("ok") and result.get("validation",{}).get("valid"),f"validation failed: {result}")
    print(json.dumps(cfg,indent=2),flush=True)
    if not a.start: print("Validated only. Repeat with --start to submit.");return
    rt=call("/backtests/runtime")
    require(rt.get("ok") and not rt.get("db_error") and not rt.get("active_job"),"engine busy or runtime check failed")
    print("Submitting once; do not retry if the response is lost. Inspect /backtests/runtime.",flush=True)
    result=call("/backtests/start",cfg)
    print(json.dumps(result,indent=2));require(result.get("ok"),"submission returned failure; inspect engine")
if __name__=="__main__":main()
