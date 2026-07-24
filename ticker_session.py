"""
User-facing ticker session helpers for the backtest app.

Supports switching away from the default ticker (XLE) to any Yahoo symbol
using the same data source and calculation pipeline as the web/CLI app.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from engine import config_from_payload, run_backtest

# Web/app default instrument
DEFAULT_TICKER = "XLE"


def run_for_ticker(
    ticker: str,
    *,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    initial_capital_per_position: float = 10_000.0,
    commission_per_order: float = 3.0,
    auto_spike: bool = True,
    whole_shares_only: bool = True,
    **extra: Any,
) -> dict[str, Any]:
    """
    Run a full backtest for a single ticker via the shared engine.

    This is the product path used when a user changes the ticker field from
    the default (XLE) to another symbol (e.g. XLP): same Yahoo chart source
    (``data.fetch_close_prices``) and same strategy calculations.
    """
    symbol = (ticker or "").strip().upper()
    if not symbol:
        return {"ok": False, "error": "Ticker is required."}

    # Normalize common aliases (same as a user might type)
    if symbol in ("$BTC", "BTC", "BTCUSD"):
        symbol = "BTC-USD"
    if symbol.startswith("$") and len(symbol) > 1:
        symbol = symbol[1:]

    start = start_date or date(2026, 1, 1)
    end = end_date or date.today()
    if isinstance(start, date):
        start = start.isoformat()
    if isinstance(end, date):
        end = end.isoformat()

    payload: dict[str, Any] = {
        "tickers": symbol,
        "start_date": start,
        "end_date": end,
        "initial_capital_per_position": initial_capital_per_position,
        "commission_per_order": commission_per_order,
        "auto_spike": auto_spike,
        "whole_shares_only": whole_shares_only,
        **extra,
    }

    try:
        cfg = config_from_payload(payload)
        # Guard: user-selected ticker must not be silently replaced by default universe
        if symbol not in {t.upper() for t in cfg.tickers}:
            return {
                "ok": False,
                "error": f"Ticker {symbol} was not applied to the backtest config.",
            }
        result = run_backtest(cfg)
        if not result.get("ok"):
            return result
        if symbol not in result.get("config", {}).get("tickers", []):
            return {
                "ok": False,
                "error": f"Backtest did not return data for requested ticker {symbol}.",
            }
        if symbol not in result.get("charts", {}):
            return {
                "ok": False,
                "error": f"No chart/calculation series for {symbol}.",
            }
        if not result["charts"][symbol].get("prices"):
            return {
                "ok": False,
                "error": f"Empty price series for {symbol} after fetch.",
            }
        return result
    except Exception as exc:  # noqa: BLE001 — surface to API/UI as no-crash error payload
        return {"ok": False, "error": str(exc)}
