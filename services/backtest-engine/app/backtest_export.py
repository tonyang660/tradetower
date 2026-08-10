from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import datetime, timezone
from typing import Any, BinaryIO
from zipfile import ZIP_DEFLATED, ZipFile

from backtest_analytics import fetch_backtest_analytics
from backtest_chart_data import fetch_backtest_chart_data
from db import get_conn
from research_analytics import fetch_backtest_research_analytics
from result_api import fetch_run_summary
from robustness_analytics import fetch_backtest_robustness


EXPORT_SCHEMA_VERSION = "tradetower_backtest_export_v1"
EXPORT_SPOOL_MEMORY_BYTES = 32 * 1024 * 1024
EXPORT_FETCH_BATCH_SIZE = 1000

_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "private_key",
    "secret",
    "token",
)

_TABLE_EXPORTS = (
    ("positions", "backtest_positions", "position_id"),
    ("exit_legs", "backtest_trades", "trade_id"),
    ("orders", "backtest_orders", "order_id"),
    ("position_events", "backtest_position_events", "position_id NULLS LAST, sequence_index, event_id"),
    ("metrics", "backtest_metrics", "metric_name"),
    ("logs", "backtest_logs", "timestamp, ctid"),
    ("equity_curve", "backtest_equity_curve", "timestamp, ctid"),
)


def _json_bytes(value: Any, *, pretty: bool = True) -> bytes:
    if pretty:
        text = json.dumps(value, default=str, indent=2, sort_keys=True, ensure_ascii=False)
    else:
        text = json.dumps(value, default=str, separators=(",", ":"), ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def _is_sensitive_key(key: Any) -> bool:
    normalized = str(key).strip().lower().replace("-", "_")
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if _is_sensitive_key(key) else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, tuple):
        return [_redact(item) for item in value]
    return value


def _write_bytes(archive: ZipFile, path: str, content: bytes) -> dict[str, Any]:
    archive.writestr(path, content)
    return {
        "path": path,
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def _table_exists(conn, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"public.{table}",))
        row = cur.fetchone()
        return bool(row and row[0])


def _stream_table_ndjson(
    archive: ZipFile,
    *,
    run_id: int,
    export_name: str,
    table: str,
    order_by: str,
) -> dict[str, Any]:
    path = f"data/{export_name}.ndjson"
    digest = hashlib.sha256()
    byte_count = 0
    row_count = 0

    with get_conn() as conn:
        conn.autocommit = False
        if not _table_exists(conn, table):
            return {
                "path": path,
                "table": table,
                "available": False,
                "rows": 0,
                "bytes": 0,
                "sha256": None,
            }

        cursor_name = f"export_{export_name}_{run_id}"
        with conn.cursor(name=cursor_name) as cur, archive.open(path, mode="w") as target:
            cur.itersize = EXPORT_FETCH_BATCH_SIZE
            cur.execute(
                f"SELECT row_to_json(t) FROM "
                f"(SELECT * FROM {table} WHERE run_id=%s ORDER BY {order_by}) t",
                (run_id,),
            )
            while True:
                rows = cur.fetchmany(EXPORT_FETCH_BATCH_SIZE)
                if not rows:
                    break
                for row in rows:
                    content = _json_bytes(_redact(row[0]), pretty=False)
                    target.write(content)
                    digest.update(content)
                    byte_count += len(content)
                    row_count += 1

    return {
        "path": path,
        "table": table,
        "available": True,
        "rows": row_count,
        "bytes": byte_count,
        "sha256": digest.hexdigest(),
    }


