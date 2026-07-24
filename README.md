# SMA Regime Long-Only Backtester

A daily, close-only backtesting tool that helps traders **optimise how to ride a bull market** in an underlying asset or stock.

It uses **basic trend following**, but combines that with clearer rules for **when to exit** and **when to re-enter**, grounded in **historic price behaviour**. For example, if price is about **8% above the 20-day SMA** and that stretch is **rare** for the instrument, the strategy treats it as a signal to **exit** (take profit on the extension). The tool also only allows new risk when the trend is **not too mature**, using **price and time** together so you can stay aligned with the trend while still having disciplined entry and exit points.

## Why this exists

Trend following alone often leaves two hard questions open:

1. **When is the move “too extended” to keep holding full size?**  
2. **When is it still early enough in the bullish regime to put on risk?**

This tool answers those with simple, transparent rules:

| Idea | How it is used |
|------|----------------|
| **Trend** | Bullish regime while **SMA20 stays above SMA50** |
| **Time** | Prefer entries while **days since the regime started &lt; 60** (trend not too mature) |
| **Price (entry)** | First entry when **close &gt; SMA20**; re-entry only when price is **near** SMA20 (default within 2%) |
| **Price (exit)** | Full exit if **close &lt; SMA20**; staged **spike exit** when close is a rare % above SMA20 |

**Auto spike (default):** look at the prior ~12 months of daily % of close above SMA20, and pick a threshold that occurs only a few times a year (configurable). For a name like **XLE**, that often lands around **7–8%**.

## Platform

Local web UI: configure ticker, capital, costs, and strategy parameters, then run a backtest with charts, equity curve, and a full trade log.

![SMA Regime Backtester web UI](screenshot/backtester.png)

## Strategy rules (detail)

1. Compute **SMA20** and **SMA50** from close prices.
2. **Bullish regime** = continuous stretch where SMA20 stays above SMA50.
3. Track **days since the start of that stretch**; new entries only when `days_since_cross < 60`.
4. **Initial entry**: `close > SMA20`, flat, regime active, days &lt; 60.
5. **Re-entry** after an exit in the same regime: close within **2%** of SMA20 and still above SMA20.
6. **Exit**: full position if `close < SMA20`.
7. **Spike**: if `close ≥ SMA20 × (1 + spike%)`, sell **50%** that day and the remaining **50%** next session.

## Look-ahead

Indicators on day *t* use closes through *t* only. Signals and fills use the same-day close (EOD assumption). Auto spike is calibrated on history **before** the backtest start date.

## Defaults

| Parameter | Value |
|-----------|-------|
| Capital / position | 10,000 |
| Commission / order | 3 |
| Spike | Auto (~3 rare SMA20 stretch events / 12 months) |
| Web default ticker | XLE |

Daily prices come from Yahoo Finance. LSE `.L` quotes in pence are converted to major units when needed.

## Web app (recommended)

```powershell
cd path\to\sma-regime-backtest
python -m pip install -r requirements.txt
python app.py
# or: .\start-app.ps1
```

Open **http://127.0.0.1:8765**

Configure ticker(s), dates, capital, commission, SMAs, max days since cross, re-entry band, and auto/manual spike. Run a backtest to see KPIs, price/SMA chart with trade markers, equity curve, and the full trade log.

## CLI

```powershell
python main.py
python main.py --tickers XLE XLP --capital 10000 --commission 3
python test_strategy.py
python test_feature_switch_ticker.py
```

Outputs under `output/`:

- `trades.csv` — every fill (date, side, price, qty, commission, P&L, reason)
- `summary.csv` — per-instrument performance
- `equity_curve.csv` — daily mark-to-market equity
- `run_meta.json` — run configuration

## Project layout

| Path | Role |
|------|------|
| `app.py` | Local web UI server |
| `engine.py` | Shared backtest runner |
| `strategy.py` | SMA regime / entry / exit logic |
| `spike.py` | Auto spike calibration |
| `data.py` | Yahoo daily close download |
| `ticker_session.py` | User ticker switch helper |
| `web/` | UI assets |

## Disclaimer

This is research / education software, not investment advice. Past backtests do not guarantee future results. Always validate data and assumptions for your own market and broker costs.
