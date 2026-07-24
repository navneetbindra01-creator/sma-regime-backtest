"""
Local web app for the SMA regime long-only backtester.

Run:
  python app.py
  python app.py --port 8765

Then open http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from engine import config_from_payload, run_backtest
from ticker_session import run_for_ticker

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


class Handler(BaseHTTPRequestHandler):
    server_version = "SMARegimeBacktest/1.0"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._serve_file(WEB / "index.html")
        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            # Prevent path traversal
            candidate = (WEB / rel).resolve()
            if not str(candidate).startswith(str(WEB.resolve())):
                return self._json(403, {"ok": False, "error": "Forbidden"})
            return self._serve_file(candidate)
        if path == "/api/health":
            return self._json(200, {"ok": True, "service": "sma-regime-backtest"})
        self._json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/api/backtest":
            return self._json(404, {"ok": False, "error": "Not found"})

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return self._json(400, {"ok": False, "error": "Invalid JSON body"})

        try:
            # Single-ticker path (user switched from default XLE → e.g. XLP)
            # uses the same fetch + calculation session helper as feature tests.
            tickers_raw = payload.get("tickers", "")
            if isinstance(tickers_raw, str):
                parts = [t for t in tickers_raw.replace(",", " ").split() if t.strip()]
            elif isinstance(tickers_raw, (list, tuple)):
                parts = [str(t).strip() for t in tickers_raw if str(t).strip()]
            else:
                parts = []

            if len(parts) == 1:
                result = run_for_ticker(
                    parts[0],
                    start_date=payload.get("start_date"),
                    end_date=payload.get("end_date"),
                    initial_capital_per_position=float(
                        payload.get("initial_capital_per_position", 10_000)
                    ),
                    commission_per_order=float(payload.get("commission_per_order", 3)),
                    auto_spike=payload.get("auto_spike", True),
                    whole_shares_only=payload.get("whole_shares_only", True),
                    sma_fast=payload.get("sma_fast", 20),
                    sma_slow=payload.get("sma_slow", 50),
                    max_days_since_cross=payload.get("max_days_since_cross", 60),
                    reentry_band_pct=payload.get("reentry_band_pct", 2),
                    spike_pct=payload.get("spike_pct", 5),
                    spike_max_events_per_year=payload.get("spike_max_events_per_year", 3),
                )
                if not result.get("ok"):
                    return self._json(400, result)
                return self._json(200, result)

            cfg = config_from_payload(payload)
            result = run_backtest(cfg)
            return self._json(200, result)
        except Exception as exc:  # noqa: BLE001 - surface cleanly to UI
            traceback.print_exc()
            return self._json(400, {"ok": False, "error": str(exc)})

    def _serve_file(self, path: Path) -> None:
        if not path.is_file():
            return self._json(404, {"ok": False, "error": f"Missing file: {path.name}"})
        data = path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(path))
        if path.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif path.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        self._send(200, data, ctype or "application/octet-stream")


def main() -> None:
    parser = argparse.ArgumentParser(description="SMA regime backtest web app")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    args = parser.parse_args()

    if not (WEB / "index.html").is_file():
        raise SystemExit(f"Web assets not found under {WEB}")

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}"
    print("=" * 60)
    print("SMA Regime Backtester")
    print(f"Open {url} in your browser")
    print("Press Ctrl+C to stop")
    print("=" * 60)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down…")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
