"""Shared backtest runner used by CLI and the web app."""

from __future__ import annotations

from copy import replace
from datetime import date, timedelta
from typing import Any

from config import BacktestConfig
from data import fetch_close_prices
from spike import calibrate_spike_pct
from strategy import backtest_instrument, summarize_results


def run_backtest(cfg: BacktestConfig) -> dict[str, Any]:
    """
    Execute the strategy for all tickers in cfg and return a JSON-serializable
    payload for the UI / API.
    """
    end = cfg.resolved_end_date()
    if not cfg.tickers:
        raise ValueError("At least one ticker is required.")
    if cfg.start_date > end:
        raise ValueError("Start date must be on or before end date.")
    if cfg.sma_fast < 1 or cfg.sma_slow < 1:
        raise ValueError("SMA windows must be >= 1.")
    if cfg.sma_fast >= cfg.sma_slow:
        raise ValueError("Fast SMA must be shorter than slow SMA.")
    if cfg.initial_capital_per_position <= 0:
        raise ValueError("Initial capital must be positive.")
    if cfg.commission_per_order < 0:
        raise ValueError("Commission cannot be negative.")
    if cfg.max_days_since_cross < 1:
        raise ValueError("Max days since cross must be >= 1.")
    if not (0 < cfg.reentry_band_pct <= 1):
        raise ValueError("Re-entry band must be between 0 and 100%.")
    if not cfg.auto_spike and not (0 < cfg.spike_pct <= 1):
        raise ValueError("Spike threshold must be between 0 and 100%.")
    if cfg.auto_spike and cfg.spike_max_events_per_year < 1:
        raise ValueError("spike_max_events_per_year must be >= 1.")

    price_map = fetch_close_prices(
        cfg.tickers,
        cfg.start_date,
        end,
        sma_slow=cfg.sma_slow,
        max_days_since_cross=cfg.max_days_since_cross,
        spike_lookback_days=cfg.spike_lookback_days if cfg.auto_spike else 0,
    )

    results = []
    spike_meta: dict[str, Any] = {}
    # Calibrate using history up to the day before the backtest window (no look-ahead)
    as_of = cfg.start_date - timedelta(days=1)

    for ticker, bars in price_map.items():
        inst_cfg = cfg
        if cfg.auto_spike:
            cal = calibrate_spike_pct(
                bars,
                as_of=as_of,
                sma_window=cfg.sma_fast,
                lookback_days=cfg.spike_lookback_days,
                max_events_per_year=cfg.spike_max_events_per_year,
            )
            inst_cfg = replace(cfg, spike_pct=cal.spike_pct, auto_spike=False)
            spike_meta[ticker] = {
                "auto": True,
                "spike_pct": cal.spike_pct,
                "spike_pct_display": cal.spike_pct_display,
                "lookback_start": cal.lookback_start.isoformat(),
                "lookback_end": cal.lookback_end.isoformat(),
                "sample_days": cal.sample_days,
                "positive_deviation_days": cal.positive_deviation_days,
                "max_events_per_year": cal.max_events_per_year,
                "method": cal.method,
                "notes": cal.notes,
            }
        else:
            spike_meta[ticker] = {
                "auto": False,
                "spike_pct": cfg.spike_pct,
                "spike_pct_display": round(cfg.spike_pct * 100.0, 2),
                "notes": "Manual spike threshold",
            }

        result = backtest_instrument(ticker, bars, inst_cfg)
        results.append(result)

    summary = summarize_results(results)
    # Attach effective spike to summary rows
    for row in summary:
        t = row["ticker"]
        if t in spike_meta:
            row["spike_pct"] = spike_meta[t]["spike_pct_display"]
            row["spike_auto"] = spike_meta[t]["auto"]

    trades = [t.to_dict() for r in results for t in r.trades]

    charts: dict[str, Any] = {}
    for r in results:
        price_series = []
        for row in r.signals:
            price_series.append(
                {
                    "date": row.bar_date.isoformat(),
                    "close": round(row.close, 6),
                    "sma20": None if row.sma20 is None else round(row.sma20, 6),
                    "sma50": None if row.sma50 is None else round(row.sma50, 6),
                    "regime_active": row.regime_active,
                    "days_since_cross": row.days_since_cross,
                    "can_trade": row.can_trade,
                }
            )
        equity = [
            {"date": d.isoformat(), "equity": round(eq, 2)} for d, eq in r.equity_curve
        ]
        trade_markers = [
            {
                "date": t.trade_date.isoformat(),
                "side": t.side.value,
                "reason": t.reason,
                "price": round(t.price, 6),
                "quantity": round(t.quantity, 6),
            }
            for t in r.trades
        ]
        bullish_days = sum(1 for p in price_series if p.get("regime_active"))
        can_trade_days = sum(1 for p in price_series if p.get("can_trade"))
        charts[r.ticker] = {
            "prices": price_series,
            "equity": equity,
            "trades": trade_markers,
            "stats": {
                "bars": len(price_series),
                "regime_days": bullish_days,
                "can_trade_days": can_trade_days,
                "n_orders": r.n_orders,
                "spike_pct": spike_meta.get(r.ticker, {}).get("spike_pct_display"),
                "spike_auto": spike_meta.get(r.ticker, {}).get("auto"),
            },
            "spike": spike_meta.get(r.ticker),
        }

    port_init = cfg.initial_capital_per_position * len(results)
    port_final = float(sum(s["final_equity"] for s in summary)) if summary else 0.0
    port_ret = 100.0 * (port_final / port_init - 1.0) if port_init else 0.0

    # Representative spike for single-ticker runs
    primary_spike = None
    if len(spike_meta) == 1:
        primary_spike = next(iter(spike_meta.values()))["spike_pct"]
    elif not cfg.auto_spike:
        primary_spike = cfg.spike_pct

    return {
        "ok": True,
        "config": {
            "tickers": list(price_map.keys()),
            "requested_tickers": list(cfg.tickers),
            "start_date": cfg.start_date.isoformat(),
            "end_date": end.isoformat(),
            "initial_capital_per_position": cfg.initial_capital_per_position,
            "commission_per_order": cfg.commission_per_order,
            "sma_fast": cfg.sma_fast,
            "sma_slow": cfg.sma_slow,
            "max_days_since_cross": cfg.max_days_since_cross,
            "reentry_band_pct": cfg.reentry_band_pct,
            "spike_pct": primary_spike,
            "auto_spike": cfg.auto_spike,
            "spike_max_events_per_year": cfg.spike_max_events_per_year,
            "spike_lookback_days": cfg.spike_lookback_days,
            "whole_shares_only": cfg.whole_shares_only,
            "spike_by_ticker": {
                t: m["spike_pct_display"] for t, m in spike_meta.items()
            },
        },
        "spike_calibration": spike_meta,
        "portfolio": {
            "initial": round(port_init, 2),
            "final": round(port_final, 2),
            "return_pct": round(port_ret, 2),
            "total_orders": int(sum(s["n_orders"] for s in summary)) if summary else 0,
            "total_commission": round(
                float(sum(s["total_commission"] for s in summary)) if summary else 0.0, 2
            ),
        },
        "summary": summary,
        "trades": trades,
        "charts": charts,
    }


