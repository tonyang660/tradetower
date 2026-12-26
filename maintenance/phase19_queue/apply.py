#!/usr/bin/env python3
"""Install Phase 19E.3.5D queue, recovery and unrestricted date validation on known source revisions only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BUNDLE = HERE.parent.parent
ROOT = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()).resolve()
MANIFEST = json.loads((HERE / "manifest.json").read_text())

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read_target(path):
    if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != ROOT and ROOT in p.parents):
        raise SystemExit(f"STOP: symlink path {path}")
    if path.exists():
        if not path.is_file():
            raise SystemExit(f"STOP: not a regular file {path}")
        return path.read_bytes()
    return None

pending = []
for rel, digest in MANIFEST["dependencies"].items():
    current = read_target(ROOT / rel)
    if current is None or sha(current) != digest:
        raise SystemExit(f"STOP: dependency mismatch: {rel}")
for rel, spec in MANIFEST["files"].items():
    source = (BUNDLE / "files" / rel).read_bytes()
    if sha(source) != spec["target"]:
        raise SystemExit(f"STOP: package integrity mismatch: {rel}")
    path = ROOT / rel
    current = read_target(path)
    if current is not None and sha(current) == spec["target"]:
        print("ALREADY", rel)
        continue
    if current is None and not spec["may_create"]:
        raise SystemExit(f"STOP: missing existing source: {rel}")
    if current is not None and sha(current) not in spec["allowed"]:
        raise SystemExit(f"STOP: unfamiliar local content: {rel} sha256={sha(current)}")
    pending.append((path, current, source))

# No changes are made before every source and dependency passes.
for path, original, source in pending:
    if read_target(path) != original:
        raise SystemExit(f"STOP: changed during preflight: {path}")
for path, original, source in pending:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, temp = tempfile.mkstemp(prefix=".phase19e-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(source)
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print("INSTALLED", path.relative_to(ROOT))
print(f"Phase 19E.3.5D queue: {len(pending)} files updated; no database or container changes.")
