#!/usr/bin/env python3
"""Proposal-only replay on the original compact Run 111; not an execution backtest.
Run with --app-dir pointing at patched services/backtest-engine/app.
The saved report is supplied; staging does not need to repeat this replay.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib,json
from pathlib import Path
import sys
from types import SimpleNamespace
from zipfile import ZipFile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--app-dir",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    a=parser.parse_args()
    sys.path.insert(0,str(a.app_dir.resolve()))
    from strategies.tradetower_portfolio_v21 import range_retest as R, range_edge as E
    from strategies.tradetower_portfolio_v2 import core as C
    import tradetower_compact_phase19e35 as audit
    pending={};retest=Counter();edge=Counter();edge_month=Counter()
    seeds=0;retest_candidates=[];edge_candidates=[];hourly=0;observations=0
    with ZipFile(a.archive) as z:
        manifest=json.loads(z.read("research_manifest.json"))
        for m in manifest["files"]:
            h=hashlib.sha256();size=0
            with z.open(m["path"]) as fh:
                for b in iter(lambda:fh.read(1<<20),b""):h.update(b);size+=len(b)
            if h.hexdigest()!=m["sha256"] or size!=m["bytes"]:raise ValueError("Manifest mismatch "+m["path"])
        diag=json.loads(z.read("run_111/diagnostics.json"))
        assert diag["ledger"]["reconciled"] and not diag["model_telemetry_issues"]
        assert diag["config"]["v21_range_mode"]=="sweep_reclaim"
        for line in z.open("run_111/data/logs_compact.ndjson"):
            row=json.loads(line)
            if row["event_type"]!="CYCLE_DECISIONS":continue
            data=row["details_json"];t=datetime.fromisoformat(data["timestamp"])
            if t.minute or t.second or t.microsecond:continue
            hourly+=1
            for x in data["decisions"]:
                observations+=1
                symbol=x["symbol"];v=x["v2"];seed=pending.pop(symbol,None)
                if seed:
                    q=v.get("range_research") or {};m=v.get("regime_model") or {}
                    ok=(m.get("active_state")=="sideways" and v.get("regime")=="sideways" and
                        v.get("context",{}).get("subregime")=="confirmed_range" and not m.get("reset"))
                    b=q.get("trigger_ohlc")
                    bar=C.Bar(t-C.H,b["open"],b["high"],b["low"],b["close"]) if b else None
                    r=R.resolve(seed,t,bar,ok)
                    expected,plan=audit.retest_expected(seed,r,v,t)
                    assert expected==r["outcome"] and plan==r.get("plan")
                    retest[r["outcome"]]+=1
                    if r["outcome"]=="proposed":
                        retest_candidates.append(dict(setup_id=seed["setup_id"],time=t.isoformat(),plan=r["plan"]))
                if x["action"]=="enter" and v.get("sleeve")=="range_short":
                    pending[symbol]=R.seed_from_reference(SimpleNamespace(symbol=symbol,action="enter",debug={"v2":v}),t)
                    assert not audit.seed_issues(pending[symbol],symbol,t,diag["model_sha256"])
                    seeds+=1
                if x["reason"]==E.NO_SWEEP:
                    plan,e=E.extend({"reason":x["reason"]},v["range_research"])
                    expected=audit.edge_expected(v)
                    assert expected==(e["outcome"] if e else None)
                    if e:
                        edge[e["outcome"]]+=1
                        if e["outcome"]=="proposed":
                            errs=audit.edge_issues({**v,"plan":plan,"range_edge_research":e},t)
                            assert not errs,(symbol,t,errs)
                            edge_candidates.append(dict(setup_id=symbol+"|"+t.isoformat(),plan=plan))
                            edge_month[t.isoformat()[:7]]+=1
    assert (hourly,observations)==(8760,157680)
    result=dict(reference_run=111,manifest_members=len(manifest["files"]),model_sha256=diag["model_sha256"],
                hourly_cycles=hourly,symbol_observations=observations,reference_range_short_proposals=seeds,
                retest_outcomes=dict(retest),retest_pending=len(pending),retest_candidates=retest_candidates,
                edge_outcomes=dict(edge),additional_edge_proposals=len(edge_candidates),expected_combined_proposals=seeds+len(edge_candidates),
                edge_proposals_by_month=dict(edge_month),edge_candidates=edge_candidates,
                note="Proposal-only replay of existing market logs. No risk gates, limit fills, execution costs, equity, or simulated performance; not a separate backtest. New 2025 runs must independently establish coverage and identical shared reference proposals.")
    with a.out.open("x") as f:json.dump(result,f,indent=2);f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("edge_candidates","retest_candidates")},indent=2))

if __name__=="__main__":main()
