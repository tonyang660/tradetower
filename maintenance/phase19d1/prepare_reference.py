#!/usr/bin/env python3
"""Extract C1-style filled-entry decision references from a validated compact ZIP.
No strategy performance is recalculated here; no candle histories are embedded.
"""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import zipfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(path, run_id):
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("research_manifest.json"))
        if manifest.get("mode") != "compact_research":
            raise ValueError("Require compact_research (not summary-only)")
        members = {r["path"]: r for r in manifest["files"]}
        if len(members) != len(manifest["files"]) or len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("Duplicate archive members")
        for name, item in members.items():
            data = z.read(name)
            if len(data) != item["bytes"] or sha(data) != item["sha256"]:
                raise ValueError(f"Archive checksum mismatch: {name}")
        prefix = f"run_{run_id}/"
        def read(name):
            if prefix + name not in members:
                raise ValueError(f"Unmanifested or missing member: {name}")
            return z.read(prefix + name)
        r = json.loads(read("run.json"))
        config = r["config_json"]
        if r["status"] != "completed" or r["strategy_name"] != "tradetower_baseline_v1":
            raise ValueError("Require completed production-parity baseline")
        if config.get("research_experiment_enabled"):
            raise ValueError("Require unfiltered C1-style baseline")
        if config["cycle_timeframe"] != "5m" or config["data_mode"] != "local_historical_dataset":
            raise ValueError("Require local five-minute dataset")
        positions = [json.loads(line) for line in read("data/positions.ndjson").splitlines()]
        logs = [json.loads(line) for line in read("data/logs.ndjson").splitlines()]
        completed = [x["details_json"] for x in logs if x["event_type"] == "BACKTEST_COMPLETED"]
        if len(completed) != 1:
            raise ValueError("Completion record missing or duplicated")
        submit = {}
        marks = []
        for log in logs:
            detail = log["details_json"]
            if log["event_type"] == "ENTRY_ORDER_SUBMITTED":
                symbol, side = log["message"].split()[:2]
                key = (symbol, side, detail["cycle_index"])
                if key in submit:
                    raise ValueError(f"Duplicate submission {key}")
                submit[key] = detail
            elif log["event_type"] == "CYCLE_DECISIONS":
                marks.append([detail["snapshot"]["timestamp"], detail["snapshot"]["closes"]])
        events = []
        used = set()
        for p in positions:
            if p["status"] != "closed" or p["run_id"] != run_id:
                raise ValueError("Unclosed or mismatched position")
            meta = p["metadata_json"]
            debug = meta["debug"]
            signal = debug["strategy_signal"]
            snapshot = debug["market_snapshot_v2"]
            key = (p["symbol"], p["side"], debug["cycle_index"])
            if key not in submit or key in used:
                raise ValueError(f"Cannot uniquely reconcile position with entry submission: {key}")
            detail = submit[key]
            if detail["lookahead_guard"]["current_timestamp"] != debug["timestamp"]:
                raise ValueError(f"Decision timestamp mismatch: {key}")
            if signal.get("decision_side") != p["side"] or not signal.get("proposed_trade", {}).get("valid"):
                raise ValueError(f"Invalid archived signal: {key}")
            used.add(key)
            events.append({
                "position_id": p["position_id"], "symbol": p["symbol"], "side": p["side"],
                "decision_at": debug["timestamp"], "cycle_index": debug["cycle_index"],
                "regime": meta["regime"], "score": meta["score"],
                "planned_entry": detail["entry"], "planned_quantity": detail["quantity"],
                "entry_close": snapshot["timeframes"]["5m"]["latest"]["close"],
                "position_net": p["realized_pnl"],
            })
        if used != set(submit) or len(events) != len({x["position_id"] for x in events}):
            raise ValueError("Unfilled/duplicated submissions: study requires all submissions reconciled")
        total = math.fsum(float(x["position_net"]) for x in events)
        if abs(total - float(r["net_pnl"])) > 0.00001:
            raise ValueError("Position ledger does not reconcile to net P&L")
        if not marks or any(set(x[1]) != set(config["symbols"]) for x in marks):
            raise ValueError("Incomplete sampled market price anchors")
        if len({x[0] for x in marks}) != len(marks):
            raise ValueError("Duplicate sampled price anchor timestamps")
        return {
            "schema": "phase19d1_reference_v1", "run_id": run_id,
            "source_archive_sha256": sha(Path(path).read_bytes()),
            "source_members_sha256": {n: members[prefix+n]["sha256"] for n in ("run.json", "data/positions.ndjson", "data/logs.ndjson")},
            "config_sha256": sha(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()),
            "dataset_id": config["dataset_id"], "symbols": config["symbols"],
            "start_time": r["start_time"], "end_time": r["end_time"],
            "starting_capital": r["starting_capital"], "risk_per_trade_pct": config["risk_per_trade_pct"],
            "risk_max_leverage": config["risk_max_leverage"],
            "maker_fee_bps": config["maker_fee_bps"], "taker_fee_bps": config["taker_fee_bps"],
            "entry_slippage_bps": config["entry_slippage_bps"], "exit_slippage_bps": config["exit_slippage_bps"],
            "spread_bps": config["spread_bps"],
            "reference_summary": {"positions": len(events), "cycles": completed[0]["cycle_count"], "net_pnl": r["net_pnl"], "final_equity": r["final_equity"], "max_drawdown_pct": r["max_drawdown_pct"]},
            "events": sorted(events, key=lambda x: (x["decision_at"], x["symbol"], x["position_id"])),
            "sampled_closes": sorted(marks),
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--run-id", required=True, type=int)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    result = prepare(args.archive, args.run_id)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, separators=(",", ":"), allow_nan=False)
        f.write("\n")
    print(f"Verified {len(result['events'])} filled-entry records and {len(result['sampled_closes'])} market snapshot anchors")
