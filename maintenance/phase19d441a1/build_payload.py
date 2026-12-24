import pathlib,json,hashlib
d=pathlib.Path(__file__).resolve().parent
names=("frozen_macro.py","baseline_a.py","study.py")
sources={n:(d/n).read_bytes().decode("utf-8") for n in names}
print(json.dumps(dict(protocol=json.loads((d/"protocol.json").read_bytes()),sources=sources,
    source_hashes={n:hashlib.sha256(s.encode()).hexdigest() for n,s in sources.items()}),allow_nan=False))
