#!/usr/bin/env python3
"""Recreate frozen D3 references offline from verified D2 input/output and #91 archive."""
import argparse, hashlib, json, math, zipfile
from datetime import datetime,timezone
from pathlib import Path

def req(ok,msg):
    if not ok: raise ValueError(msg)
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def verify(z,manifest):
    req(len(z.namelist())==len(set(z.namelist())),"duplicate member")
    m=json.loads(z.read(manifest)); seen=set()
    for a in m["files"]:
        req(a["path"] not in seen,"duplicate manifest entry");seen.add(a["path"])
        h=hashlib.sha256();n=0
        with z.open(a["path"]) as f:
            for b in iter(lambda:f.read(1048576),b""):h.update(b);n+=len(b)
        req(n==a["bytes"] and h.hexdigest()==a["sha256"],"manifest mismatch "+a["path"])
    return m
def ep(s):
    d=datetime.fromisoformat(s.replace("Z","+00:00"));req(d.tzinfo is not None and d.microsecond==0,"invalid timestamp");return int(d.timestamp())
def anchor(book,s,t,p):
    p=float(p); req(math.isfinite(p) and p>0,"invalid price")
    k=(s,t)
    if k in book:req(math.isclose(book[k],p,rel_tol=1e-9,abs_tol=1e-12),"anchor conflict")
    book[k]=p
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("d2-reference","d2-results","annual","c1","out"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    d2ref=json.loads(a.d2_reference.read_text()); hashes=d2ref["source_hashes"]
    req(sha(a.annual)==hashes["annual_91"] and sha(a.c1)==hashes["C1_compact"],"archive identity mismatch")
    with zipfile.ZipFile(a.d2_results) as z:
        verify(z,"manifest.json");d2=json.loads(z.read("report.json"))
    req(d2["ok"] and d2["source_hashes"]==hashes and d2["integrity"]["unique_4h_price_anchors_verified"]==1261,"D2 integrity")
    for key,src in [("C1_D1_joined","C1_D1_events"),("annual_91_joined","annual_positions")]:
        req(len(d2[key])==len(d2ref[src]),"D2 count")
        for x,y in zip(d2[key],d2ref[src]):req(all(x[k]==v for k,v in y.items()),"D2 join mismatch")
    assets=d2ref["symbols"]; book={};legacy=[];matched=0; counts={}
    for path,pre,runid in [(a.annual,"",91),(a.c1,"run_96/",96)]:
        with zipfile.ZipFile(path) as z:
            # Archive identity already equals fully verified D2 input.
            run=json.loads(z.read(pre+"run.json"));req(run["run_id"]==runid,"run ID")
            n=0
            for raw in z.open(pre+"data/positions.ndjson"):
                pos=json.loads(raw); dbg=pos["metadata_json"]["debug"];t=ep(dbg["timestamp"]);s=pos["symbol"]
                bar=dbg["market_snapshot_v2"]["timeframes"]["15m"]["latest"]
                req(ep(bar["timestamp"])+900==t-t%900,"15m lookahead mismatch")
                anchor(book,s,t-t%900,bar["close"]);n+=1
            counts[str(runid)]=n
            if runid==91:
                seen=set()
                for raw in z.open("data/logs.ndjson"):
                    l=json.loads(raw)
                    if l["event_type"]!="CYCLE_DECISIONS":continue
                    d=l["details_json"];t=ep(d["snapshot"]["timestamp"])
                    if t%900:continue
                    for s,c in d["snapshot"]["closes"].items():anchor(book,s,t,c);matched+=1
                    for x in d["decisions"]:
                        q=(x.get("diagnostics") or {}).get("strategy_signal") or {}; label=q.get("regime")
                        if label not in ("Uptrend","Downtrend","Sideways"):continue
                        k=(x["symbol"],t);req(k not in seen,"duplicate archived decision");seen.add(k)
                        legacy.append([x["symbol"],t,label])
    req(counts=={"91":873,"96":240},"position counts")
    output={"schema":"phase19d3_ref_v1","dataset_id":1,"symbols":assets,"start":ep(d2ref["start_time"]),"end":ep(d2ref["end_time"]),
        "source_hashes":{**hashes,"d2_results":sha(a.d2_results),"d2_reference":sha(a.d2_reference)},
        "anchors":[[s,t,v] for (s,t),v in sorted(book.items())],"anchor_cross_timeframe_observations":matched,
        "legacy_run91":sorted(legacy),"C1_D1_events":d2ref["C1_D1_events"],"annual_positions":d2ref["annual_positions"],
        "macro_4h":[[ep(x["asof"]),x["btc7_breadth7"]] for x in d2["timeline"]]}
    with a.out.open("x") as f:json.dump(output,f,separators=(",",":"),allow_nan=False)
    print("reference anchors",len(book),"cross timeframe observations",matched,"legacy labels",len(legacy), "common6h",sum(t%21600==0 for s,t,l in legacy))
if __name__=="__main__":main()
