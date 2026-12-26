#!/usr/bin/env python3
"""Lightweight TradeTower raw Export ZIP reader (all sleeves and date windows).
Example: python3 tradetower_portfolio_metrics.py run120.zip run121.zip --out results.json
No engine connection, no decompression to disk, no large decision-log parsing.
Checks manifest hashes/row counts for the five consumed members only.
Adds per-sleeve exit paths, excursions and realized tail losses.
"""
import argparse
import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def obj(value):
    return json.loads(value) if isinstance(value, str) else value or {}


def utc(value):
    t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def number(value):
    result = float(value)
    require(math.isfinite(result), "Nonfinite ledger value")
    return result


def near(a, b):
    return abs(float(a) - float(b)) <= 0.011


def metrics(rows):
    nets = [p["net"] for p in rows]
    wins = math.fsum(x for x in nets if x > 0)
    losses = -math.fsum(x for x in nets if x < 0)
    net, fees = math.fsum(nets), math.fsum(p["fee"] for p in rows)
    rr = [p["r"] for p in rows if p["r"] is not None]
    return dict(positions=len(rows), net_pnl=round(net, 4), gross_pnl=round(net + fees, 4),
                fees=round(fees, 4), winning_pnl=round(wins, 4), losing_pnl_abs=round(losses, 4),
                position_pf=round(wins / losses, 6) if losses else None,
                win_rate_pct=round(100 * sum(x > 0 for x in nets) / len(rows), 4) if rows else None,
                mean_net_r=round(statistics.fmean(rr), 6) if rr else None,
                r_samples=len(rr))


def group(rows, field):
    groups = defaultdict(list)
    for p in rows:
        groups[p[field]].append(p)
    return {k: metrics(v) for k, v in sorted(groups.items())}


def path_stats(rows):
    def median(key, subset=rows):
        values=[r[key] for r in subset if r[key] is not None]
        return round(statistics.median(values),6) if values else None
    direct=[r for r in rows if r["outcome"]=="direct_stop"]
    winners=[r for r in rows if r["net"]>0]
    tail=[r for r in rows if r["r"] is not None and r["r"] < -1.25]
    by_path=group(rows,"outcome")
    by_execution=group(rows,"execution")
    return dict(**metrics(rows), observed_excursions=sum(r["mfe"] is not None and r["mae"] is not None for r in rows),
                median_mae_r=median("mae"), median_mfe_r=median("mfe"), median_hold_hours=median("hold"),
                median_stop_atr=median("stop_atr"), median_direct_stop_mfe_r=median("mfe",direct),
                direct_stop_count=len(direct), direct_stop_mfe_ge_half_r=sum(r["mfe"] is not None and r["mfe"]>=0.5 for r in direct),
                winners_mae_le_minus_half_r=sum(r["mae"] is not None and r["mae"]<=-0.5 for r in winners),
                below_minus_1_25r=len(tail), below_minus_1_5r=sum(r["r"]<-1.5 for r in tail),
                below_minus_2r=sum(r["r"]<-2 for r in tail), tail_pnl=round(sum(r["net"] for r in tail),4),
                worst_net_r=min((r["r"] for r in rows if r["r"] is not None),default=None),
                outcomes=by_path, execution=by_execution,
                worst_positions=[{k:r[k] for k in ("position_id","symbol","entry","exit","r","net","mfe","mae","stop_atr","execution","outcome","profile")} for r in sorted(tail,key=lambda r:r["r"])[:10]])


