#!/usr/bin/env python3
"""Create a compact, self-contained Phase 19D.1 result ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path)
    p.add_argument("destination",type=Path)
    args=p.parse_args()
    raw=args.report.read_bytes()
    r=json.loads(raw)
    if r.get("ok") is not True or r.get("version")!="phase19d1_signal_benchmark_v1":
        raise ValueError("Incomplete or unsupported benchmark")
    counts=r["counts"]
    lines=["# Phase 19D.1 — matched signal benchmark",
           f"Reference run #{r['reference_run_id']}; {r['start_time']} to {r['end_time']}",
           f"Coverage: {counts['included']}/{counts['reference_events']} ({counts['coverage']:.1%})",
           f"Price anchors verified: {r['integrity']['sampled_price_anchors_verified']}; signal closes: {r['integrity']['signal_decision_closes_verified']}",
           f"Coverage status: {r['coverage_status']}", "",
           "Values are fixed-horizon net event R, NOT portfolio returns. Random controls report exact pool expectations.", ""]
    for h,items in r["results"].items():
        lines += [f"## {h} hours", "| Control | Mean R | Net/event | Signal minus control R | Weekly resampling interval | Random paths >= signal |",
                  "|---|---:|---:|---:|---:|---:|"]
        for c,row in items["controls"].items():
            delta=row.get("signal_minus_control_mean_r")
            boot=row.get("paired_week_resample_interval")
            mc=row.get("conditional_randomization")
            ds="—" if delta is None else f"{delta:+.4f}"
            bs="—" if boot is None else f"[{boot['p025']:+.4f}, {boot['p975']:+.4f}]"
            ms="—" if mc is None else f"{mc['fraction_at_or_above_signal']:.1%}"
            lines.append(f"| {c} | {row['mean_r']:+.4f} | ${row['mean_net_per_event']:+.2f} | {ds} | {bs} | {ms} |")
        lines += ["", "Cost stress (mean R):"]
        for scenario, row in items["cost_sensitivity_mean_r"].items():
            lines.append(f"- {scenario}: signal {row['signal']:+.4f}; same-time momentum {row['same_time_momentum']:+.4f}; matched-time coin {row['matched_time_coin']:+.4f}")
        lines.append("")
    lines+=["## Limitations", *["- "+x for x in r["limitations"]], ""]
    summary="\n".join(lines).encode()
    contents={"report.json":raw,"summary.md":summary}
    manifest={"version":r["version"],"reference_run_id":r["reference_run_id"],"files":[{"path":k,"bytes":len(v),"sha256":hashlib.sha256(v).hexdigest()} for k,v in contents.items()]}
    with zipfile.ZipFile(args.destination,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for k,v in contents.items(): z.writestr(k,v)
        z.writestr("manifest.json",json.dumps(manifest,indent=2))
    print(summary.decode(),end="")
    print(f"Result archive: {args.destination} ({args.destination.stat().st_size:,} bytes)")

if __name__=="__main__":
    main()
