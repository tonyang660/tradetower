"""Container bootstrap. Sources streamed, no installation or cache files."""
import hashlib,json,sys,types,pathlib,resource,time
payload=json.load(sys.stdin)
def sha(b):return hashlib.sha256(b).hexdigest()
p=payload["protocol"];sources=payload["sources"]
frozen={'event_engine.py': '9c71fe9997460ed8fd7f72ae52ef7c7fe0b790d1515eddefbf5036b762292cfa', 'frozen_local.py': 'b3968c8a61439bdb989d29a42882b542e6d407960360bc76a6992c3817ff18e9', 'frozen_macro.py': '53826449ebae788e38ba2cd21bd7a911c7da2d4bada6939c1cb33346f46d96f7', 'data_contract.py': 'a3f6204555f2830b8ca7672e6d09ae5251b63715473e80fb0d18b38a01010771', 'v1_study.py': '548115bba2c357d5eb7de7c8daedf8bc86d7d81906b244414fb7645c262e66c2', 'v2_study.py': '19154fc232a68d705ad27639e061e8ad8d6594ac474bc20359957767504ebd96', 'v3_study.py': 'b7cfe596d6a4672745e67633875c482a69f98f58de6dbd15ba01713d921247d4'}
if p["frozen_source_hashes"]!=frozen:raise ValueError("frozen classifier contract changed")
for name,digest in frozen.items():
    if sha(sources[name].encode())!=digest:raise ValueError("frozen source hash mismatch: "+name)
for name in ("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","v1_study.py","v2_study.py","v3_study.py","study.py"):
    source=sources[name]
    if sha(source.encode())!=payload["source_hashes"][name]:raise ValueError("source hash mismatch: "+name)
    module=types.ModuleType(name.removesuffix(".py"))
    sys.modules[module.__name__]=module
    exec(compile(source,name,"exec"),module.__dict__)
# Confirm server read-only session before invoking adapter. Every new
# connection inherits PGOPTIONS; no writes or artifact operations in engine.
from db import get_conn
with get_conn() as conn,conn.cursor() as cur:
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0]!="on":raise RuntimeError("database connection is not read-only")
from datasets import local_dataset
if local_dataset.LOCAL_DATASET_ADAPTER_VERSION!="phase18_range_aware_local_historical_dataset_adapter_v2":
    raise RuntimeError("unexpected historical adapter version; inspect before proceeding")
started=time.monotonic()
result=sys.modules["study"].run(p)
result["source_hashes"]=payload["source_hashes"]
result["runtime"]={"adapter_version":local_dataset.LOCAL_DATASET_ADAPTER_VERSION,
                   "adapter_sha256":sha(pathlib.Path(local_dataset.__file__).read_bytes()),
                   "read_only_session_verified":True,
                   "elapsed_seconds":time.monotonic()-started,
                   "peak_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024}
json.dump(result,sys.stdout,separators=(",",":"),allow_nan=False)
sys.stdout.write("\n")