def analyze(path):
    with ZipFile(path) as z:
        require(len(z.namelist()) == len(set(z.namelist())), "Duplicate ZIP member")
        require("manifest.json" in z.namelist(), "Use the original Export ZIP, not a prior compact package")
        manifest = json.loads(z.read("manifest.json"))
        require(manifest.get("complete"), "Export is not marked complete")
        files = {item["path"]: item for item in manifest["files"]}
        require(len(files) == len(manifest["files"]), "Duplicate manifest path")

        def rows(name):
            item = files[name]
            h, size, count = hashlib.sha256(), 0, 0
            with z.open(name) as f:
                for line in f:
                    h.update(line)
                    size += len(line)
                    count += 1
                    yield json.loads(line)
            require(h.hexdigest() == item["sha256"] and size == item["bytes"] and count == item["rows"],
                    f"Member verification failed: {name}")

        raw = z.read("run.json")
        require(hashlib.sha256(raw).hexdigest() == files["run.json"]["sha256"] and len(raw) == files["run.json"]["bytes"], "run.json integrity failure")
        run = json.loads(raw)
        rid = run["run_id"]
        require(str(rid) == str(manifest["run_id"]) and run["status"] == "completed", "Not a completed matched run")
        cfg = obj(run["config_json"])
        positions, ids = [], {}
        for p in rows("data/positions.ndjson"):
            require(p["run_id"] == rid and p["status"] == "closed" and p["position_id"] not in ids,
                    "Nonclosed, duplicate or mismatched position")
            m = obj(p.get("metadata_json"))
            v = obj(obj(m.get("debug")).get("v2"))
            model = obj(v.get("regime_model"))
            e = number(p["entry_price"])
            stop = m.get("original_stop", m.get("initial_stop"))
            q = m.get("original_qty")
            risk = abs(e - number(stop)) * abs(number(q)) if stop is not None and q is not None else None
            net, fee = number(p["realized_pnl"]), number(p["fees"])
            date = utc(v.get("decision_time") or p["entry_time"])
            exit_date = utc(p["exit_time"])
            iso = exit_date.isocalendar()
            rec = dict(net=net, fee=fee, r=net / risk if risk and risk > 1e-12 else None,
                       sleeve=str(v.get("sleeve") or "unknown"),
                       state=str(model.get("active_state") or "unknown"),
                       month=date.strftime("%Y-%m"),
                       quarter=f"{date.year}-Q{(date.month-1)//3+1}",
                       exit_week=f"{iso.year}-W{iso.week:02d}")
            path_data=obj(m.get("research_path"))
            observed=path_data.get("observation_count",0)>0
            atr=obj(v.get("context")).get("atr1h")
            def excursion(key):
                value=path_data.get(key)
                return number(value) if observed and value is not None else None
            rec.update(position_id=p["position_id"],symbol=p["symbol"],entry=p["entry_time"],exit=p["exit_time"],
                       hold=(exit_date-utc(p["entry_time"])).total_seconds()/3600,
                       mae=excursion("mae_r"),mfe=excursion("mfe_r"),
                       stop_atr=abs(e-number(stop))/number(atr) if atr and atr>0 and stop is not None else None,
                       exit_reason=p["exit_reason"],outcome="other",execution="unknown",
                       profile=obj(v.get("management")).get("profile") or
                         obj(cfg.get("v21_sleeve_management")).get(rec["sleeve"]) or
                         (cfg.get("v21_trend_management","fixed") if rec["sleeve"].startswith("trend_") else "fixed"),
                       exit_month=exit_date.strftime("%Y-%m"))
            ids[p["position_id"]] = rec
            positions.append(rec)

        ledger = defaultdict(lambda: [0., 0., 0.])
        legs, seen = 0, set()
        leg_roles=defaultdict(set)
        for p in rows("data/exit_legs.ndjson"):
            require(p["run_id"] == rid and p["position_id"] in ids and p["trade_id"] not in seen, "Mismatched or duplicate exit leg")
            seen.add(p["trade_id"])
            l = ledger[p["position_id"]]
            l[0] += number(p["net_pnl"])
            l[1] += number(p["fees"])
            l[2] += number(p["gross_pnl"])
            leg_roles[p["position_id"]].add(p["exit_reason"])
            legs += 1
        require(legs == run["total_trades"], "Exit leg count mismatch")
        for pid, p in ids.items():
            require(pid in ledger and near(ledger[pid][0], p["net"]) and near(ledger[pid][1], p["fee"])
                    and near(ledger[pid][2], p["net"] + p["fee"]), f"Position ledger mismatch: {pid}")
        for pid, rec in ids.items():
            roles=leg_roles[pid]
            if rec["exit_reason"]=="STOP_LOSS":
                rec["outcome"]="tp1_tp2_then_stop" if "TP2" in roles else "tp1_then_stop" if "TP1" in roles else "direct_stop"
            elif rec["exit_reason"]=="TP3":rec["outcome"]="full_tp3" if {"TP1","TP2"}.issubset(roles) else "tp3_other"
            else:rec["outcome"]=str(rec["exit_reason"] or "other")
        closed_events=set()
        for e in rows("data/position_events.ndjson"):
            require(e["run_id"]==rid and e["position_id"] in ids,"Mismatched lifecycle record")
            if e["event_type"]!="POSITION_CLOSED":continue
            pid=e["position_id"]
            require(pid not in closed_events,"Duplicate closing event")
            closed_events.add(pid)
            model=obj(obj(e.get("details_json")).get("fill_model"))
            ids[pid]["execution"]=str(model.get("action") or e.get("reason") or "unknown")
        # Some older exports may not have lifecycle events for every position.
        grouped=defaultdict(list)
        for rec in positions:grouped[rec["sleeve"]].append(rec)
        exit_study={s:path_stats(rs) for s,rs in sorted(grouped.items())}
        result = metrics(positions)
        capital = number(run["starting_capital"])
        require(capital > 0 and near(result["net_pnl"], run["net_pnl"]) and near(result["gross_pnl"], run["gross_pnl"])
                and near(capital + result["net_pnl"], run["final_equity"]), "Run ledger mismatch")
        peak = capital
        dd = 0.
        points = 0
        first = last = previous = None
        final = None
        maximum_gap_seconds = 0.
        monthly_equity = {}
        for p in rows("data/equity_curve.ndjson"):
            require(p["run_id"] == rid, "Mismatched equity record")
            t, e = utc(p["timestamp"]), number(p["equity"])
            if last is not None:
                require(t > last, "Equity timestamps not strictly increasing")
                maximum_gap_seconds = max(maximum_gap_seconds, (t - last).total_seconds())
            first, previous, last, final = first or t, last, t, e
            points += 1
            peak = max(peak, e)
            dd = max(dd, 100 * (peak - e) / peak)
            monthly_equity[t.strftime("%Y-%m")] = round(e, 4)
        require(points > 0 and near(final, run["final_equity"]) and near(dd, run["max_drawdown_pct"]), "Equity reconciliation failed")

        weekly = defaultdict(lambda: defaultdict(float))
        for p in positions:
            weekly[p["exit_week"]][p["sleeve"]] += p["net"]
        config_public = {k: cfg.get(k) for k in ("dataset_id", "data_mode", "strategy_name", "strategy_version", "symbols",
                         "v2_model_sha256", "v2_sleeve", "v2_btc_alignment", "v2_compression_enabled", "v21_range_mode",
                         "v21_trend_long_mode", "v21_trend_management", "v21_sleeve_management", "v21_management_contract", "stop_limit_max_reprice_attempts", "v21_entry_timeframe", "cycle_timeframe",
                         "risk_per_trade_pct", "max_cycles", "maker_fee_bps", "taker_fee_bps",
                         "entry_slippage_bps", "exit_slippage_bps")}
        return dict(run_id=rid, start_time=run["start_time"], end_time=run["end_time"], starting_capital=capital,
                    final_equity=final, net_return_pct=round(100*(final/capital-1),6), max_drawdown_pct=round(dd,6),
                    exit_legs=legs, **result, config=config_public,
                    config_sha256=hashlib.sha256(json.dumps(cfg,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
                    equity_points=points, equity_first=first.isoformat(), equity_last=last.isoformat(),
                    maximum_equity_gap_seconds=maximum_gap_seconds, ledger_check="pass", lifecycle_close_events=len(closed_events),
                    exit_study_by_sleeve=exit_study, months_by_final_exit=group(positions,"exit_month"),
                    by_sleeve=group(positions,"sleeve"), by_active_state=group(positions,"state"),
                    quarters_by_decision=group(positions,"quarter"), months_by_decision=group(positions,"month"),
                    month_end_recorded_equity=monthly_equity,
                    weekly_realized_pnl_by_sleeve={k:{s:round(n,4) for s,n in sorted(v.items())} for k,v in sorted(weekly.items())},
                    note="Whole-position net PF (null if no losses); position outcome assigned to decision date for monthly/quarterly tables. Weekly sleeve PnL grouped by final position exit, not mark-to-market or exact daily leg PnL. Excursions use original-size price extremes, exclude entry candle, may include closing candle beyond actual exit, and do not establish intrabar ordering or counterfactual fills. Verified run, positions, exit legs, position events and equity members only; no log/proposal audit, model parity proof, added funding, replay or prespecified config check. Actual saved window shown.")


def main():
    pa = argparse.ArgumentParser(description=__doc__)
    pa.add_argument("archives", nargs="+", type=Path)
    pa.add_argument("--out", type=Path)
    a = pa.parse_args()
    reports = [analyze(path) for path in a.archives]
    require(len({r["run_id"] for r in reports}) == len(reports), "Duplicate run IDs")
    data = json.dumps(reports, indent=2, allow_nan=False) + "\n"
    if a.out:
        with a.out.open("x", encoding="utf-8") as f:
            f.write(data)
        print(f"Saved {a.out} ({a.out.stat().st_size:,} bytes)")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
