"""Configurable parameters for the SMA regime long-only backtest."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Sequence


@dataclass
class BacktestConfig:
    """All strategy and portfolio knobs in one place."""

    # Instruments (Yahoo Finance tickers). Override via CLI --tickers.
    # Default: liquid UK large-caps priced in GBP on LSE.
    tickers: Sequence[str] = field(
        default_factory=lambda: (
            "AZN.L",   # AstraZeneca
            "SHEL.L",  # Shell
            "HSBA.L",  # HSBC
            "ULVR.L",  # Unilever
            "BP.L",    # BP
            "GSK.L",   # GSK
            "DGE.L",   # Diageo
            "RIO.L",   # Rio Tinto
        )
    )

    # Capital & costs (GBP)
    initial_capital_per_position: float = 10_000.0
    commission_per_order: float = 3.0

    # Strategy parameters
    sma_fast: int = 20
    sma_slow: int = 50
    max_days_since_cross: int = 60  # trade only while days_since_cross < this
    reentry_band_pct: float = 0.02  # re-entry when |close/SMA20 - 1| <= 2%
    # Manual spike (used when auto_spike is False)
    spike_pct: float = 0.05  # fraction above same-day SMA20
    # Auto spike: rare close-above-SMA20 events (~N times per 12 months)
    auto_spike: bool = True
    spike_max_events_per_year: int = 3  # "several" rare stretch days / 12m; XLE ~7–8%
    spike_lookback_days: int = 365

    # Date range (inclusive). Warm-up history is fetched before start_date.
    start_date: date = date(2025, 1, 1)
    end_date: date | None = None  # None => today

    # Position sizing: whole shares only (typical for cash equities)
    whole_shares_only: bool = True

    def resolved_end_date(self) -> date:
        return self.end_date or date.today()
