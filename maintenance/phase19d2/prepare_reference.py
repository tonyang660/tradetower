#!/usr/bin/env python3
"""Create a small, verified macro-study input from prior archives. Offline only."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import zipfile
from datetime import datetime, timezone
from collections import Counter

STEP=14400

def require(condition,message):
    if not condition: raise ValueError(message)

def epoch(s):
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    require(d.tzinfo is not None and d.microsecond==0,"non-integral/naive timestamp")
    return int(d.timestamp())

def iso(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat()

def sha_file(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()

def verify(z, manifest_name):
    require(len(z.namelist())==len(set(z.namelist())),"duplicate ZIP names")
    manifest=json.loads(z.read(manifest_name))
    files=manifest["files"]
    require(len(files)==len({x["path"] for x in files}),"duplicate manifest paths")
    for row in files:
        h=hashlib.sha256();count=0
        with z.open(row["path"]) as f:
            for chunk in iter(lambda:f.read(1024*1024),b""):
                h.update(chunk);count+=len(chunk)
        require(h.hexdigest()==row["sha256"] and count==row["bytes"],f"manifest mismatch {row['path']}")
    return manifest

def extract_positions(z,prefix,run,anchors):
    positions=[]
    for p in map(json.loads,z.open(prefix+"data/positions.ndjson")):
        meta=p["metadata_json"];debug=meta["debug"]
        require(p["status"]=="closed" and p["run_id"]==run["run_id"],"position mismatch")
        t=epoch(debug["timestamp"]);s=p["symbol"];side=p["side"]
        require(s in run["config_json"]["symbols"] and side in ("long","short"),"bad position symbol/side")
        require(epoch(run["start_time"])<=t<epoch(run["end_time"]),"decision outside study")
        snap=debug["market_snapshot_v2"]
        bar=snap["timeframes"]["4h"]["latest"]
        opened=epoch(bar["timestamp"])
        require(opened+STEP==t-t%STEP,f"4h anchor not latest closed bar {p['position_id']}")
        add_anchor(anchors,s,opened,float(bar["close"]))
        risk=float(meta["research_path"]["initial_risk"])
        require(math.isfinite(risk) and risk>0,"invalid initial risk")
        net=float(p["realized_pnl"])
        require(math.isfinite(net),"invalid realized PnL")
        positions.append({"position_id":p["position_id"],"symbol":s,"side":side,"decision_at":iso(t),
                          "cycle_index":debug["cycle_index"],"regime":meta["regime"],"net_pnl":net,"realized_r":net/risk})
    require(len(positions)==len(set(p["position_id"] for p in positions)),"duplicate positions")
    require(abs(math.fsum(p["net_pnl"] for p in positions)-float(run["net_pnl"]))<1e-5,"position net mismatch")
    actual=Counter()
    for l in map(json.loads,z.open(prefix+"data/logs.ndjson")):
        if l["event_type"]=="ENTRY_ORDER_SUBMITTED":
            s,side=l["message"].split()[:2]
            d=l["details_json"]
            actual[(s,side,d["cycle_index"],epoch(d["lookahead_guard"]["current_timestamp"]))]+=1
    require(actual==Counter((p["symbol"],p["side"],p["cycle_index"],epoch(p["decision_at"])) for p in positions),"position/submission mismatch")
    return positions

def add_anchor(anchors,s,t,p):
    require(math.isfinite(p) and p>0,"bad anchor")
    k=(s,t)
    if k in anchors:require(math.isclose(anchors[k],p,rel_tol=1e-9,abs_tol=1e-12),f"archive anchors disagree {k}")
    anchors[k]=p

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--c1",type=Path,required=True)
    p.add_argument("--d1",type=Path,required=True)
    p.add_argument("--annual",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args();anchors={}
    with zipfile.ZipFile(args.c1) as z:
        verify(z,"research_manifest.json")
        r1=json.loads(z.read("run_96/run.json"))
        c1=extract_positions(z,"run_96/",r1,anchors)
        sample_count=0
        for l in map(json.loads,z.open("run_96/data/logs.ndjson")):
            if l["event_type"]=="CYCLE_DECISIONS":
                detail=l["details_json"];t=epoch(detail["snapshot"]["timestamp"])
                if t%STEP==0:
                    for s,close in detail["snapshot"]["closes"].items():
                        add_anchor(anchors,s,t-STEP,float(close));sample_count+=1
    with zipfile.ZipFile(args.d1) as z:
        verify(z,"manifest.json")
        d1=json.loads(z.read("report.json"))
    sha_c1=sha_file(args.c1)
    require(d1["reference_archive_sha256"]==sha_c1 and d1["reference_run_id"]==96,"D1 source mismatch")
    require(d1["integrity"]["sampled_price_anchors_verified"]==18702 and d1["integrity"]["signal_decision_closes_verified"]==240,"D1 integrity mismatch")
    lookup={p["position_id"]:p for p in c1}
    c1_events=[]
    for e in d1["events"]:
        original=lookup[e["position_id"]]
        require(all(e[k]==original[k] for k in ("symbol","side","regime","decision_at")),"D1 position join mismatch")
        c1_events.append({**original,"event_r":{h:{k:e["horizons"][h]["r"][k] for k in ("signal","same_time_coin","same_time_momentum","matched_time_same_side")} for h in ("6","12")}})
    require(len(c1_events)==238 and len({e["position_id"] for e in c1_events})==238,"D1 event count")
    require(set(lookup)=={e["position_id"] for e in c1_events}|{e["position_id"] for e in d1["excluded"]},"D1 event coverage")
    with zipfile.ZipFile(args.annual) as z:
        m=verify(z,"manifest.json");require(m["complete"] is True,"incomplete annual export")
        r91=json.loads(z.read("run.json"))
        annual=extract_positions(z,"",r91,anchors)
    require(r1["run_id"]==96 and r91["run_id"]==91 and len(c1)==240 and len(annual)==873,"wrong reference run")
    require(r1["config_json"]["symbols"]==r91["config_json"]["symbols"] and r1["config_json"]["dataset_id"]==r91["config_json"]["dataset_id"]==1,"universe mismatch")
    require(not r1["config_json"]["research_experiment_enabled"] and not r91["config_json"]["research_experiment_enabled"],"unfiltered runs required")
    out={"schema":"phase19d2_reference_v1","dataset_id":1,"symbols":r91["config_json"]["symbols"],
         "start_time":r91["start_time"],"end_time":r91["end_time"],
         "source_hashes":{"C1_compact":sha_c1,"D1_result":sha_file(args.d1),"annual_91":sha_file(args.annual)},
         "archives":{"C1":{"run_id":96,"full_count":240,"matched_count":238,"net_pnl":r1["net_pnl"]},
                     "annual":{"run_id":91,"positions":873,"net_pnl":r91["net_pnl"]}},
         "anchors":[[s,iso(t),p] for (s,t),p in sorted(anchors.items())],
         "C1_4h_boundary_price_checks":sample_count,
         "C1_D1_events":c1_events,"annual_positions":annual}
    with args.out.open("x",encoding="utf-8") as f:json.dump(out,f,separators=(",",":"),allow_nan=False);f.write("\n")
    print(f"Verified C1 240 submissions; D1 238 matched events; annual 873 submissions; {len(anchors)} unique 4h price anchors, including {sample_count} C1 5m boundary checks.")
if __name__=="__main__":main()
