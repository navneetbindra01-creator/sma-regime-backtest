"""
Auto-calibrate spike exit threshold from historical close vs SMA deviations.

For each day with a valid SMA, measure how far close sits above the SMA:
    deviation = close / SMA - 1   (only positive values count as "spikes")

Over a trailing 12-month window, find the smallest threshold that is reached
on at most ``max_events_per_year`` days. That is the N-th largest positive
deviation (N = max_events_per_year).

Example (XLE): N=4 often yields ~7.8–8%.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from data import PriceBar
from strategy import _sma


@dataclass
class SpikeCalibration:
    spike_pct: float  # fraction, e.g. 0.08
    spike_pct_display: float  # percent points, e.g. 8.0
    lookback_start: date
    lookback_end: date
    sample_days: int
    positive_deviation_days: int
    max_events_per_year: int
    method: str
    notes: str


def _positive_deviations(
    bars: list[PriceBar],
    sma_window: int,
    window_start: date,
    window_end: date,
) -> list[float]:
    closes = [b.close for b in bars]
    devs: list[float] = []
    for i, bar in enumerate(bars):
        if bar.date < window_start or bar.date > window_end:
            continue
        sma = _sma(closes, sma_window, i)
        if sma is None or sma <= 0:
            continue
        dev = bar.close / sma - 1.0
        if dev > 0:
            devs.append(dev)
    return devs


def calibrate_spike_pct(
    bars: list[PriceBar],
    *,
    as_of: date,
    sma_window: int = 20,
    lookback_days: int = 365,
    max_events_per_year: int = 3,
    min_pct: float = 0.02,
    max_pct: float = 0.25,
    round_decimals: int = 0,  # whole percent (e.g. 7 or 8)
) -> SpikeCalibration:
    """
    Estimate spike threshold from history ending at ``as_of`` (inclusive of
    as_of only if that bar is in ``bars``; typically pass start_date - 1 day
    or start_date and use data strictly before the backtest for no look-ahead).

    Uses only bars with date in [as_of - lookback_days, as_of].
    """
    if max_events_per_year < 1:
        raise ValueError("max_events_per_year must be >= 1")

    window_end = as_of
    window_start = as_of - timedelta(days=lookback_days)
    devs = _positive_deviations(bars, sma_window, window_start, window_end)

    method = f"top_{max_events_per_year}_positive_deviations_vs_sma{sma_window}"
    if len(devs) < max_events_per_year:
        # Not enough positive stretch days — fall back to a conservative default
        thr = 0.05
        notes = (
            f"Insufficient positive SMA deviations ({len(devs)}) in lookback; "
            f"using fallback {thr:.1%}"
        )
    else:
        # N-th largest positive deviation ⇒ occurs about N times in the window
        ranked = sorted(devs, reverse=True)
        thr = ranked[max_events_per_year - 1]
        notes = (
            f"{max_events_per_year}-th largest close-above-SMA{sma_window} "
            f"deviation over ~{lookback_days}d"
        )

    thr = max(min_pct, min(max_pct, thr))
    # Round to friendly percent (e.g. 7.9 → stored as 0.079)
    display = round(thr * 100.0, round_decimals)
    thr = display / 100.0

    return SpikeCalibration(
        spike_pct=thr,
        spike_pct_display=display,
        lookback_start=window_start,
        lookback_end=window_end,
        sample_days=sum(
            1 for b in bars if window_start <= b.date <= window_end
        ),
        positive_deviation_days=len(devs),
        max_events_per_year=max_events_per_year,
        method=method,
        notes=notes,
    )
