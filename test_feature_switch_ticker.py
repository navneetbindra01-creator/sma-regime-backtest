"""
Feature: User switches between different tickers

  Given user wants to change ticker from XLE (default)
  When user enters another ticker e.g. XLP
  Then the app should fetch and retrieve XLP data from the same source(s)
       and run the calculations
  AND the app returns no error
"""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

# Product surface under test (must exist for the feature to pass)
from ticker_session import DEFAULT_TICKER, run_for_ticker


def test_default_ticker_is_xle():
    assert DEFAULT_TICKER == "XLE"


def test_user_switches_ticker_from_xle_to_xlp():
    """
    Given user starts from the default ticker XLE
    When user enters another ticker XLP
    Then the app fetches XLP from the same price source and runs the backtest
    And the app returns no error
    """
    # Given — default ticker session works (same pipeline)
    default_result = run_for_ticker(
        DEFAULT_TICKER,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 4, 1),
    )
    assert default_result["ok"] is True
    assert DEFAULT_TICKER in default_result["config"]["tickers"]
    assert "error" not in default_result

    # When — user switches to XLP (must hit the real fetch path with XLP)
    fetched_tickers: list[tuple] = []

    from data import fetch_close_prices as real_fetch

    def tracking_fetch(tickers, *args, **kwargs):
        fetched_tickers.append(tuple(tickers))
        return real_fetch(tickers, *args, **kwargs)

    with patch("engine.fetch_close_prices", side_effect=tracking_fetch):
        result = run_for_ticker(
            "XLP",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 4, 1),
        )

    # Then — no error, XLP data retrieved, calculations present
    assert result.get("ok") is True, result.get("error", result)
    assert "error" not in result
    assert result["config"]["tickers"] == ["XLP"]
    assert "XLP" in result["charts"]
    prices = result["charts"]["XLP"]["prices"]
    assert len(prices) > 0, "expected XLP price series after fetch"
    assert all("close" in p for p in prices)
    assert "portfolio" in result
    assert "summary" in result
    assert result["summary"][0]["ticker"] == "XLP"

    # Same source path: fetch was invoked for XLP (not stuck on XLE)
    assert fetched_tickers, "expected price fetch to be called"
    assert any("XLP" in t for t in fetched_tickers), fetched_tickers
    assert not any(
        set(t) == {"XLE"} for t in fetched_tickers
    ), "switch must not only fetch default XLE"


def test_switch_ticker_via_api_payload_returns_no_error():
    """API-shaped payload (as the web app posts) must accept a non-default ticker."""
    from engine import config_from_payload, run_backtest

    payload = {
        "tickers": "XLP",
        "start_date": "2026-01-01",
        "end_date": "2026-04-01",
        "initial_capital_per_position": 10_000,
        "commission_per_order": 3,
        "auto_spike": True,
        "whole_shares_only": True,
    }
    cfg = config_from_payload(payload)
    assert cfg.tickers == ("XLP",)
    # Intentionally require ticker_session to own the user-facing switch
    result = run_for_ticker("XLP", start_date=date(2026, 1, 1), end_date=date(2026, 4, 1))
    assert result["ok"] is True
    assert result["config"]["tickers"] == ["XLP"]


if __name__ == "__main__":
    # Minimal runner without requiring pytest CLI
    test_default_ticker_is_xle()
    print("test_default_ticker_is_xle OK")
    test_user_switches_ticker_from_xle_to_xlp()
    print("test_user_switches_ticker_from_xle_to_xlp OK")
    test_switch_ticker_via_api_payload_returns_no_error()
    print("test_switch_ticker_via_api_payload_returns_no_error OK")
    print("All feature tests passed.")