def _number(value: Any) -> str:
    if value is None:
        return "not available"
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _build_report(
    run: dict[str, Any],
    analytics: dict[str, Any],
    research: dict[str, Any],
    robustness: dict[str, Any],
    tables: list[dict[str, Any]],
    generated_at: str,
) -> str:
    run_id = run.get("run_id")
    config = run.get("config_json") if isinstance(run.get("config_json"), dict) else {}
    observed = robustness.get("observed") if isinstance(robustness.get("observed"), dict) else {}
    research_experiment = robustness.get("research_experiment") if isinstance(robustness.get("research_experiment"), dict) else {}
    position_summary = research.get("position_summary") if isinstance(research.get("position_summary"), dict) else {}
    table_lines = [
        f"| `{item['path']}` | {item['rows']:,} | {'yes' if item['available'] else 'no'} |"
        for item in tables
    ]
    excluded = research_experiment.get("excluded_regime_reasons") or []
    sides = research_experiment.get("allowed_sides") or []
    observed_return = observed.get("return")
    return_pct = float(observed_return) * 100.0 if observed_return is not None else None

    return "\n".join(
        [
            f"# TradeTower backtest run #{run_id}",
            "",
            f"Generated: `{generated_at}`",
            "",
            "This report is an index to a complete, row-counted export. The NDJSON files are not subject to dashboard preview limits. Sensitive configuration keys are redacted.",
            "",
            "## Run summary",
            "",
            f"- Status: **{run.get('status', 'unknown')}**",
            f"- Strategy: **{config.get('strategy_name') or run.get('strategy_name') or 'unknown'}**",
            f"- Period: **{run.get('start_time', 'unknown')}** to **{run.get('end_time', 'unknown')}**",
            f"- Starting capital: **${_number(config.get('starting_capital') or observed.get('starting_capital'))}**",
            f"- Final equity: **${_number(run.get('final_equity'))}**",
            f"- Return: **{_number(return_pct)}%**",
            f"- Gross PnL: **${_number(run.get('gross_pnl'))}**",
            f"- Net PnL: **${_number(run.get('net_pnl'))}**",
            f"- Max drawdown: **{_number(run.get('max_drawdown_pct'))}%**",
            f"- Exit legs: **{int(run.get('total_trades') or 0):,}**",
            f"- Closed positions: **{int(position_summary.get('positions') or position_summary.get('count') or 0):,}**",
            "",
            "## Research configuration",
            "",
            f"- Production parity baseline: **{bool(research_experiment.get('production_parity_baseline', True))}**",
            f"- Allowed sides: **{', '.join(map(str, sides)) if sides else 'all'}**",
            f"- Minimum strategy score: **{research_experiment.get('minimum_strategy_score') if research_experiment.get('minimum_strategy_score') is not None else 'default'}**",
            f"- Excluded regime reasons: **{', '.join(map(str, excluded)) if excluded else 'none'}**",
            "",
            "## Completeness",
            "",
            "| File | Rows | Available |",
            "| --- | ---: | :---: |",
            *table_lines,
            "",
            "## Analysis files",
            "",
            "- `analytics/expanded_metrics.json`: run-level and execution metrics.",
            "- `analytics/research.json`: full Phase 19A position, regime, side, score, lifecycle, MAE/MFE, and fee analysis.",
            "- `analytics/robustness_default.json`: reproducible Phase 19B temporal and Monte Carlo analysis using the recorded default parameters.",
            "- `analytics/charts.json`: complete monthly series and chart groupings; only the equity rendering series is downsampled.",
            "- `run.json`: complete persisted run row and configuration with sensitive keys redacted.",
            "- `manifest.json`: schema version, exact row counts, byte counts, and SHA-256 checksums.",
            "",
            "## Raw data semantics",
            "",
            "- Positions are complete trade lifecycles and are the primary Phase 19 research unit.",
            "- Exit legs contain TP, SL, SL2, and end-of-backtest realization legs.",
            "- Equity contains every persisted cycle point; use it for independent accounting and drawdown checks.",
            "- NDJSON stores one JSON object per line and preserves nested diagnostic metadata.",
            "",
            "The export is diagnostic only and does not alter the run, strategy, feature cache, or persisted results.",
            "",
        ]
    )


def build_backtest_export(run_id: int) -> tuple[BinaryIO, str, int]:
    run = fetch_run_summary(run_id)
    if not run:
        raise LookupError("run_not_found")

    generated_at = datetime.now(timezone.utc).isoformat()
    safe_run = _redact(run)
    analytics = _redact(fetch_backtest_analytics(run_id))
    research = _redact(fetch_backtest_research_analytics(run_id))
    robustness = _redact(fetch_backtest_robustness(run_id))
    charts = _redact(fetch_backtest_chart_data(run_id, max_points=2000))

    spool = tempfile.SpooledTemporaryFile(max_size=EXPORT_SPOOL_MEMORY_BYTES, mode="w+b")
    try:
        files: list[dict[str, Any]] = []
        tables: list[dict[str, Any]] = []
        with ZipFile(spool, mode="w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for export_name, table, order_by in _TABLE_EXPORTS:
                table_entry = _stream_table_ndjson(
                    archive,
                    run_id=run_id,
                    export_name=export_name,
                    table=table,
                    order_by=order_by,
                )
                tables.append(table_entry)
                if table_entry["available"]:
                    files.append({key: value for key, value in table_entry.items() if key != "table"})

            files.extend(
                [
                    _write_bytes(archive, "run.json", _json_bytes(safe_run)),
                    _write_bytes(archive, "analytics/expanded_metrics.json", _json_bytes(analytics)),
                    _write_bytes(archive, "analytics/research.json", _json_bytes(research)),
                    _write_bytes(archive, "analytics/robustness_default.json", _json_bytes(robustness)),
                    _write_bytes(archive, "analytics/charts.json", _json_bytes(charts)),
                ]
            )

            report = _build_report(safe_run, analytics, research, robustness, tables, generated_at)
            files.append(_write_bytes(archive, "report.md", report.encode("utf-8")))

            manifest = {
                "schema_version": EXPORT_SCHEMA_VERSION,
                "run_id": run_id,
                "generated_at": generated_at,
                "complete": True,
                "redaction": {
                    "enabled": True,
                    "replacement": "[REDACTED]",
                    "note": "Keys resembling credentials, secrets, private keys, passwords, authorization values, or tokens are redacted recursively.",
                },
                "tables": tables,
                "files": sorted(files, key=lambda item: item["path"]),
                "notes": [
                    "Raw table exports have no dashboard preview row cap.",
                    "The equity chart series is downsampled for rendering; data/equity_curve.ndjson contains every persisted point.",
                    "robustness_default.json uses the Phase 19B reproducible default Monte Carlo parameters.",
                ],
            }
            _write_bytes(archive, "manifest.json", _json_bytes(manifest))

        spool.seek(0, 2)
        size = spool.tell()
        spool.seek(0)
        return spool, f"tradetower_backtest_run_{run_id}_complete.zip", size
    except Exception:
        spool.close()
        raise
