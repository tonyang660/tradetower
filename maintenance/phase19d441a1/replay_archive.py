"""Optional offline replay. Explicitly not a new staging DB/read verification."""
import argparse,hashlib,json,pathlib,time,zipfile,resource
import study as S
from pack_report import NAMES,DIR,req,sha
def main():
    a=argparse.ArgumentParser();a.add_argument("prior_zip");a.add_argument("output_json");args=a.parse_args()
    p=json.loads((DIR/"protocol.json").read_bytes());S.require(p)
    src=pathlib.Path(args.prior_zip);start=time.monotonic()
    with zipfile.ZipFile(src) as z:
        req(len(z.namelist())==len(set(z.namelist())) and z.testzip() is None,"archive integrity")
        m=json.loads(z.read("manifest.json"))
        req(m["ok"] is True and m["version"]=="phase19d441a_macro_context_v1","predecessor status/schema")
        req(set(z.namelist())==set(m["member_sha256"])|{"manifest.json"},"member set")
        for k,v in m["member_sha256"].items():req(sha(z.read(k))==v,"member integrity "+k)
        req(sha(z.read("protocol.json"))==p["ancestor_sha256"] and json.loads(z.read("protocol.json"))==p["ancestor"],"ancestor protocol")
        raw=json.loads(z.read("raw_4h.json"))
    r=S.derive(p,raw)
    r["source_hashes"]={n:sha((DIR/n).read_bytes()) for n in NAMES}
    # ru_maxrss reports bytes on macOS and KiB on Linux.
    import sys
    r["runtime"]=dict(provenance="offline_predecessor_archive",source_archive_sha256=sha(src.read_bytes()),source_git_head=m["git_head"],
        read_only_session_verified=False,elapsed_seconds=time.monotonic()-start,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=="darwin" else 1024))
    with open(args.output_json,"x") as f:json.dump(r,f,separators=(",",":"),allow_nan=False)
if __name__=="__main__":main()
