#!/usr/bin/env python3
"""Create one compact result ZIP, including inventory even if benchmark fails."""
from pathlib import Path
import argparse,hashlib,json,zipfile
from collections import Counter
def f(x,n=3):
    return "—" if x is None else f"{x:+.{n}f}"
def pc(x):return "—" if x is None else f"{x:.1%}"
def d(a,b):return None if a is None or b is None else a-b
def interval(x):return "—" if not x else "["+f(x.get("p025"))+", "+f(x.get("p975"))+"]"

def inventory_summary(i):
    c=Counter(a["scan"]["status"] for a in i["assets"])
    lines=["# Phase 19D.3.0 — historical coverage and experiment inventory",
           f"Catalog runs: {len(i['catalog'])}; asset metadata entries: {len(i['assets'])}.",
           f"Timestamp audit statuses: {dict(c)}.","",
           "| Year | Catalog runs overlapping | Full-year 5m | Full-year 15m | Full-year 4h | Role |",
           "|---|---:|---:|---:|---:|---|"]
    for x in i["year_roles"]:
        y=x["full_year_assets_dataset_1"];lines.append(f"| {x['year']} | {len(x['catalog_run_ids'])} | {len(y['5m'])} | {len(y['15m'])} | {len(y['4h'])} | {x['role']} |")
    for a in i["assets"]:
        if a["scan"]["status"] not in ("scanned","metadata_only"):
            lines.append(f"- Audit warning: {a['dataset_id']} {a['symbol']} {a['timeframe']}: {a['scan']['status']} {a['scan'].get('error','')}")
        if a.get("metadata_row_count_matches") is False:
            lines.append(f"- Metadata row-count discrepancy: {a['dataset_id']} {a['symbol']} {a['timeframe']}")
    lines += ["",*["- "+x for x in i["notes"]],""]
    return lines

