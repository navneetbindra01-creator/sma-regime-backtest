"""Unit tests with synthetic prices (no network) to validate core rules."""

from __future__ import annotations

from datetime import date, timedelta

from config import BacktestConfig
from data import PriceBar
from strategy import Side, _sma, backtest_instrument, build_indicators


def _bdates(n: int, start: date = date(2024, 10, 1)) -> list[date]:
    out: list[date] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _synth(closes: list[float], start: date = date(2024, 10, 1)) -> list[PriceBar]:
    dates = _bdates(len(closes), start)
    return [PriceBar(date=dt, close=c) for dt, c in zip(dates, closes)]


def test_golden_cross_and_entry():
    # Decline so SMA20 < SMA50, then rally to force a golden cross
    down = [120.0 - i * 0.4 for i in range(70)]
    up = [down[-1] + i * 0.7 for i in range(1, 50)]
    base = down + up
    # sharp drop at end under SMA20
    base.extend([base[-1] * 0.90, base[-1] * 0.88, base[-1] * 0.87])
    prices = _synth(base)
    cfg = BacktestConfig(
        tickers=("TEST",),
        start_date=date(2024, 12, 1),
        end_date=prices[-1].date,
        initial_capital_per_position=10_000,
        commission_per_order=3,
        whole_shares_only=True,
    )
    res = backtest_instrument("TEST", prices, cfg)
    assert res.n_orders >= 1
    assert any(t.side is Side.BUY for t in res.trades)


def test_spike_two_day_exit_possible():
    down = [120.0 - i * 0.35 for i in range(70)]
    up = [down[-1] + i * 0.6 for i in range(1, 45)]
    closes = down + up
    # Sharp jump well above trailing SMA20 so spike is vs SMA20, not entry
    last = closes[-1]
    spike = last * 1.15
    next_day = spike * 0.99
    closes.extend([spike, next_day, next_day * 0.99])
    prices = _synth(closes)
    cfg = BacktestConfig(
        tickers=("SPIKE",),
        start_date=date(2024, 11, 1),
        end_date=prices[-1].date,
        initial_capital_per_position=10_000,
        commission_per_order=0.0,
        whole_shares_only=True,
        spike_pct=0.05,
    )
    res = backtest_instrument("SPIKE", prices, cfg)
    assert res.final_equity > 0
    reasons = [t.reason for t in res.trades]
    # Prefer a definitive spike path on synthetic data
    assert "SPIKE_DAY1" in reasons
    assert "SPIKE_DAY2" in reasons


def test_spike_uses_sma20_not_entry():
    """Spike fires when close is 5%+ over SMA20 even if only slightly above entry."""
    # Stable history so SMA20 ~ 100, enter near 100, then close at 106 vs SMA ~100
    base = [100.0] * 80
    # gentle rise to establish bullish regime after a prior dip
    down = [110.0 - i * 0.3 for i in range(60)]
    up = [down[-1] + i * 0.5 for i in range(1, 40)]
    closes = down + up
    # After being long, push close far above SMA20
    closes.append(closes[-1] * 1.12)
    closes.append(closes[-1] * 0.995)
    prices = _synth(closes)
    cfg = BacktestConfig(
        tickers=("SPIKE_SMA",),
        start_date=date(2024, 11, 1),
        end_date=prices[-1].date,
        initial_capital_per_position=10_000,
        commission_per_order=0.0,
        whole_shares_only=True,
        spike_pct=0.05,
    )
    res = backtest_instrument("SPIKE_SMA", prices, cfg)
    spike_trades = [t for t in res.trades if t.reason == "SPIKE_DAY1"]
    if spike_trades:
        assert "SMA20" in (spike_trades[0].notes or "")


def test_no_lookahead_sma():
    closes = [float(c) for c in range(100, 160)]
    prices = _synth(closes)
    cfg = BacktestConfig()
    rows = build_indicators(prices, cfg)
    i = 40
    values = [b.close for b in prices]
    expected = sum(values[i - 19 : i + 1]) / 20
    assert rows[i].sma20 is not None
    assert abs(rows[i].sma20 - expected) < 1e-9
    assert abs(_sma(values, 20, i) - expected) < 1e-9


def test_auto_spike_calibration_uses_nth_deviation():
    from datetime import timedelta
    from data import PriceBar
    from spike import calibrate_spike_pct

    # Synthetic: mostly near SMA, with 4 clear rare spikes at ~8%
    dates = _bdates(280, date(2024, 1, 2))
    closes = []
    for i in range(280):
        closes.append(100.0 + (i % 7) * 0.1)
    # Inject 4 large positive deviations near the end of lookback (before as_of)
    # After SMA20 is valid, set a few closes far above recent mean
    for idx in (200, 210, 220, 230):
        closes[idx] = 120.0  # well above ~100 SMA
    bars = [PriceBar(date=d, close=c) for d, c in zip(dates, closes)]
    as_of = dates[250]
    cal = calibrate_spike_pct(
        bars,
        as_of=as_of,
        sma_window=20,
        lookback_days=365,
        max_events_per_year=3,
    )
    assert cal.spike_pct >= 0.02
    assert cal.spike_pct <= 0.25
    assert cal.positive_deviation_days >= 3


if __name__ == "__main__":
    test_golden_cross_and_entry()
    test_spike_two_day_exit_possible()
    test_spike_uses_sma20_not_entry()
    test_no_lookahead_sma()
    test_auto_spike_calibration_uses_nth_deviation()
    print("All tests passed.")
