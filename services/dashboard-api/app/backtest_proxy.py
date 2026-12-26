from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any



BACKTEST_ENGINE_BASE_URL = os.getenv("BACKTEST_ENGINE_BASE_URL", "http://backtest-engine:8080").rstrip("/")


def _read_response(response) -> tuple[dict[str, Any], int]:
    raw = response.read().decode("utf-8")
    try:
        return json.loads(raw), int(response.status)
    except Exception:
        return {"ok": False, "error": "invalid_json_from_backtest_engine", "raw": raw[:500]}, 502


def _proxy_get(path: str, query: str = "") -> tuple[dict[str, Any], int]:
    url = f"{BACKTEST_ENGINE_BASE_URL}{path}"
    if query:
        url = f"{url}?{query}"
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            return _read_response(response)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return json.loads(raw), exc.code
        except Exception:
            return {"ok": False, "error": "backtest_engine_http_error", "status": exc.code, "raw": raw[:500]}, exc.code
    except Exception as exc:
        return {"ok": False, "error": "backtest_engine_unreachable", "details": str(exc), "url": url}, 502


def _proxy_download(handler, path: str, query: str = "") -> None:
    url = f"{BACKTEST_ENGINE_BASE_URL}{path}"
    if query:
        url = f"{url}?{query}"
    try:
        with urllib.request.urlopen(url, timeout=3600) as response:
            handler.send_response(int(response.status))
            handler.send_header("Content-Type", response.headers.get("Content-Type", "application/zip"))
            handler.send_header(
                "Content-Disposition",
                response.headers.get("Content-Disposition", 'attachment; filename="tradetower_backtest_export.zip"'),
            )
            content_length = response.headers.get("Content-Length")
            if content_length:
                handler.send_header("Content-Length", content_length)
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Access-Control-Allow-Origin", "*")
            handler.send_header("Access-Control-Expose-Headers", "Content-Disposition")
            handler.end_headers()
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handler.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):
        return
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"ok": False, "error": "backtest_engine_http_error", "status": exc.code, "raw": raw[:500]}
        handler._send_json(payload, status=exc.code)
    except Exception as exc:
        handler._send_json(
            {"ok": False, "error": "backtest_engine_unreachable", "details": str(exc), "url": url},
            status=502,
        )


def _proxy_post(path: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    url = f"{BACKTEST_ENGINE_BASE_URL}{path}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3600) as response:
            return _read_response(response)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return json.loads(raw), exc.code
        except Exception:
            return {"ok": False, "error": "backtest_engine_http_error", "status": exc.code, "raw": raw[:500]}, exc.code
    except Exception as exc:
        return {"ok": False, "error": "backtest_engine_unreachable", "details": str(exc), "url": url}, 502


def handle_backtest_get(handler, parsed) -> bool:
    query = parsed.query

    if parsed.path == "/backtest/export":
        _proxy_download(handler, "/backtests/run/export", query)
        return True

    route_map = {
        "/backtest/strategies": "/strategies",
        "/backtest/strategy-detail": "/strategies/detail",
        "/backtest/runs": "/backtests/runs",
        "/backtest/run-detail": "/backtests/run",
        "/backtest/summary": "/backtests/run/summary",
        "/backtest/analytics": "/backtests/run/analytics",
        "/backtest/research-analytics": "/backtests/run/research-analytics",
        "/backtest/robustness": "/backtests/run/robustness",
        "/backtest/charts": "/backtests/run/charts",
        "/backtest/exit-legs": "/backtests/run/exit-legs",
        "/backtest/trades": "/backtests/run/trades",
        "/backtest/positions": "/backtests/run/positions",
        "/backtest/position-events": "/backtests/run/position-events",
        "/backtest/equity-curve": "/backtests/run/equity-curve",
        "/backtest/metrics": "/backtests/run/metrics",
        "/backtest/logs": "/backtests/run/logs",
        "/backtest/result-bundle": "/backtests/run/result-bundle",
        "/backtest/progress": "/backtests/progress",
        "/backtest/jobs": "/backtests/jobs",
    }

    target = route_map.get(parsed.path)
    if not target:
        return False

    payload, status = _proxy_get(target, query)
    handler._send_json(payload, status=status)
    return True


def handle_backtest_post(handler, parsed, payload: dict[str, Any]) -> bool:
    route_map = {
        "/backtest/run": "/backtests/run",
        "/backtest/start": "/backtests/start",
        "/backtest/cancel": "/backtests/cancel",
        "/backtest/validate-run": "/strategies/validate-run",
    }

    target = route_map.get(parsed.path)
    if not target:
        return False

    result, status = _proxy_post(target, payload)
    handler._send_json(result, status=status)
    return True