def study_summary(r):
    c=r["counts"];lines=["# Phase 19D.3.1 — local structure benchmark",
        f"{r['start']} — {r['end']}; dataset {r['dataset_id']}; {len(r['symbols'])} assets.",
        f"Primary grid {c['primary_rows']} observations; archive-label grid {c['legacy_archived_rows']}; exact legacy subset of primary {c['legacy_primary_subset_rows']}.",
        f"Verified {r['integrity']['anchors_verified']} distinct price anchors; {c['full_15m_states']} timeline classifications.",
        "All market outcomes are price diagnostics, before costs, ATR-normalized values are not trade R.",""]
    for h in ("6","12","24"):
        a=r["market"][h]["all"];lines += [f"## {h}h outcomes"+(" (primary)" if h=="6" else " (sensitivity)"),
            "| Candidate state | N | Signed ATR mean | Hit | MFE / MAE ATR | Future efficiency | Close containment | Extreme containment |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for s,g in a["candidate"].items():
            lines.append(f"| {s} | {g['n']} | {f(g['mean_signed_atr'])} | {pc(g['direction_hit'])} | {f(g['mean_favorable_excursion_atr'])} / {f(g['mean_adverse_excursion_atr'])} | {f(g['mean_forward_efficiency'])} | {pc(g['close_containment_fraction'])} | {pc(g['extreme_containment_fraction'])} |")
        lines += ["","Trend confirmation relative to simple efficiency/displacement comparator:",
                  "| Reference direction | All signed ATR | Confirmed n / mean | Unconfirmed n / mean | Increment ATR |","|---|---:|---:|---:|---:|"]
        for s,g in a["trend_increment"].items():
            y,n=g["confirmed"],g["unconfirmed"]
            lines.append(f"| {s} | {f(a['simple_reference'][s]['mean_signed_atr'])} | {y['n']} / {f(y['mean_signed_atr'])} | {n['n']} / {f(n['mean_signed_atr'])} | {f(d(y['mean_signed_atr'],n['mean_signed_atr']))} |")
        lines += ["","Frozen-bound edge diagnostics (ambiguous and unresolved are not successes):",
                  "| Cohort | Eligible edge n | Midpoint first | Bound break first | Ambiguous | Unresolved |","|---|---:|---:|---:|---:|---:|"]
        for k,g in a["edge_cohorts"].items():
            e=g["edge_counts"]
            lines.append(f"| {k} | {g['edge_n']} | {pc(g['midpoint_first_fraction_all_including_ambiguous'])} | {e.get('bound_break_first',0)} | {e.get('ambiguous',0)} | {e.get('unresolved',0)} |")
        lines.append("")
    lines+=["## Weekly resampling, primary (descriptive ranges)"]
    for k,v in r["weekly_resampling_6h"]["intervals"].items():lines.append(f"- {k}: {interval(v)} ({v['valid_resamples']} draws); edge increments are fractions, trend increments ATR units.")
    lines += ["","## Matched legacy comparison (6h; archive-selected sample, not unrestricted population)",
              "| Legacy state | N | Signed ATR mean | Reclassified into candidate states |","|---|---:|---:|---|"]
    a=r["market"]["6"]["legacy_archive_grid"]
    for k,g in a["legacy"].items():lines.append(f"| {k} | {g['n']} | {f(g['mean_signed_atr'])} | {a['legacy_cross_tab'][k]} |")
    lines += ["","| Candidate state at same archived timestamps | N | Signed ATR mean |","|---|---:|---:|"]
    for k,g in a["candidate"].items():lines.append(f"| {k} | {g['n']} | {f(g['mean_signed_atr'])} |")
    lines+=["","## Primary outcome by quarter","| Quarter | Uptrend n / signed ATR | Downtrend n / signed ATR | Range n / edge n / midpoint first | Chop n | Transition n |","|---|---:|---:|---:|---:|---:|"]
    for k,v in r["quarters_6h"].items():
        a=v["candidate"];u,b,q=a["uptrend"],a["downtrend"],a["range"]
        lines.append(f"| {k} | {u['n']} / {f(u['mean_signed_atr'])} | {b['n']} / {f(b['mean_signed_atr'])} | {q['n']} / {q['edge_n']} / {pc(q['midpoint_first_fraction_all_including_ambiguous'])} | {a['chop']['n']} | {a['transition']['n']} |")
    lines += ["","## C1 fixed-horizon D1 event attribution (net event R)","| New state | N | 6h mean R | 12h mean R |","|---|---:|---:|---:|"]
    for k,g in r["C1_attribution"]["state"].items():lines.append(f"| {k} | {g['n']} | {f(g['6']['mean_net_event_r'])} | {f(g['12']['mean_net_event_r'])} |")
    lines += ["","## Annual #91 observed position attribution","| New state | N | Observed net PnL | Mean realized R |","|---|---:|---:|---:|"]
    for k,g in r["annual_attribution"]["state"].items():lines.append(f"| {k} | {g['n']} | {f(g['observed_net_pnl'],2)} | {f(g['mean_realized_r'])} |")
    lines += ["", "## Limitations",*["- "+x for x in r["limitations"]],""]
    return lines

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--inventory",type=Path,required=True);p.add_argument("--study",type=Path)
    p.add_argument("--git-head",required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--failure",default="")
    a=p.parse_args()
    iraw=a.inventory.read_bytes();i=json.loads(iraw)
    if i.get("ok") is not True or i.get("version")!="phase19d3_inventory_v1":raise ValueError("invalid inventory")
    contents={"inventory.json":iraw};lines=inventory_summary(i);status="inventory_only"
    directory=Path(__file__).resolve().parent
    ref=json.loads((directory/"reference.json").read_bytes())
    if a.study:
        b=a.study.read_bytes();r=json.loads(b)
        if r.get("ok") is not True or r.get("version")!="phase19d3_structure_v1" or r["source_hashes"]!=ref["source_hashes"]:raise ValueError("invalid study or reference mismatch")
        c=r["counts"]
        expected=len(ref["symbols"])*((ref["end"]-86400-ref["start"])//21600+1)
        if c["primary_rows"]!=expected or r["integrity"]["anchors_verified"]!=len(ref["anchors"]) or c["C1_matched_entries"]!=len(ref["C1_D1_events"]) or c["annual_entries"]!=len(ref["annual_positions"]):raise ValueError("count mismatch")
        contents["report.json"]=b;lines+=study_summary(r);status="complete"
    else:lines += ["# D3.1 did not complete",a.failure or "Benchmark not run; no conclusions.", ""]
    lines += ["",f"Git HEAD: {a.git_head}",f"Package status: {status}",""]
    contents["summary.md"]="\n".join(lines).encode()
    manifest={"version":"phase19d3_results_v1","status":status,"git_head":a.git_head,"reference_hash":hashlib.sha256((directory/"reference.json").read_bytes()).hexdigest(),
              "package_files":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.iterdir()) if p.is_file() and p.name!="SHA256SUMS"},
              "files":[{"path":k,"bytes":len(v),"sha256":hashlib.sha256(v).hexdigest()} for k,v in contents.items()]}
    with zipfile.ZipFile(a.out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for k,v in contents.items():z.writestr(k,v)
        z.writestr("manifest.json",json.dumps(manifest,indent=2))
    print(contents["summary.md"].decode());print("Result archive",a.out,a.out.stat().st_size,"bytes")
if __name__=="__main__":main()
