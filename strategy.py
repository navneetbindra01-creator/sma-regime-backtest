"""
Long-only SMA20/SMA50 bullish-regime strategy with staged spike exits.

Spike exit
----------
SPIKE_DAY1 triggers when close is at least spike_pct above the same-day SMA20
(not relative to the position entry price). Remaining size sells next session.

Look-ahead rules
----------------
* Indicators on day t use closes up to and including t only.
* Signals and fills both use the same-day close (EOD system assumption).
* No future bars are referenced when deciding day-t actions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any

from config import BacktestConfig
from data import PriceBar


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass
class Trade:
    ticker: str
    trade_date: date
    side: Side
    reason: str
    price: float
    quantity: float
    commission: float
    cash_after: float
    position_after: float
    entry_price: float | None
    realized_pnl: float
    days_since_cross: int | None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "date": self.trade_date.isoformat(),
            "side": self.side.value,
            "reason": self.reason,
            "price": round(self.price, 6),
            "quantity": round(self.quantity, 6),
            "commission": round(self.commission, 2),
            "notional": round(self.price * self.quantity, 2),
            "cash_after": round(self.cash_after, 2),
            "position_after": round(self.position_after, 6),
            "entry_price": None if self.entry_price is None else round(self.entry_price, 6),
            "realized_pnl": round(self.realized_pnl, 2),
            "days_since_cross": self.days_since_cross,
            "notes": self.notes,
        }


@dataclass
class PositionState:
    quantity: float = 0.0
    entry_price: float | None = None
    pending_spike_qty: float = 0.0
    has_exited_in_regime: bool = False
    cost_basis_per_share: float | None = None


@dataclass
class IndicatorRow:
    bar_date: date
    close: float
    sma20: float | None
    sma50: float | None
    golden_cross: bool
    bullish: bool
    days_since_cross: int | None
    regime_active: bool
    can_trade: bool


@dataclass
class InstrumentResult:
    ticker: str
    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[tuple[date, float]] = field(default_factory=list)
    signals: list[IndicatorRow] = field(default_factory=list)
    initial_capital: float = 0.0
    final_equity: float = 0.0
    total_realized_pnl: float = 0.0
    total_commission: float = 0.0
    n_orders: int = 0
    n_round_trips: int = 0


def _sma(values: list[float], window: int, i: int) -> float | None:
    if i + 1 < window:
        return None
    chunk = values[i - window + 1 : i + 1]
    return sum(chunk) / window


def build_indicators(bars: list[PriceBar], cfg: BacktestConfig) -> list[IndicatorRow]:
    """
    Bullish regime = continuous stretch where SMA_fast > SMA_slow.

    days_since_cross is 0 on the first day of that stretch (golden cross or the
    first bar where both SMAs are valid and already bullish) and increments
    while the stretch continues. This avoids missing regimes whose cross
    happened before the warm-up window started.
    """
    closes = [b.close for b in bars]
    rows: list[IndicatorRow] = []
    prev_bullish: bool | None = None  # None => prior SMAs not available

    for i, bar in enumerate(bars):
        sma20 = _sma(closes, cfg.sma_fast, i)
        sma50 = _sma(closes, cfg.sma_slow, i)

        golden = False
        bullish = False
        if sma20 is not None and sma50 is not None:
            bullish = sma20 > sma50
            if i > 0:
                prev20 = _sma(closes, cfg.sma_fast, i - 1)
                prev50 = _sma(closes, cfg.sma_slow, i - 1)
                if prev20 is not None and prev50 is not None:
                    golden = prev20 <= prev50 and sma20 > sma50

        if bullish:
            # Continue streak, or start at 0 on cross / first valid bullish bar
            if prev_bullish is True and rows and rows[-1].days_since_cross is not None:
                days = rows[-1].days_since_cross + 1
            else:
                days = 0
            regime_active = True
        else:
            days = None
            regime_active = False

        can_trade = (
            regime_active
            and days is not None
            and days < cfg.max_days_since_cross
        )

        rows.append(
            IndicatorRow(
                bar_date=bar.date,
                close=bar.close,
                sma20=sma20,
                sma50=sma50,
                golden_cross=golden,
                bullish=bullish,
                days_since_cross=days,
                regime_active=regime_active,
                can_trade=can_trade,
            )
        )
        prev_bullish = bullish if (sma20 is not None and sma50 is not None) else None
    return rows


def backtest_instrument(
    ticker: str, bars: list[PriceBar], cfg: BacktestConfig
) -> InstrumentResult:
    """Run the strategy on a single instrument's daily close series."""
    all_rows = build_indicators(bars, cfg)
    window = [
        r
        for r in all_rows
        if cfg.start_date <= r.bar_date <= cfg.resolved_end_date()
    ]
    if not window:
        raise ValueError(f"No bars in backtest window for {ticker}")

    cash = float(cfg.initial_capital_per_position)
    pos = PositionState()
    trades: list[Trade] = []
    equity_points: list[tuple[date, float]] = []
    total_realized = 0.0
    total_commission = 0.0
    n_round_trips = 0
    prev_regime = False

    def record(
        dt: date,
        side: Side,
        reason: str,
        price: float,
        qty: float,
        realized: float,
        days_since: int | None,
        notes: str = "",
    ) -> None:
        nonlocal cash, total_realized, total_commission
        commission = cfg.commission_per_order
        if side is Side.BUY:
            cash -= price * qty + commission
        else:
            cash += price * qty - commission
        total_realized += realized
        total_commission += commission
        trades.append(
            Trade(
                ticker=ticker,
                trade_date=dt,
                side=side,
                reason=reason,
                price=price,
                quantity=qty,
                commission=commission,
                cash_after=cash,
                position_after=pos.quantity,
                entry_price=pos.entry_price,
                realized_pnl=realized,
                days_since_cross=days_since,
                notes=notes,
            )
        )

    for row in window:
        close = row.close
        sma20 = row.sma20
        days_int = row.days_since_cross
        regime = row.regime_active
        can_trade = row.can_trade

        if regime and not prev_regime:
            pos.has_exited_in_regime = False
        prev_regime = regime

        if sma20 is None or row.sma50 is None:
            equity_points.append((row.bar_date, cash + pos.quantity * close))
            continue

        # 1) Forced second-leg of spike exit
        if pos.pending_spike_qty > 0 and pos.quantity > 0:
            sell_qty = min(pos.pending_spike_qty, pos.quantity)
            basis = pos.cost_basis_per_share or pos.entry_price or close
            realized = (close - basis) * sell_qty
            pos.quantity -= sell_qty
            pos.pending_spike_qty = 0.0
            record(
                row.bar_date,
                Side.SELL,
                "SPIKE_DAY2",
                close,
                sell_qty,
                realized,
                days_int,
                notes="Remaining 50% after prior-day spike",
            )
            if pos.quantity <= 1e-12:
                pos.quantity = 0.0
                pos.entry_price = None
                pos.cost_basis_per_share = None
                pos.has_exited_in_regime = True
                n_round_trips += 1

        # 2) Exit rules while long
        if pos.quantity > 0:
            if close < sma20:
                sell_qty = pos.quantity
                basis = pos.cost_basis_per_share or pos.entry_price or close
                realized = (close - basis) * sell_qty
                pos.quantity = 0.0
                pos.pending_spike_qty = 0.0
                pos.entry_price = None
                pos.cost_basis_per_share = None
                pos.has_exited_in_regime = True
                record(
                    row.bar_date,
                    Side.SELL,
                    "BELOW_SMA20",
                    close,
                    sell_qty,
                    realized,
                    days_int,
                    notes="Close fell below SMA20",
                )
                n_round_trips += 1
            elif (
                close >= sma20 * (1.0 + cfg.spike_pct)
                and pos.pending_spike_qty == 0.0
            ):
                # Spike vs SMA20 on this day (not vs entry price)
                premium = (close / sma20) - 1.0
                sell_qty = pos.quantity * 0.5
                if cfg.whole_shares_only:
                    sell_qty = float(int(pos.quantity // 2))
                    if sell_qty < 1 and pos.quantity >= 1:
                        sell_qty = pos.quantity
                basis = pos.cost_basis_per_share or pos.entry_price or close
                realized = (close - basis) * sell_qty
                pos.quantity -= sell_qty
                record(
                    row.bar_date,
                    Side.SELL,
                    "SPIKE_DAY1",
                    close,
                    sell_qty,
                    realized,
                    days_int,
                    notes=(
                        f"Close >= {cfg.spike_pct:.0%} above SMA20 "
                        f"({premium:.2%} over SMA20 {sma20:.4f})"
                    ),
                )
                if pos.quantity <= 1e-12:
                    pos.quantity = 0.0
                    pos.entry_price = None
                    pos.cost_basis_per_share = None
                    pos.pending_spike_qty = 0.0
                    pos.has_exited_in_regime = True
                    n_round_trips += 1
                else:
                    pos.pending_spike_qty = pos.quantity

        # 3) Entries when flat
        if pos.quantity == 0 and can_trade and cash > cfg.commission_per_order:
            enter = False
            reason = ""
            notes = ""

            if not pos.has_exited_in_regime:
                if close > sma20:
                    enter = True
                    reason = "ENTRY_INITIAL"
                    notes = "First long in bullish regime (close > SMA20)"
            else:
                dist = abs(close / sma20 - 1.0)
                if dist <= cfg.reentry_band_pct and close > sma20:
                    enter = True
                    reason = "ENTRY_REENTRY"
                    notes = f"Re-entry within {cfg.reentry_band_pct:.0%} of SMA20"

            if enter:
                budget = cash - cfg.commission_per_order
                if cfg.whole_shares_only:
                    qty = float(int(budget // close))
                else:
                    qty = budget / close
                if qty > 0:
                    pos.quantity = qty
                    pos.entry_price = close
                    pos.cost_basis_per_share = close
                    pos.pending_spike_qty = 0.0
                    record(
                        row.bar_date,
                        Side.BUY,
                        reason,
                        close,
                        qty,
                        0.0,
                        days_int,
                        notes=notes,
                    )

        equity_points.append((row.bar_date, cash + pos.quantity * close))

    final_equity = equity_points[-1][1] if equity_points else cash
    return InstrumentResult(
        ticker=ticker,
        trades=trades,
        equity_curve=equity_points,
        signals=window,
        initial_capital=cfg.initial_capital_per_position,
        final_equity=final_equity,
        total_realized_pnl=total_realized,
        total_commission=total_commission,
        n_orders=len(trades),
        n_round_trips=n_round_trips,
    )


def summarize_results(results: list[InstrumentResult]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for r in results:
        open_pnl = r.final_equity - r.initial_capital
        rows.append(
            {
                "ticker": r.ticker,
                "initial_capital": r.initial_capital,
                "final_equity": round(r.final_equity, 2),
                "total_return_pct": round(
                    100.0 * (r.final_equity / r.initial_capital - 1.0), 2
                ),
                "realized_pnl": round(r.total_realized_pnl, 2),
                "mtm_pnl": round(open_pnl, 2),
                "total_commission": round(r.total_commission, 2),
                "n_orders": r.n_orders,
                "n_round_trips": r.n_round_trips,
                "n_trades_log": len(r.trades),
            }
        )
    return rows