def config_from_payload(payload: dict[str, Any]) -> BacktestConfig:
    """Map a JSON request body to BacktestConfig."""
    tickers_raw = payload.get("tickers", "XLE")
    if isinstance(tickers_raw, str):
        tickers = tuple(
            t.strip().upper() for t in tickers_raw.replace(",", " ").split() if t.strip()
        )
    elif isinstance(tickers_raw, (list, tuple)):
        tickers = tuple(str(t).strip().upper() for t in tickers_raw if str(t).strip())
    else:
        raise ValueError("tickers must be a string or list")

    start_s = payload.get("start_date") or "2025-01-01"
    end_s = payload.get("end_date") or None

    reentry = float(payload.get("reentry_band_pct", 2.0))
    spike = float(payload.get("spike_pct", 5.0))
    # Accept either percent (2) or fraction (0.02)
    if reentry > 1:
        reentry = reentry / 100.0
    if spike > 1:
        spike = spike / 100.0

    auto_raw = payload.get("auto_spike", True)
    if isinstance(auto_raw, str):
        auto_spike = auto_raw.strip().lower() in ("1", "true", "yes", "on")
    else:
        auto_spike = bool(auto_raw)

    return BacktestConfig(
        tickers=tickers,
        initial_capital_per_position=float(
            payload.get("initial_capital_per_position", 10_000)
        ),
        commission_per_order=float(payload.get("commission_per_order", 3)),
        sma_fast=int(payload.get("sma_fast", 20)),
        sma_slow=int(payload.get("sma_slow", 50)),
        max_days_since_cross=int(payload.get("max_days_since_cross", 60)),
        reentry_band_pct=reentry,
        spike_pct=spike,
        auto_spike=auto_spike,
        spike_max_events_per_year=int(payload.get("spike_max_events_per_year", 3)),
        spike_lookback_days=int(payload.get("spike_lookback_days", 365)),
        start_date=date.fromisoformat(str(start_s)),
        end_date=date.fromisoformat(str(end_s)) if end_s else None,
        whole_shares_only=bool(payload.get("whole_shares_only", True)),
    )
