"""Market data fetch (close prices only) with warm-up for SMAs.

Uses Yahoo Finance chart API via requests (no yfinance/pandas required).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Sequence
from urllib.parse import quote as url_quote

import requests


YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


@dataclass
class PriceBar:
    date: date
    close: float


def _to_gbp(ticker: str, closes: list[float]) -> list[float]:
    """Convert LSE pence quotes to pounds when median price looks like GBp."""
    valid = [c for c in closes if c is not None]
    if not valid:
        return closes
    med = sorted(valid)[len(valid) // 2]
    if ticker.upper().endswith(".L") and med > 50:
        return [c / 100.0 if c is not None else None for c in closes]  # type: ignore[return-value]
    return closes


def _download_one(ticker: str, period1: int, period2: int) -> list[PriceBar]:
    url = YAHOO_CHART.format(ticker=url_quote(ticker, safe=""))
    params = {
        "period1": str(period1),
        "period2": str(period2),
        "interval": "1d",
        "events": "history",
        "includeAdjustedClose": "true",
    }
    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(url, params=params, headers=headers, timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    result = payload.get("chart", {}).get("result")
    if not result:
        err = payload.get("chart", {}).get("error")
        raise RuntimeError(f"Yahoo chart error for {ticker}: {err}")

    block = result[0]
    timestamps = block.get("timestamp") or []
    quote_blocks = (block.get("indicators") or {}).get("quote") or [{}]
    adj = (block.get("indicators") or {}).get("adjclose") or []

    closes = quote_blocks[0].get("close") if quote_blocks else None
    if adj and adj[0].get("adjclose"):
        closes = adj[0]["adjclose"]

    if not timestamps or not closes:
        raise RuntimeError(f"Empty history for {ticker}")

    raw_closes = [float(c) if c is not None else None for c in closes]
    gbp_closes = _to_gbp(ticker, raw_closes)  # type: ignore[arg-type]

    bars: list[PriceBar] = []
    seen: set[date] = set()
    for ts, cl in zip(timestamps, gbp_closes):
        if cl is None:
            continue
        d = datetime.fromtimestamp(ts, tz=timezone.utc).date()
        if d in seen:
            # keep last bar of the day
            bars = [b for b in bars if b.date != d]
        seen.add(d)
        bars.append(PriceBar(date=d, close=float(cl)))
    bars.sort(key=lambda b: b.date)
    return bars


def fetch_close_prices(
    tickers: Sequence[str],
    start_date: date,
    end_date: date,
    sma_slow: int = 50,
    max_days_since_cross: int = 60,
    spike_lookback_days: int = 365,
) -> dict[str, list[PriceBar]]:
    """
    Download daily closes including warm-up history before start_date.
    Bars after end_date are excluded.

    Warm-up covers SMA(slow), days-since-cross for mid-regime starts, and the
    12-month window used for auto spike calibration.
    """
    # ~1.5 trading days per calendar day, plus buffer for holidays
    needed_trading_days = sma_slow + max_days_since_cross + 40
    warmup_calendar_days = max(
        int(needed_trading_days * 2.0),
        spike_lookback_days + sma_slow + 40,
        250,
    )
    fetch_start = start_date - timedelta(days=warmup_calendar_days)
    period1 = int(
        datetime(fetch_start.year, fetch_start.month, fetch_start.day, tzinfo=timezone.utc).timestamp()
    )
    period2 = int(
        datetime(
            end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=timezone.utc
        ).timestamp()
    ) + 1

    frames: dict[str, list[PriceBar]] = {}
    for i, ticker in enumerate(tickers):
        try:
            bars = _download_one(ticker, period1, period2)
        except Exception as exc:
            print(f"WARNING: failed to download {ticker}: {exc}")
            continue

        bars = [b for b in bars if b.date <= end_date]
        if len(bars) < sma_slow + 5:
            print(f"WARNING: insufficient history for {ticker} ({len(bars)} bars), skipping.")
            continue
        frames[ticker] = bars
        if i + 1 < len(tickers):
            time.sleep(0.25)

    if not frames:
        raise RuntimeError("No usable ticker series after download.")
    return frames
