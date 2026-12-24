"""Read-only container bootstrap. No installation or persistent feature cache."""
import hashlib,json,sys,types,pathlib,resource,time
payload=json.load(sys.stdin);p=payload["protocol"];sources=payload["sources"]
def sha(b):return hashlib.sha256(b).hexdigest()
assert p["frozen_source_hashes"]=={'frozen_macro.py': '53826449ebae788e38ba2cd21bd7a911c7da2d4bada6939c1cb33346f46d96f7', 'baseline_a.py': 'f4f8fb181ce5bf4e603c2ffa654eeee3235198e3b883c1c5b1f57d1ac2ccb597'}
for n in ("frozen_macro.py","baseline_a.py","study.py"):
    src=sources[n];assert sha(src.encode())==payload["source_hashes"][n]
    if n in p["frozen_source_hashes"]:assert sha(src.encode())==p["frozen_source_hashes"][n]
    module=types.ModuleType(n.removesuffix(".py"));sys.modules[module.__name__]=module
    exec(compile(src,n,"exec"),module.__dict__)
from db import get_conn
with get_conn() as conn,conn.cursor() as cur:
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0]!="on":raise RuntimeError("database connection not read-only")
from datasets import local_dataset
if local_dataset.LOCAL_DATASET_ADAPTER_VERSION!="phase18_range_aware_local_historical_dataset_adapter_v2":
    raise RuntimeError("unexpected adapter; inspect before proceeding")
started=time.monotonic()
r=sys.modules["study"].run(p)
r["source_hashes"]=payload["source_hashes"]
r["runtime"]=dict(provenance="staging_native_read",adapter_version=local_dataset.LOCAL_DATASET_ADAPTER_VERSION,
    adapter_sha256=sha(pathlib.Path(local_dataset.__file__).read_bytes()),read_only_session_verified=True,
    elapsed_seconds=time.monotonic()-started,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
json.dump(r,sys.stdout,separators=(",",":"),allow_nan=False);sys.stdout.write("\n")
