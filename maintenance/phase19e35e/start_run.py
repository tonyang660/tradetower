#!/usr/bin/env python3
"""Validate one or more frozen comparison cases; submit each once with --start."""
import argparse,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from urllib.parse import urlencode
from urllib.request import Request,urlopen
HERE=Path(__file__).resolve().parent
BASE="http://localhost:8114"
CASES=json.loads((HERE/"configs.json").read_text())["cases"]
MINS={"5m":5,"15m":15,"1h":60,"4h":240}
def require(ok,message):
    if not ok:raise SystemExit("STOP: "+str(message))
def utc(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    require(t.tzinfo is not None,"timestamp must have explicit UTC offset")
    return t.astimezone(timezone.utc)
def floor(t,tf):
    step=MINS[tf]*60
    return datetime.fromtimestamp(int(t.timestamp())//step*step,timezone.utc)
def cycles(c):return int((utc(c["end_time"])-utc(c["start_time"])).total_seconds()//(MINS[c["cycle_timeframe"]]*60))+1
def canonical(c):
    c=dict(c)
    for k in ("start_time","end_time"):c[k]=utc(c[k]).isoformat()
    return c
def differences(a,b):
    a,b=canonical(a),canonical(b)
    return {k:[a.get(k),b.get(k)] for k in sorted(set(a)|set(b)) if k not in a or k not in b or a[k]!=b[k]}
def call(path,payload=None):
    req=Request(BASE+path,data=json.dumps(payload,allow_nan=False).encode() if payload is not None else None,
        headers={"Content-Type":"application/json"} if payload is not None else {})
    with urlopen(req,timeout=60) as r:return json.load(r)
def check_coverage(c):
    start,end=utc(c["start_time"]),utc(c["end_time"])
    query=urlencode(dict(dataset_id=c["dataset_id"],symbols=c["symbols"],timeframes=c["timeframes"],start_time=c["start_time"],end_time=c["end_time"]),doseq=True)
    r=call("/datasets/feed-preflight?"+query)
    require(r.get("ok") and r.get("validation",{}).get("ok"),"dataset preflight failed")
    coverage=r["validation"]["coverage"];problems=[]
    for s in c["symbols"]:
        for tf in c["timeframes"]:
            item=coverage.get(s,{}).get(tf,{})
            n=169 if tf=="1h" else 72
            earliest=floor(start,tf)-timedelta(minutes=MINS[tf]*n)
            # End denotes inclusive 5m candle open. Higher TF candle must be closed by final cycle close.
            latest=floor(end+timedelta(minutes=MINS[c["cycle_timeframe"]]),tf)-timedelta(minutes=MINS[tf])
            if tf==c["cycle_timeframe"]:latest=end
            if not(item.get("available") and item.get("ready") and item.get("first_timestamp") and item.get("last_timestamp")
                   and utc(item["first_timestamp"])<=earliest and utc(item["last_timestamp"])>=latest):
                problems.append(dict(symbol=s,timeframe=tf,required_first=earliest.isoformat(),required_last=latest.isoformat(),observed_first=item.get("first_timestamp"),observed_last=item.get("last_timestamp")))
    require(not problems,"dataset boundary coverage incomplete: "+json.dumps(problems))
    require(c["max_cycles"]>=cycles(c),"max_cycles would truncate the requested window")
    print(f"Dataset metadata covers all {len(c['symbols'])} symbols/4 timeframes and requested prehistory; {cycles(c)} expected decision cycles. Internal gaps are not ruled out.")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",choices=CASES,nargs="+")
    p.add_argument("--start",action="store_true")
    a=p.parse_args()
    require(len(set(a.case))==len(a.case),"duplicate comparison case")
    prepared=[]
    # Validate every case and coverage before submitting any job.
    for case in a.case:
        c=dict(CASES[case]);cfg=dict(c)
        if cfg.get("fee_bps_override") is not None:cfg["fee_bps"]=cfg["fee_bps_override"]
        result=call("/strategies/validate-run",cfg)
        require(result.get("ok") and result.get("validation",{}).get("valid"),f"strategy validation failed: {result}")
        for warning in result.get("validation",{}).get("warnings",[]):print("WARNING:",warning)
        check_coverage(c)
        print(json.dumps(dict(case=case,start=c["start_time"],end=c["end_time"],mode=c["v21_trend_long_mode"],management=c["v21_sleeve_management"],model=c["v2_model_sha256"],capital=c["starting_capital"],risk_pct=c["risk_per_trade_pct"],cycle=c["cycle_timeframe"],entry_tf=c["v21_entry_timeframe"]),indent=2),flush=True)
        prepared.append((case,cfg))
    if not a.start:print("Validated only. Use --start to submit each case exactly once.");return
    # All submit calls use the engine's same FIFO as the dashboard. Do not
    # retry uncertain responses; inspect /backtests/jobs to avoid duplicates.
    for case,cfg in prepared:
        print(f"Submitting {case} once; if response is lost, inspect /backtests/jobs before retrying.",flush=True)
        response=call("/backtests/start",cfg)
        require(response.get("ok"),f"submission failed for {case}: {response}")
        job=response.get("job",{})
        print(json.dumps(dict(case=case,job_id=response.get("job_id"),status=job.get("status"),
                              run_id=job.get("run_id"),queue_position=job.get("queue_position")),separators=(",",":")),flush=True)
if __name__=="__main__":main()
