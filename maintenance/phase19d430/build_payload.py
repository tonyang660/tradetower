import pathlib,json,hashlib
d=pathlib.Path(__file__).resolve().parent
names=("event_engine.py","frozen_local.py","frozen_macro.py","data_contract.py","v1_study.py","v2_study.py","v3_study.py","study.py")
sources={name:(d/name).read_bytes().decode("utf-8") for name in names}
print(json.dumps({"protocol":json.loads((d/"protocol.json").read_bytes()),"sources":sources,
                  "source_hashes":{n:hashlib.sha256(s.encode()).hexdigest() for n,s in sources.items()}},allow_nan=False))
