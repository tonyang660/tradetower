#!/usr/bin/env python3
"""Compact, integrity-checked Phase 19D.3.2 result ZIP."""
import argparse,hashlib,json,zipfile
from pathlib import Path
def f(v,n=3):return "—" if v is None else f"{v:+.{n}f}"
def pc(v):return "—" if v is None else f"{v:.1%}"
def interval(x):return "["+f(x["p025"])+", "+f(x["p975"])+"]"
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("report",type=Path);a.add_argument("out",type=Path);a.add_argument("--git-head",required=True);args=a.parse_args()
    d=Path(__file__).resolve().parent; p=json.loads((d/"protocol.json").read_bytes());raw=args.report.read_bytes();r=json.loads(raw)
    if r.get("ok") is not True or r.get("version")!="phase19d32_validation_v1" or r["protocol"]!=p:raise ValueError("invalid or mismatched validation report")
    c=r["counts"]
    if c!={"primary_rows":p["sample"]["n_rows"],"times":p["sample"]["n_times"],"full_15m_states":p["sample"]["n_15m_states"],"4h_states":p["sample"]["n_4h_context_states"]} or r["integrity"]["cross_timeframe_closes"]!=p["sample"]["n_4h_cross_checks"]:raise ValueError("integrity count mismatch")
    lines=["# Phase 19D.3.2 — frozen local structure pass-forward",
        f"{p['start']} to {p['end']} exclusive; dataset {p['dataset_id']}; 18 assets.",
        f"Role: {p['role']}. {c['primary_rows']} observations; {c['full_15m_states']} local states; {c['4h_states']} macro states; {r['integrity']['cross_timeframe_closes']} verified cross-timeframe closes.",
        f"Catalog rows observed: {r['catalog_check']['catalog_rows']}; no explicit overlap; ambiguous intervals {len(r['catalog_check']['ambiguous_intervals_before_window_end'])}.",
        "Price outcomes before costs; ATR units not trade R. No entry, order or portfolio simulation. 2025 is development, not validation.",""]
    for h in ("6","12","24"):
        a0=p["development_summary"][h];a1=r["market"][h];a=a1["all"]
        lines += [f"## {h}h outcomes"+(" (primary)" if h=="6" else " (sensitivity)"),
            "| State | 2025 n | 2026Q2 n | 2025 signed ATR | 2026Q2 signed ATR | Hit | MFE / MAE ATR | Close containment |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for k,v in a["candidate"].items():
            old=a0["candidate"][k];lines.append(f"| {k} | {old['n']} | {v['n']} | {f(old['mean_signed_atr'])} | {f(v['mean_signed_atr'])} | {pc(v['direction_hit'])} | {f(v['mean_favorable_excursion_atr'])}/{f(v['mean_adverse_excursion_atr'])} | {pc(v['close_containment_fraction'])} |")
        lines += ["","| Candidate direction | Weeks | Signed return % | Same-time peers % | Peer increment pp | Unconditional same side % |",
                  "|---|---:|---:|---:|---:|---:|"]
        for k,v in a1["directional_candidate"].items():
            lines.append(f"| {k} | {v['weeks']} | {f(v['mean_signed_pct'])} | {f(v['mean_same_time_peer_signed_pct'])} | {f(v['mean_peer_increment_pp'])} | {f(v['unconditional_same_side_mean_pct'])} |")
        lines += ["","| Reference direction | Simple signed ATR | Candidate confirmed n / signed ATR | Rejected n / signed ATR |",
                  "|---|---:|---:|---:|"]
        for k,g in a["trend_increment"].items():
            y,n=g["confirmed"],g["unconfirmed"];lines.append(f"| {k} | {f(a['simple_reference'][k]['mean_signed_atr'])} | {y['n']} / {f(y['mean_signed_atr'])} | {n['n']} / {f(n['mean_signed_atr'])} |")
        lines += ["","| Edge cohort | 2025 n / midpoint first | 2026Q2 n / midpoint first | Bound break / ambiguous / unresolved (2026Q2) |",
                  "|---|---:|---:|---:|"]
        for k,v in a["edge_cohorts"].items():
            old=a0["edge_cohorts"][k];e=v["edge_counts"];lines.append(f"| {k} | {old['edge_n']} / {pc(old['midpoint_first_fraction_all_including_ambiguous'])} | {v['edge_n']} / {pc(v['midpoint_first_fraction_all_including_ambiguous'])} | {e.get('bound_break_first',0)} / {e.get('ambiguous',0)} / {e.get('unresolved',0)} |")
        lines += ["","Geometry-standardized improvement (candidate vs nonrange, conditional on common support):",
                  "| Edge | Range edge n | Matched n | Matching coverage | Matched weeks | Increment pp | Coverage review |",
                  "|---|---:|---:|---:|---:|---:|---|"]
        for k,v in a1["geometry_matched"].items():
            inc=v["standardized_increment_fraction"]
            lines.append(f"| {k} | {v['range_edge_n']} | {v['matched_range_n']} | {pc(v['matched_coverage'])} | {v['matched_range_weeks']} | {f(100*inc if inc is not None else None)} | {'sufficient for review' if v['coverage_review_sufficient'] else 'sparse/insufficient'} |")
        lines.append("")
    lines+=["## Primary 6h calendar-week resampling (descriptive)",
        f"Validation clusters: {r['validation_weekly_resampling_6h']['weeks']}; 2000 draws.",
        "| Diagnostic | 2.5% / 97.5% range | Valid draws |","|---|---:|---:|"]
    for k,v in r["validation_weekly_resampling_6h"]["intervals"].items():
        lines.append(f"| {k} | {interval(v)} | {v['valid']} |")
    lines+=["","Frozen D3.1 increments:"]
    for k,v in r["frozen_weekly_resampling_6h"]["intervals"].items():lines.append(f"- {k}: {interval(v)} ({v['valid_resamples']} draws)")
    lines+=["","## 6h monthly and descriptive macro partitions",
             "| Cohort | Uptrend n / signed ATR | Downtrend n / signed ATR | Range n | Lower midpoint-first | Upper midpoint-first |","|---|---:|---:|---:|---:|---:|"]
    for g in ("monthly_6h","macro_6h"):
        for k,v in r[g].items():
            u,b,q=[v["candidate"][s] for s in ("uptrend","downtrend","range")];e=v["edge_cohorts"]
            lines.append(f"| {k} | {u['n']} / {f(u['mean_signed_atr'])} | {b['n']} / {f(b['mean_signed_atr'])} | {q['n']} | {pc(e['range_lower']['midpoint_first_fraction_all_including_ambiguous'])} | {pc(e['range_upper']['midpoint_first_fraction_all_including_ambiguous'])} |")
    lines+=["","## Limitations",*["- "+x for x in r["limitations"]],"",f"Git HEAD: {args.git_head}",""]
    summary="\n".join(lines).encode("utf-8")
    contents={"report.json":raw,"summary.md":summary}
    manifest={"version":"phase19d32_results_v1","status":"complete","git_head":args.git_head,"protocol_hash":hashlib.sha256((d/"protocol.json").read_bytes()).hexdigest(),
              "package_files":{x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in sorted(d.iterdir()) if x.is_file() and x.name!="SHA256SUMS"},
              "files":[{"path":k,"bytes":len(v),"sha256":hashlib.sha256(v).hexdigest()} for k,v in contents.items()]}
    with zipfile.ZipFile(args.out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for k,v in contents.items():z.writestr(k,v)
        z.writestr("manifest.json",json.dumps(manifest,indent=2))
    print(summary.decode());print("Result archive",args.out,args.out.stat().st_size,"bytes")
if __name__=="__main__":main()
