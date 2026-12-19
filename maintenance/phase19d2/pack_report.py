#!/usr/bin/env python3
"""Package a completed, compact macro study report."""
from pathlib import Path
import argparse
import hashlib
import json
import zipfile

def f(v, n=3):
    return "—" if v is None else f"{v:+.{n}f}"

def pc(v):
    return "—" if v is None else f"{v:.1%}"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path)
    p.add_argument("destination",type=Path)
    args=p.parse_args()
    raw=args.report.read_bytes();r=json.loads(raw)
    if r.get("ok") is not True or r.get("version")!="phase19d2_crypto_macro_v1":
        raise ValueError("Incomplete or unsupported study")
    c=r["counts"]
    lines=["# Phase 19D.2 — independent crypto market context",
           f"Dataset #{r['dataset_id']}; {r['start_time']} to {r['end_time']}",
           f"{len(r['symbols'])} assets; {c['4h_states']} 4h states; {c['daily_evaluation_points']} common daily observations.",
           f"Verified {r['integrity']['unique_4h_price_anchors_verified']} unique archived 4h price anchors.",
           "All market returns and scores below are noncompounded price measures in percentage points, before costs. They are not portfolio P&L.",
           ""]
    for h in ("24","12","72"):
        s=r["market_evaluation"][h];a=s["full_year"]
        lines += [f"## {h}h forward market outcome"+(" (primary)" if h=="24" else " (sensitivity)"),
                  f"No macro: unconditional mean alt-basket return {f(a['no_macro_unconditional']['alt_mean_pct'])}%.",
                  "| Model | Known days | Directional coverage | Bull days / mean % | Bear days / mean % | Neutral days / mean % | Directional signed mean % | Hit fraction | Neutral-zero score % |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for m,d in a["models"].items():
            columns=[f"{d['states'][k]['n']} / {f(d['states'][k]['alt_mean_pct'])}" for k in ("bullish","bearish","neutral")]
            lines.append(f"| {m} | {d['known_n']} | {pc(d['directional_coverage'])} | "+" | ".join(columns)+f" | {f(d['mean_signed_pct_directional'])} | {pc(d['direction_hit_fraction'])} | {f(d['mean_signed_score_pct_known_dates_neutral_zero'])} |")
        common=a["common_dates_with_slow_comparator"]
        lines += ["",f"Common dates with BTC30 comparator: {common['n']}; common-date scores: "+", ".join(f"{m}: {f(d['mean_signed_score_pct_known_dates_neutral_zero'])}%" for m,d in common["models"].items())+".",
                  "", "| BTC7 sign | Confirmed days / signed % | Unconfirmed days / signed % | Increment % | Weekly resample range % |",
                  "|---|---:|---:|---:|---:|"]
        for side,d in a["confirmation_increment"].items():
            ci=s["weekly_resampling"]["intervals"]["confirmed_minus_unconfirmed_"+side]
            lines.append(f"| {side} | {d['confirmed_n']} / {f(d['confirmed_mean_signed_pct'])} | {d['unconfirmed_n']} / {f(d['unconfirmed_mean_signed_pct'])} | {f(d['difference_pct'])} | [{f(ci['p025'])}, {f(ci['p975'])}] |")
        ci=s["weekly_resampling"]["intervals"]["paired_neutral_zero_score_delta"]
        lines += [f"Paired neutral-zero score delta vs BTC7: {f(a['paired_neutral_zero_score_delta_vs_btc7_pct'])}%; weekly range [{f(ci['p025'])}, {f(ci['p975'])}].",""]
    lines += ["## Quarterly 24h diagnosis", "| Quarter | Bull n / mean % | Bear n / mean % | Neutral n / mean % | Confirmed directional signed % | Increment vs unconfirmed % |","|---|---:|---:|---:|---:|---:|"]
    for q,a in r["market_evaluation"]["24"]["quarters"].items():
        d=a["models"]["btc7_breadth7"]
        cells=[f"{d['states'][k]['n']} / {f(d['states'][k]['alt_mean_pct'])}" for k in ("bullish","bearish","neutral")]
        lines.append(f"| {q} | "+" | ".join(cells)+f" | {f(d['mean_signed_pct_directional'])} | {f(a['confirmation_increment']['both']['difference_pct'])} |")
    t=r["state_timeline_stats"]
    lines += ["",f"4h states: {t['four_hour_counts']}; transitions: {t['transitions']}; median episode: {t['median_episode_hours']} hours.",
              "", "## C1 matched fixed-horizon events (D1, net R)", "| Alignment | N | 6h mean R | 12h mean R | 6h delta vs same-time coin (R) | 12h delta vs same-time coin (R) |","|---|---:|---:|---:|---:|---:|"]
    c1=r["C1_D1_conditional_event_stats"]
    for k,d in [("all",c1["all"]),*c1["macro_alignment"].items()]:
        lines.append(f"| {k} | {d['n']} | {f(d['6']['mean_signal_r'])} | {f(d['12']['mean_signal_r'])} | {f(d['6']['signal_minus_same_time_coin_r'])} | {f(d['12']['signal_minus_same_time_coin_r'])} |")
    lines += ["","## Annual run #91 observed closed-position attribution", "| Alignment | N | Net PnL sum | Mean realized R | Win fraction |","|---|---:|---:|---:|---:|"]
    a=r["annual_91_conditional_ledger_stats"]
    for k,d in [("all",a["all"]),*a["macro_alignment"].items()]:
        lines.append(f"| {k} | {d['n']} | {f(d['net_pnl_sum_observed'],2)} | {f(d['mean_realized_r'])} | {pc(d['win_fraction'])} |")
    lines += ["", "## Descriptive research flags (not activation gates)"]
    for k,v in r["primary_descriptive_flags_not_acceptance_gate"].items():
        lines.append(f"- {k}: {'yes' if v else 'no'}")
    lines += ["","## Limitations",*["- "+x for x in r["limitations"]],""]
    summary="\n".join(lines).encode()
    contents={"report.json":raw,"summary.md":summary}
    manifest={"version":r["version"],"source_hashes":r["source_hashes"],"files":[{"path":k,"bytes":len(v),"sha256":hashlib.sha256(v).hexdigest()} for k,v in contents.items()]}
    with zipfile.ZipFile(args.destination,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for k,v in contents.items():z.writestr(k,v)
        z.writestr("manifest.json",json.dumps(manifest,indent=2))
    print(summary.decode(),end="")
    print(f"Result archive: {args.destination} ({args.destination.stat().st_size:,} bytes)")

if __name__=="__main__":
    main()
