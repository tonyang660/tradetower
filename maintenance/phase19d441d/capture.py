"""Container stdin protocol -> stdout compact data only; no backtest/cache writes."""
import sys,json,hashlib,math,time,resource,pathlib
from datetime import datetime,timezone
def req(c,m):
    if not c:raise ValueError(m)
def epoch(s):return int(datetime.fromisoformat(s).timestamp())
def utc(t):return datetime.fromtimestamp(t,timezone.utc)
def digest(v):return hashlib.sha256(json.dumps(v,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def file_sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
p=json.load(sys.stdin)
req(p["schema"]=="phase19d441d_volatility_transfer_v1","protocol")
from db import get_conn
with get_conn() as conn,conn.cursor() as cur:
    cur.execute("SHOW transaction_read_only")
    req(cur.fetchone()[0]=="on","database must be read-only")
from datasets import local_dataset as ds
req(ds.LOCAL_DATASET_ADAPTER_VERSION==p["adapter_version"],"adapter version changed")
adapter=file_sha(ds.__file__)
req(adapter==p["adapter_sha256"],"adapter source changed: report before reading")
started=time.monotonic();out={}
def load(s,tf,step,a,b):
    rows=ds.load_candles(dataset_id=p["dataset_id"],symbol=s,timeframe=tf,start_time=utc(a),end_time=utc(b-step))
    req(len(rows)==(b-a)//step,f"{s} {tf}: missing/duplicate candles {utc(a)}")
    vals=[]
    for i,r in enumerate(rows):
        req(r.timestamp==utc(a+i*step),f"{s} {tf}: incorrect open timestamp {r.timestamp}")
        o,h,l,c=map(float,(r.open,r.high,r.low,r.close))
        req(all(math.isfinite(v) and v>0 for v in (o,h,l,c)) and h>=max(o,c,l) and l<=min(o,c,h),f"{s} {tf}: invalid OHLC {r.timestamp}")
        vals.append(c)
    return vals
for window in p["windows"]:
    a,b=map(epoch,(window["first_open"],window["end"]))
    req(a%14400==b%14400==0 and a<b,"window alignment")
    data={}
    for s in window["symbols"]:
        print(f"Export {window['id']} {s}",file=sys.stderr,flush=True)
        hourly=[];native=[];n15=0;diff=0.;checks=0
        # 60-day chunks, aligned native 4h boundaries; validate ALL native rows.
        for start in range(a,b,60*86400):
            stop=min(b,start+60*86400)
            c15=load(s,"15m",900,start,stop);c4=load(s,"4h",14400,start,stop)
            hr=c15[3::4];q4=hr[3::4];req(len(q4)==len(c4),"cross clock count")
            for j,(x,y) in enumerate(zip(q4,c4)):
                delta=abs(x-y)/y;diff=max(diff,delta);checks+=1
                req(delta<=1e-9,f"{window['id']} {s} cross-clock close mismatch at {utc(start+(j+1)*14400)}: {x} vs {y}")
            hourly.extend(hr);native.extend(c4);n15+=len(c15)
        data[s]=dict(hourly=hourly,native_4h=native,native_15m_rows=n15,checks=checks,max_relative_close_difference=diff,
                     hourly_sha256=digest(hourly),native_4h_sha256=digest(native))
    out[window["id"]]=data
json.dump(dict(ok=True,protocol=p,windows=out,runtime=dict(adapter_sha256=adapter,adapter_version=ds.LOCAL_DATASET_ADAPTER_VERSION,
    read_only_session_verified=True,elapsed_seconds=time.monotonic()-started,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)),sys.stdout,separators=(",",":"),allow_nan=False)
sys.stdout.write("\n")
