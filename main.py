"""
CLI entry point: backtest long-only SMA bullish-regime strategy.

Examples
--------
  python main.py
  python main.py --tickers AZN.L SHEL.L BP.L
  python main.py --capital 10000 --commission 3
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from config import BacktestConfig
from engine import run_backtest


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SMA20/50 bullish-regime long-only backtest")
    p.add_argument("--tickers", nargs="+", default=None, help="Yahoo Finance tickers")
    p.add_argument("--capital", type=float, default=None, help="Initial capital/pos")
    p.add_argument("--commission", type=float, default=None, help="Commission/order")
    p.add_argument("--start", type=str, default="2025-01-01", help="Start YYYY-MM-DD")
    p.add_argument("--end", type=str, default=None, help="End YYYY-MM-DD (default today)")
    p.add_argument(
        "--spike",
        type=float,
        default=None,
        help="Manual spike %% above SMA20 (disables auto spike)",
    )
    p.add_argument(
        "--no-auto-spike",
        action="store_true",
        help="Disable auto spike calibration",
    )
    p.add_argument("--out", type=str, default="output", help="Output directory")
    return p.parse_args()


def build_config(args: argparse.Namespace) -> BacktestConfig:
    cfg = BacktestConfig()
    if args.tickers:
        cfg.tickers = tuple(args.tickers)
    if args.capital is not None:
        cfg.initial_capital_per_position = float(args.capital)
    if args.commission is not None:
        cfg.commission_per_order = float(args.commission)
    cfg.start_date = date.fromisoformat(args.start)
    if args.end:
        cfg.end_date = date.fromisoformat(args.end)
    if args.spike is not None:
        spike = float(args.spike)
        cfg.spike_pct = spike / 100.0 if spike > 1 else spike
        cfg.auto_spike = False
    if args.no_auto_spike:
        cfg.auto_spike = False
    return cfg


def write_csv(
    path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None
) -> None:
    if not rows:
        fields = fieldnames or []
        with path.open("w", newline="", encoding="utf-8") as f:
            if fields:
                csv.DictWriter(f, fieldnames=fields).writeheader()
        return
    fields = fieldnames or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    args = parse_args()
    cfg = build_config(args)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    end = cfg.resolved_end_date()
    print("=" * 72)
    print("SMA Regime Long-Only Backtest")
    print("=" * 72)
    print(f"Instruments : {', '.join(cfg.tickers)}")
    print(f"Period      : {cfg.start_date.isoformat()} -> {end.isoformat()}")
    print(f"Capital/pos : {cfg.initial_capital_per_position:,.2f}")
    print(f"Commission  : {cfg.commission_per_order:,.2f} / order")
    print(
        f"Rules       : SMA{cfg.sma_fast}/{cfg.sma_slow}, "
        f"days_since_cross < {cfg.max_days_since_cross}"
    )
    spike_label = (
        f"auto (max {cfg.spike_max_events_per_year}/yr)"
        if cfg.auto_spike
        else f"{cfg.spike_pct:.1%}"
    )
    print(
        f"              re-entry band {cfg.reentry_band_pct:.0%}, spike {spike_label}"
    )
    print("-" * 72)

    print("Running backtest…")
    result = run_backtest(cfg)

    summary = result["summary"]
    trades = result["trades"]
    spike_cal = result.get("spike_calibration") or {}

    # Equity from charts
    equity_rows: list[dict[str, Any]] = []
    tickers = result["config"]["tickers"]
    by_date: dict[str, dict[str, Any]] = {}
    for t in tickers:
        for pt in result["charts"][t]["equity"]:
            d = pt["date"]
            if d not in by_date:
                by_date[d] = {"date": d}
            by_date[d][t] = pt["equity"]
    for d in sorted(by_date):
        row = by_date[d]
        total = 0.0
        for t in tickers:
            if t in row and row[t] != "":
                total += float(row[t])
        row["portfolio"] = round(total, 2)
        equity_rows.append(row)

    summary_path = out_dir / "summary.csv"
    trades_path = out_dir / "trades.csv"
    equity_path = out_dir / "equity_curve.csv"
    meta_path = out_dir / "run_meta.json"

    write_csv(summary_path, summary)
    write_csv(trades_path, trades)
    write_csv(equity_path, equity_rows)
    meta_path.write_text(json.dumps(result["config"] | {
        "portfolio": result["portfolio"],
        "spike_calibration": spike_cal,
    }, indent=2), encoding="utf-8")

    print()
    print("Per-instrument summary")
    if summary:
        headers = list(summary[0].keys())
        print("  ".join(f"{h:>14}" for h in headers))
        for row in summary:
            cells = []
            for h in headers:
                v = row[h]
                cells.append(f"{v:>14}" if not isinstance(v, float) else f"{v:>14.2f}")
            print("  ".join(cells))

    if spike_cal:
        print()
        print("Spike calibration")
        for t, m in spike_cal.items():
            print(
                f"  {t}: {m['spike_pct_display']}% "
                f"({'auto' if m.get('auto') else 'manual'}) — {m.get('notes', '')}"
            )

    print()
    p = result["portfolio"]
    print(
        f"Portfolio  initial {p['initial']:,.2f}  final {p['final']:,.2f}  "
        f"return {p['return_pct']:+.2f}%  orders {p['total_orders']}  "
        f"fees {p['total_commission']:,.2f}"
    )
    print()
    if not trades:
        print("No trades generated in this window.")
    else:
        print(f"Trade log ({len(trades)} fills) — first 15 rows:")
        keys = [
            "date",
            "ticker",
            "side",
            "reason",
            "price",
            "quantity",
            "realized_pnl",
            "days_since_cross",
        ]
        print("  ".join(f"{k:>14}" for k in keys))
        for t in trades[:15]:
            print("  ".join(f"{str(t.get(k, '')):>14}" for k in keys))
        if len(trades) > 15:
            print(f"... ({len(trades) - 15} more rows in {trades_path})")
    print()
    print(f"Wrote {summary_path}")
    print(f"Wrote {trades_path}")
    print(f"Wrote {equity_path}")
    print(f"Wrote {meta_path}")
    print("=" * 72)


if __name__ == "__main__":
    main()
