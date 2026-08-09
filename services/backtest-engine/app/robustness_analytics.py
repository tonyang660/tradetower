from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from math import isfinite
import random
from typing import Any

from db import get_conn


PHASE19B_ROBUSTNESS_VERSION = "phase19b_robustness_monte_carlo_v1"


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if isfinite(result) else default


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _quantile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = max(0.0, min(1.0, fraction)) * (len(ordered) - 1)
    lower = int(index)
    upper = min(len(ordered) - 1, lower + 1)
    weight = index - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _fetch_run(run_id: int) -> dict[str, Any] | None:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT row_to_json(r) FROM backtest_runs r WHERE run_id=%s", (run_id,))
        row = cur.fetchone()
        return row[0] if row else None


def _fetch_positions(run_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT row_to_json(p)
            FROM (
                SELECT * FROM backtest_positions
                WHERE run_id=%s AND status='closed'
                ORDER BY exit_time NULLS LAST, position_id
            ) p
            """,
            (run_id,),
        )
        return [row[0] for row in cur.fetchall()]


def _fetch_daily_equity(run_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT timestamp, equity
            FROM (
                SELECT DISTINCT ON ((timestamp AT TIME ZONE 'UTC')::date)
                    timestamp, equity
                FROM backtest_equity_curve
                WHERE run_id=%s
                ORDER BY ((timestamp AT TIME ZONE 'UTC')::date), timestamp DESC, ctid DESC
            ) daily
            ORDER BY timestamp
            """,
            (run_id,),
        )
        return [
            {"timestamp": row[0], "equity": float(row[1])}
            for row in cur.fetchall()
            if row[1] is not None
        ]


def _initial_risk(position: dict[str, Any]) -> float | None:
    metadata = _mapping(position.get("metadata_json"))
    entry = _number(position.get("entry_price"), _number(metadata.get("entry"), None))
    stop = _number(
        metadata.get("original_stop"),
        _number(metadata.get("initial_stop"), _number(position.get("stop_price"), None)),
    )
    quantity = _number(metadata.get("original_qty"), _number(position.get("size"), None))
    if entry is None or stop is None or quantity is None:
        return None
    risk = abs(entry - stop) * abs(quantity)
    return risk if risk > 1e-12 else None


def _score_components(position: dict[str, Any]) -> dict[str, float]:
    metadata = _mapping(position.get("metadata_json"))
    debug = _mapping(metadata.get("debug"))
    signal = _mapping(debug.get("strategy_signal"))
    raw = _mapping(signal.get("score_breakdown"))
    if not raw:
        raw = _mapping(_mapping(signal.get("score_result")).get("breakdown"))
    result: dict[str, float] = {}
    for key, value in raw.items():
        points = _number(_mapping(value).get("points") if isinstance(value, dict) else value, None)
        if points is not None:
            result[str(key)] = points
    return result


