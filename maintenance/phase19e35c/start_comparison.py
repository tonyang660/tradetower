#!/usr/bin/env python3
"""Clone the exact completed Run 118 configuration; only change the Trend Long entry mode.
Validate/print by default. Submit one job only with --start.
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
    if not ok:raise SystemExit("STOP: "+msg)
def normalized_config(cfg):
    cfg=dict(cfg)
    for k in ("start_time","end_time"):
        t=datetime.fromisoformat(cfg[k].replace("Z","+00:00"))
        require(t.tzinfo is not None,"reference time must have a timezone")
        cfg[k]=t.astimezone(timezone.utc).isoformat()
    return cfg
def cloned(reference=118):
    ref=json.loads((HERE/"reference_118.json").read_text())
    result=call("/backtests/run/summary?run_id="+str(reference))
    r=result.get("run") or {}
    require(result.get("ok") and r.get("status")=="completed" and str(r.get("run_id"))==str(reference),"reference is not a completed run")
    cfg=r.get("config_json");cfg=json.loads(cfg) if isinstance(cfg,str) else cfg
    require(isinstance(cfg,dict),"reference missing config")
    a,b=normalized_config(ref["config"]),normalized_config(cfg)
    changes={k:[a.get(k),b.get(k)] for k in sorted(set(a)|set(b)) if a.get(k)!=b.get(k) or (k in a)!=(k in b)}
    require(not changes,"reference differs from archived Run 118: "+json.dumps(changes))
    if cfg.get("fee_bps_override") is not None:cfg["fee_bps"]=cfg["fee_bps_override"]
    cfg["v21_trend_long_mode"]="channel_break_24h_expansion"
    print(f"Cloning completed channel reference #{reference}. All persisted settings/window retained except entry mode.",flush=True)
    return cfg
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference-run",type=int,default=118,help="Default 118; alternate ID must match the archived Run 118 configuration exactly.")
    p.add_argument("--start",action="store_true");a=p.parse_args()
    cfg=cloned(a.reference_run)
    result=call("/strategies/validate-run",cfg)
    require(result.get("ok") and result.get("validation",{}).get("valid"),f"validation failed: {result}")
    print(json.dumps(cfg,indent=2),flush=True)
    if not a.start:print("Validated only. Repeat with --start to submit.");return
    rt=call("/backtests/runtime")
    require(rt.get("ok") and not rt.get("db_error") and not rt.get("active_job"),"engine busy or runtime check failed")
    print("Submitting once; do not retry if the response is lost. Inspect /backtests/runtime.",flush=True)
    result=call("/backtests/start",cfg)
    print(json.dumps(result,indent=2));require(result.get("ok"),"submission returned failure; inspect engine")
if __name__=="__main__":main()
