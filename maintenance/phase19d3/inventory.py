#!/usr/bin/env python3
"""D3.0 read-only run catalog and actual timestamp coverage; no candle prices read."""
from datetime import datetime,timezone
from pathlib import Path
from collections import defaultdict
import hashlib,json,sys

VERSION="phase19d3_inventory_v1"
TF_MS={"5m":300000,"15m":900000,"4h":14400000}
def iso(ms):return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat()
def jan(y):return int(datetime(y,1,1,tzinfo=timezone.utc).timestamp()*1000)
def sha_json(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def parse(s):
    if not s:return None
    d=datetime.fromisoformat(str(s).replace("Z","+00:00"))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
def scan(path,step):
    import numpy as np
    import pyarrow.parquet as pq
    p=Path(path)
    if p.suffix!=".parquet":return {"status":"not_scanned_non_parquet"}
    before=p.stat(); pf=pq.ParquetFile(p)
    if "open_time" not in pf.schema_arrow.names:raise ValueError("missing open_time")
    edges=np.array([jan(y) for y in range(2009,2102)],dtype=np.int64)
    years={};last=None; nonincreasing=misaligned=rows=0; digest=hashlib.sha256()
    for batch in pf.iter_batches(batch_size=65536,columns=["open_time"],use_threads=False):
        a=batch.column(0)
        if a.null_count:raise ValueError("null timestamp")
        v=a.to_numpy(zero_copy_only=False)
        if v.dtype.kind not in ("i","u"):raise ValueError("open_time not integer epoch ms")
        v=v.astype(np.int64,copy=False)
        if not len(v):continue
        if v.min()<edges[0] or v.max()>=edges[-1]:raise ValueError("open_time outside supported epoch-ms range")
        rows+=len(v);digest.update(v.astype("<i8",copy=False).tobytes())
        misaligned+=int(np.count_nonzero(v%step))
        nonincreasing+=int(np.count_nonzero(np.diff(v)<=0))+(int(v[0]<=last) if last is not None else 0)
        last=int(v[-1])
        yy=np.searchsorted(edges,v,side="right")-1
        for y in np.unique(yy):
            part=v[yy==y]; year=int(y)+2009
            d=years.setdefault(year,{"rows":0,"first_ms":int(part.min()),"last_ms":int(part.max())})
            d["rows"]+=len(part); d["first_ms"]=min(d["first_ms"],int(part.min()));d["last_ms"]=max(d["last_ms"],int(part.max()))
    after=p.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError("file changed during scan")
    if rows!=pf.metadata.num_rows:raise ValueError("parquet metadata count mismatch")
    good=rows>0 and not nonincreasing and not misaligned
    for y,d in sorted(years.items()):
        f,l=d.pop("first_ms"),d.pop("last_ms")
        expected=(jan(y+1)-jan(y))//step
        inside=(l-f)//step+1 if good else None
        d.update(first_open=iso(f),last_open=iso(l),expected_full_year=expected,
                 observed_fraction=d["rows"]/expected,
                 interior_missing_within_observed_extent=inside-d["rows"] if good else None,
                 missing_full_year=expected-d["rows"] if good else None,
                 first_open_offset_from_year_start_bars=(f-jan(y))//step if good else None,
                 last_open_offset_to_year_end_bars=(jan(y+1)-step-l)//step if good else None,
                 full_year_complete=bool(good and d["rows"]==expected))
    return {"status":"scanned" if good else "invalid_timestamp_grid","rows":rows,"parquet_rows":pf.metadata.num_rows,
            "file_bytes":before.st_size,"nonincreasing_adjacent":nonincreasing,"misaligned":misaligned,
            "timestamp_sha256":digest.hexdigest(),"years":{str(y):d for y,d in sorted(years.items())}}
def analyze(ref):
    from db import get_conn
    with get_conn() as c, c.cursor() as cur:
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone()[0]!="on":raise RuntimeError("read-only session required")
        cur.execute("SELECT row_to_json(r) FROM backtest_runs r ORDER BY run_id")
        runs=[r[0] for r in cur.fetchall()]
        cur.execute("SELECT row_to_json(a) FROM historical_dataset_assets a ORDER BY dataset_id,symbol,timeframe,updated_at DESC")
        assets=[r[0] for r in cur.fetchall()]
    catalog=[];year_runs=defaultdict(list)
    main_keys=("run_id","status","strategy_name","strategy_version","start_time","end_time","created_at","started_at","completed_at","starting_capital","final_equity","net_pnl","max_drawdown_pct","profit_factor","total_trades","win_rate")
    for r in runs:
        cfg=r.get("config_json") or {}
        item={k:r.get(k) for k in main_keys}
        item["configuration_sha256"]=sha_json(cfg)
        item["configuration_summary"]={k:cfg.get(k) for k in ("dataset_id","symbols","timeframes","decision_timeframe","max_cycles","research_experiment_enabled","research_allowed_sides","research_excluded_regime_reasons","research_min_strategy_score","starting_capital","maker_fee_bps","taker_fee_bps","entry_slippage_bps","exit_slippage_bps","risk_per_trade_pct","timeout_exits_enabled")}
        catalog.append(item)
        st,en=parse(r.get("start_time")),parse(r.get("end_time"))
        if st and en and st<en:
            for y in range(st.year,en.year+1):
                if st<datetime(y+1,1,1,tzinfo=timezone.utc) and en>datetime(y,1,1,tzinfo=timezone.utc):year_runs[y].append(r["run_id"])
    seen=set();out=[]
    for a in assets:
        key=(a.get("dataset_id"),a.get("symbol"),a.get("timeframe"))
        if key in seen:continue
        seen.add(key)
        q=(a.get("metadata_json") or {}).get("phase16d") or {}
        d={k:a.get(k) for k in ("dataset_id","symbol","timeframe","status","storage_format","row_count","quality_score","updated_at")}
        d.update(metadata_first=q.get("first_timestamp"),metadata_last=q.get("last_timestamp"))
        if key[0]==ref["dataset_id"] and key[2] in TF_MS:
            print("Timestamp inventory",key,file=sys.stderr,flush=True)
            try:d["scan"]=scan(a["storage_path"],TF_MS[key[2]])
            except Exception as exc:d["scan"]={"status":"error","error":str(exc)}
            if d["scan"].get("rows") is not None:d["metadata_row_count_matches"]=(a.get("row_count")==d["scan"]["rows"])
        else:d["scan"]={"status":"metadata_only"}
        out.append(d)
    yy=sorted(set(year_runs)|{int(y) for a in out for y in a["scan"].get("years",{})}|{2025})
    roles=[]
    for y in yy:
        status="development_known_reviewed" if y==2025 else "prior_runs_present_review_before_assignment" if year_runs[y] else "unassigned_no_catalog_runs_not_proof_unseen"
        roles.append({"year":y,"role":status,"catalog_run_ids":year_runs[y],
                      "full_year_assets_dataset_1":{tf:sorted(a["symbol"] for a in out if a["dataset_id"]==ref["dataset_id"] and a["timeframe"]==tf and a["scan"].get("years",{}).get(str(y),{}).get("full_year_complete")) for tf in TF_MS}})
    return {"ok":True,"version":VERSION,"read_only":True,"dataset_id":ref["dataset_id"],"catalog":catalog,"assets":out,"year_roles":roles,
            "notes":["Only timestamps scanned for dataset 1 parquet 5m/15m/4h; other datasets/timeframes metadata only.",
                     "Missing rows before first/after last observation cannot identify listing date versus collection coverage; do not invent historical constituents.",
                     "Catalog includes incomplete runs and requested date intervals, not proof of actual completed research. Deleted or external runs cannot be reconstructed; 2025 known development; no year assigned as untouched.",
                     "Timestamp scan checks actual grids and file consistency during read, not all-year OHLC validity or original byte equality. Invalid grids do not count as complete.",
                     "Prior discussion mentions 2022/2023 development/validation; exact assignments not recovered. Operator must confirm unseen window before later validation."]}
if __name__=="__main__":
    try:json.dump(analyze(json.load(sys.stdin)),sys.stdout,separators=(",",":"),allow_nan=False);print()
    except Exception as exc:print("INVENTORY FAILED",exc, file=sys.stderr);sys.exit(2)