def _position_observations(positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for position in positions:
        metadata = _mapping(position.get("metadata_json"))
        net = _number(position.get("realized_pnl"), 0.0) or 0.0
        fees = abs(_number(position.get("fees"), 0.0) or 0.0)
        gross = net + fees
        initial_risk = _initial_risk(position)
        entry = _number(position.get("entry_price"), _number(metadata.get("entry"), 0.0)) or 0.0
        quantity = abs(_number(metadata.get("original_qty"), _number(position.get("size"), 0.0)) or 0.0)
        exit_time = _parse_time(position.get("exit_time"))
        rows.append({
            "position_id": position.get("position_id"),
            "exit_time": exit_time,
            "net_pnl": net,
            "gross_pnl": gross,
            "fees": fees,
            "initial_risk": initial_risk,
            "net_r": net / initial_risk if initial_risk else None,
            "gross_r": gross / initial_risk if initial_risk else None,
            "fee_r": fees / initial_risk if initial_risk else None,
            "round_trip_notional": 2.0 * abs(entry * quantity),
            "slippage_r_per_bps": (
                (2.0 * abs(entry * quantity) / 10000.0) / initial_risk
                if initial_risk else None
            ),
            "components": _score_components(position),
        })
    return rows


def _config_fingerprint(run: dict[str, Any]) -> dict[str, Any]:
    config = _mapping(run.get("config_json"))
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    digest = sha256(encoded).hexdigest()
    return {"sha256": digest, "short": digest[:12], "keys": len(config)}


def _daily_observations(
    run: dict[str, Any],
    daily_equity: list[dict[str, Any]],
    positions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    starting = _number(run.get("starting_capital"), 0.0) or 0.0
    costs: dict[str, dict[str, float]] = defaultdict(lambda: {"fees": 0.0, "turnover": 0.0})
    for position in positions:
        timestamp = position.get("exit_time")
        if not timestamp:
            continue
        key = timestamp.date().isoformat() if isinstance(timestamp, datetime) else str(timestamp)[:10]
        costs[key]["fees"] += float(position.get("fees") or 0.0)
        costs[key]["turnover"] += float(position.get("round_trip_notional") or 0.0)

    previous = starting
    rows = []
    for point in daily_equity:
        timestamp = _parse_time(point.get("timestamp"))
        equity = _number(point.get("equity"), None)
        if timestamp is None or equity is None or previous <= 0:
            if equity is not None:
                previous = equity
            continue
        key = timestamp.date().isoformat()
        day_cost = costs.get(key, {})
        rows.append({
            "date": key,
            "return": (equity - previous) / previous,
            "fee_ratio": float(day_cost.get("fees", 0.0)) / previous,
            "turnover_ratio": float(day_cost.get("turnover", 0.0)) / previous,
            "equity": equity,
        })
        previous = equity
    return rows


def _drawdown_stats(starting: float, daily: list[dict[str, Any]]) -> dict[str, Any]:
    values = [starting] + [float(row["equity"]) for row in daily]
    if not values or starting <= 0:
        return {"max_drawdown": None, "average_drawdown": None, "max_duration_days": 0, "current_duration_days": 0}
    peak = values[0]
    underwater = []
    duration = 0
    max_duration = 0
    recoveries = 0
    was_underwater = False
    for value in values[1:]:
        if value >= peak:
            if was_underwater:
                recoveries += 1
            peak = value
            duration = 0
            was_underwater = False
            underwater.append(0.0)
        else:
            duration += 1
            max_duration = max(max_duration, duration)
            was_underwater = True
            underwater.append((peak - value) / peak if peak else 0.0)
    positive = [value for value in underwater if value > 0]
    return {
        "max_drawdown": max(underwater, default=0.0),
        "average_drawdown": sum(positive) / len(positive) if positive else 0.0,
        "max_duration_days": max_duration,
        "current_duration_days": duration,
        "recoveries": recoveries,
    }


def _compounded(returns: list[float]) -> float:
    equity = 1.0
    for value in returns:
        equity *= max(1e-12, 1.0 + value)
    return equity - 1.0


def _rolling_windows(daily: list[dict[str, Any]]) -> list[dict[str, Any]]:
    returns = [float(row["return"]) for row in daily]
    result = []
    for window in (30, 60, 90):
        values = [_compounded(returns[index - window:index]) for index in range(window, len(returns) + 1)]
        result.append({
            "window_days": window,
            "samples": len(values),
            "latest_return": values[-1] if values else None,
            "average_return": sum(values) / len(values) if values else None,
            "best_return": max(values) if values else None,
            "worst_return": min(values) if values else None,
            "positive_window_rate": sum(1 for value in values if value > 0) / len(values) if values else None,
        })
    return result


def _monthly_returns(starting: float, daily: list[dict[str, Any]]) -> list[dict[str, Any]]:
    month_end: dict[str, float] = {}
    for row in daily:
        month_end[str(row["date"])[:7]] = float(row["equity"])
    previous = starting
    rows = []
    for month, equity in sorted(month_end.items()):
        rows.append({"month": month, "return": (equity - previous) / previous if previous else None, "ending_equity": equity})
        previous = equity
    return rows


def _loss_streak(observations: list[dict[str, Any]]) -> dict[str, Any]:
    current = 0
    maximum = 0
    streaks = []
    for row in observations:
        if float(row["net_pnl"]) < 0:
            current += 1
            maximum = max(maximum, current)
        elif current:
            streaks.append(current)
            current = 0
    if current:
        streaks.append(current)
    return {
        "max_consecutive_losses": maximum,
        "ending_consecutive_losses": current,
        "loss_streaks": len(streaks),
        "average_loss_streak": sum(streaks) / len(streaks) if streaks else 0.0,
    }


def _observed_summary(run: dict[str, Any], positions: list[dict[str, Any]], daily: list[dict[str, Any]]) -> dict[str, Any]:
    starting = _number(run.get("starting_capital"), 0.0) or 0.0
    final = _number(run.get("final_equity"), daily[-1]["equity"] if daily else starting) or starting
    days = max(1, len(daily))
    total_return = (final - starting) / starting if starting else None
    annualized_return = (
        (final / starting) ** (365.0 / days) - 1.0
        if starting > 0 and final > 0 and days > 0 else None
    )
    drawdown = _drawdown_stats(starting, daily)
    max_drawdown = drawdown.get("max_drawdown")
    net_r = [float(row["net_r"]) for row in positions if row.get("net_r") is not None]
    return {
        "starting_capital": starting,
        "final_equity": final,
        "return": total_return,
        "annualized_return": annualized_return,
        "calmar_ratio": annualized_return / max_drawdown if annualized_return is not None and max_drawdown else None,
        "gross_pnl": _number(run.get("gross_pnl"), sum(float(row["gross_pnl"]) for row in positions)),
        "net_pnl": _number(run.get("net_pnl"), sum(float(row["net_pnl"]) for row in positions)),
        "fees": sum(float(row["fees"]) for row in positions),
        "positions": len(positions),
        "daily_samples": len(daily),
        "average_position_r": sum(net_r) / len(net_r) if net_r else None,
        "drawdown": drawdown,
        "loss_streak": _loss_streak(positions),
    }


def _component_buckets(positions: list[dict[str, Any]]) -> dict[str, Any]:
    component_values: dict[str, list[tuple[float, dict[str, Any]]]] = defaultdict(list)
    for position in positions:
        for component, points in _mapping(position.get("components")).items():
            component_values[component].append((float(points), position))

    rows = []
    for component, values in sorted(component_values.items()):
        unique = sorted({points for points, _ in values})
        assignments: dict[str, list[tuple[float, dict[str, Any]]]] = defaultdict(list)
        if len(unique) <= 6:
            for points, position in values:
                assignments[f"{points:.2f} points"].append((points, position))
        else:
            q25 = _quantile([item[0] for item in values], 0.25) or 0.0
            q50 = _quantile([item[0] for item in values], 0.50) or q25
            q75 = _quantile([item[0] for item in values], 0.75) or q50
            for points, position in values:
                if points <= q25:
                    bucket = "Q1 low"
                elif points <= q50:
                    bucket = "Q2"
                elif points <= q75:
                    bucket = "Q3"
                else:
                    bucket = "Q4 high"
                assignments[bucket].append((points, position))

        for bucket, bucket_values in assignments.items():
            bucket_positions = [item[1] for item in bucket_values]
            net_values = [float(item["net_pnl"]) for item in bucket_positions]
            r_values = [float(item["net_r"]) for item in bucket_positions if item.get("net_r") is not None]
            rows.append({
                "component": component,
                "bucket": bucket,
                "positions": len(bucket_positions),
                "min_points": min(item[0] for item in bucket_values),
                "max_points": max(item[0] for item in bucket_values),
                "average_points": sum(item[0] for item in bucket_values) / len(bucket_values),
                "net_pnl": sum(net_values),
                "gross_pnl": sum(float(item["gross_pnl"]) for item in bucket_positions),
                "fees": sum(float(item["fees"]) for item in bucket_positions),
                "win_rate": sum(1 for value in net_values if value > 0) / len(net_values),
                "average_pnl": sum(net_values) / len(net_values),
                "average_r": sum(r_values) / len(r_values) if r_values else None,
            })
    return {"components": sorted(component_values), "rows": rows, "note": "Buckets are observational associations, not causal feature importance."}


def _path_summary(final_returns: list[float], max_drawdowns: list[float], ruined: int) -> dict[str, Any]:
    simulations = len(final_returns)
    return {
        "simulations": simulations,
        "final_return": {
            "p05": _quantile(final_returns, 0.05),
            "median": _quantile(final_returns, 0.50),
            "p95": _quantile(final_returns, 0.95),
        },
        "max_drawdown": {
            "p50": _quantile(max_drawdowns, 0.50),
            "p90": _quantile(max_drawdowns, 0.90),
            "p95": _quantile(max_drawdowns, 0.95),
        },
        "probability_of_loss": sum(1 for value in final_returns if value < 0) / simulations if simulations else None,
        "probability_of_ruin": ruined / simulations if simulations else None,
        "capital_survival_probability": 1.0 - ruined / simulations if simulations else None,
    }


def _simulate_daily_blocks(
    daily: list[dict[str, Any]],
    *,
    simulations: int,
    seed: int,
    block_days: int,
    fee_multiplier: float,
    extra_slippage_bps: float,
    volatility_multiplier: float,
    ruin_ratio: float,
) -> dict[str, Any]:
    adjusted = [
        float(row["return"])
        - float(row["fee_ratio"]) * (fee_multiplier - 1.0)
        - float(row["turnover_ratio"]) * extra_slippage_bps / 10000.0
        for row in daily
    ]
    if not adjusted:
        return {"available": False, "reason": "daily_returns_unavailable"}
    mean = sum(adjusted) / len(adjusted)
    adjusted = [mean + (value - mean) * volatility_multiplier for value in adjusted]
    block_days = max(1, min(block_days, len(adjusted)))
    rng = random.Random(seed)
    final_returns: list[float] = []
    max_drawdowns: list[float] = []
    ruined = 0
    max_start = max(0, len(adjusted) - block_days)
    for _ in range(simulations):
        path: list[float] = []
        while len(path) < len(adjusted):
            start = rng.randint(0, max_start) if max_start else 0
            path.extend(adjusted[start:start + block_days])
        equity = 1.0
        peak = 1.0
        maximum_drawdown = 0.0
        hit_ruin = False
        for value in path[:len(adjusted)]:
            equity *= max(1e-12, 1.0 + value)
            peak = max(peak, equity)
            maximum_drawdown = max(maximum_drawdown, (peak - equity) / peak if peak else 0.0)
            hit_ruin = hit_ruin or equity <= ruin_ratio
        final_returns.append(equity - 1.0)
        max_drawdowns.append(maximum_drawdown)
        ruined += int(hit_ruin)
    return {
        "available": True,
        "model": "chronological_daily_block_bootstrap",
        "sample_count": len(adjusted),
        "block_days": block_days,
        **_path_summary(final_returns, max_drawdowns, ruined),
    }


def _simulate_position_r(
    positions: list[dict[str, Any]],
    *,
    simulations: int,
    seed: int,
    fee_multiplier: float,
    extra_slippage_bps: float,
    skip_probability: float,
    risk_per_trade_pct: float,
    ruin_ratio: float,
) -> dict[str, Any]:
    samples = []
    for row in positions:
        gross_r = _number(row.get("gross_r"), None)
        fee_r = _number(row.get("fee_r"), None)
        slip_r = _number(row.get("slippage_r_per_bps"), None)
        if gross_r is None or fee_r is None or slip_r is None:
            continue
        samples.append(gross_r - fee_r * fee_multiplier - slip_r * extra_slippage_bps)
    if not samples:
        return {"available": False, "reason": "position_r_unavailable"}
    rng = random.Random(seed + 1)
    risk_fraction = risk_per_trade_pct / 100.0
    final_returns: list[float] = []
    max_drawdowns: list[float] = []
    ruined = 0
    for _ in range(simulations):
        equity = 1.0
        peak = 1.0
        maximum_drawdown = 0.0
        hit_ruin = False
        for _index in range(len(samples)):
            if rng.random() < skip_probability:
                continue
            outcome_r = samples[rng.randrange(len(samples))]
            equity *= max(1e-12, 1.0 + outcome_r * risk_fraction)
            peak = max(peak, equity)
            maximum_drawdown = max(maximum_drawdown, (peak - equity) / peak if peak else 0.0)
            hit_ruin = hit_ruin or equity <= ruin_ratio
        final_returns.append(equity - 1.0)
        max_drawdowns.append(maximum_drawdown)
        ruined += int(hit_ruin)
    return {
        "available": True,
        "model": "position_r_bootstrap_with_dynamic_risk",
        "sample_count": len(samples),
        "risk_per_trade_pct": risk_per_trade_pct,
        **_path_summary(final_returns, max_drawdowns, ruined),
    }


def _config_differences(primary: dict[str, Any], comparison: dict[str, Any]) -> list[dict[str, Any]]:
    left = _mapping(primary.get("config_json"))
    right = _mapping(comparison.get("config_json"))
    rows = []
    for key in sorted(set(left) | set(right)):
        if left.get(key) == right.get(key):
            continue
        left_value = left.get(key)
        right_value = right.get(key)
        if isinstance(left_value, dict) or isinstance(right_value, dict):
            continue
        rows.append({"key": key, "primary": left_value, "comparison": right_value})
    return rows[:100]


def _run_dataset(run_id: int) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    run = _fetch_run(run_id)
    if not run:
        return None, [], []
    positions = _position_observations(_fetch_positions(run_id))
    daily = _daily_observations(run, _fetch_daily_equity(run_id), positions)
    return run, positions, daily


def fetch_backtest_robustness(
    run_id: int,
    *,
    compare_run_id: int | None = None,
    simulations: int = 2000,
    seed: int = 19002,
    block_days: int = 7,
    fee_multiplier: float = 1.0,
    extra_slippage_bps: float = 0.0,
    skip_probability: float = 0.0,
    volatility_multiplier: float = 1.0,
    risk_per_trade_pct: float | None = None,
    ruin_equity_pct: float = 50.0,
) -> dict[str, Any]:
    run, positions, daily = _run_dataset(run_id)
    if not run:
        return {"ok": False, "error": "run_not_found", "run_id": run_id}

    simulations = max(100, min(int(simulations), 10000))
    block_days = max(1, min(int(block_days), 90))
    fee_multiplier = max(0.0, min(float(fee_multiplier), 5.0))
    extra_slippage_bps = max(0.0, min(float(extra_slippage_bps), 100.0))
    skip_probability = max(0.0, min(float(skip_probability), 0.95))
    volatility_multiplier = max(0.25, min(float(volatility_multiplier), 5.0))
    ruin_equity_pct = max(1.0, min(float(ruin_equity_pct), 99.0))
    config = _mapping(run.get("config_json"))
    if risk_per_trade_pct is None:
        risk_per_trade_pct = _number(config.get("risk_per_trade_pct"), 1.0) or 1.0
    risk_per_trade_pct = max(0.05, min(float(risk_per_trade_pct), 5.0))
    ruin_ratio = ruin_equity_pct / 100.0

    observed = _observed_summary(run, positions, daily)
    comparison = None
    if compare_run_id and compare_run_id > 0 and compare_run_id != run_id:
        compare_run, compare_positions, compare_daily = _run_dataset(compare_run_id)
        if compare_run:
            compare_observed = _observed_summary(compare_run, compare_positions, compare_daily)
            comparison = {
                "run_id": compare_run_id,
                "config_fingerprint": _config_fingerprint(compare_run),
                "observed": compare_observed,
                "delta": {
                    key: (
                        _number(observed.get(key), 0.0) - _number(compare_observed.get(key), 0.0)
                        if observed.get(key) is not None and compare_observed.get(key) is not None else None
                    )
                    for key in ("return", "annualized_return", "calmar_ratio", "gross_pnl", "net_pnl", "fees", "average_position_r")
                },
                "config_differences": _config_differences(run, compare_run),
            }

    parameters = {
        "simulations": simulations,
        "seed": int(seed),
        "block_days": block_days,
        "fee_multiplier": fee_multiplier,
        "extra_slippage_bps": extra_slippage_bps,
        "skip_probability": skip_probability,
        "volatility_multiplier": volatility_multiplier,
        "risk_per_trade_pct": risk_per_trade_pct,
        "ruin_equity_pct": ruin_equity_pct,
    }
    return {
        "ok": True,
        "version": PHASE19B_ROBUSTNESS_VERSION,
        "run_id": run_id,
        "config_fingerprint": _config_fingerprint(run),
        "research_experiment": {
            "enabled": bool(config.get("research_experiment_enabled", False)),
            "allowed_sides": config.get("research_allowed_sides") or [],
            "excluded_regime_reasons": config.get("research_excluded_regime_reasons") or [],
            "minimum_strategy_score": config.get("research_min_strategy_score"),
            "production_parity_baseline": not bool(config.get("research_experiment_enabled", False)),
        },
        "observed": observed,
        "temporal": {
            "rolling_windows": _rolling_windows(daily),
            "monthly_returns": _monthly_returns(float(observed["starting_capital"]), daily),
        },
        "component_buckets": _component_buckets(positions),
        "monte_carlo": {
            "parameters": parameters,
            "daily_block": _simulate_daily_blocks(
                daily,
                simulations=simulations,
                seed=int(seed),
                block_days=block_days,
                fee_multiplier=fee_multiplier,
                extra_slippage_bps=extra_slippage_bps,
                volatility_multiplier=volatility_multiplier,
                ruin_ratio=ruin_ratio,
            ),
            "position_r": _simulate_position_r(
                positions,
                simulations=simulations,
                seed=int(seed),
                fee_multiplier=fee_multiplier,
                extra_slippage_bps=extra_slippage_bps,
                skip_probability=skip_probability,
                risk_per_trade_pct=risk_per_trade_pct,
                ruin_ratio=ruin_ratio,
            ),
            "semantics": {
                "daily_block": "Resamples contiguous daily-return blocks to retain short-term clustering and portfolio overlap.",
                "position_r": "Resamples complete position R outcomes and compounds them at the selected risk per trade.",
                "limits": "Monte Carlo resamples observed behavior; it does not predict new regimes, create edge, or replace out-of-sample testing.",
            },
        },
        "comparison": comparison,
        "semantics": {
            "experiment_rule": "Change one configuration variable at a time and validate promising candidates on untouched years.",
            "component_buckets": "Association only; correlated score components are not independent causal effects.",
            "entry_delay": "Entry-delay stress requires a full market replay and is intentionally not approximated in analytics.",
        },
    }
