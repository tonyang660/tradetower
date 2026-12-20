#!/usr/bin/env python3
"""Stream frozen source and protocol to a separate staging Python process."""
import hashlib,json,sys
from pathlib import Path
d=Path(__file__).resolve().parent
p=json.loads((d/"protocol.json").read_bytes())
sources={}
for name,h in p["classifier_sha256"].items():
    b=(d/name).read_bytes()
    if hashlib.sha256(b).hexdigest()!=h:raise ValueError("Frozen source hash mismatch: "+name)
    sources[name]=b.decode("utf-8")
json.dump({"protocol":p,"sources":sources},sys.stdout,separators=(",",":"),allow_nan=False)
