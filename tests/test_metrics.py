"""Tests for dashboard metrics, checked against values calculated by hand."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from dashboard.metrics import add_indicators, compute_kpis, periods_per_year, volatility_alerts


def make_prices(closes: list[float]) -> pd.DataFrame:
    """Build a one-asset price table with consecutive daily dates."""
    return pd.DataFrame({"date": pd.date_range("2026-01-01", periods=len(closes), freq="D"), "close": closes})


def closes_from_returns(returns: list[float], start: float = 100.0) -> list[float]:
    """Turn a list of daily returns into a price path."""
    closes = [start]
    for daily_return in returns:
        closes.append(closes[-1] * (1 + daily_return))
    return closes


def test_daily_return() -> None:
    result = add_indicators(make_prices([100.0, 110.0, 99.0]), periods=252)
    assert math.isnan(result.loc[0, "daily_return"])
    assert result.loc[1, "daily_return"] == pytest.approx(0.10)
    assert result.loc[2, "daily_return"] == pytest.approx(-0.10)


def test_moving_averages_need_a_full_window() -> None:
    result = add_indicators(make_prices([float(i) for i in range(1, 61)]), periods=252)
    assert math.isnan(result.loc[18, "ma_20"])  # only 19 closes so far
    assert result.loc[19, "ma_20"] == pytest.approx(10.5)  # mean of 1..20
    assert math.isnan(result.loc[48, "ma_50"])
    assert result.loc[49, "ma_50"] == pytest.approx(25.5)  # mean of 1..50


def test_volatility_matches_hand_calculation() -> None:
    # 20 returns alternating +1% / -1%: mean 0, sample std = 0.01 * sqrt(20 / 19).
    closes = closes_from_returns([0.01, -0.01] * 10)
    result = add_indicators(make_prices(closes), periods=252)
    expected = 0.01 * math.sqrt(20 / 19) * math.sqrt(252)
    assert result["volatility_20d"].iloc[-1] == pytest.approx(expected, rel=1e-9)


def test_crypto_is_annualized_with_365_days() -> None:
    prices = make_prices(closes_from_returns([0.02, -0.01] * 10))
    stock_volatility = add_indicators(prices, periods_per_year("stock"))["volatility_20d"].iloc[-1]
    crypto_volatility = add_indicators(prices, periods_per_year("crypto"))["volatility_20d"].iloc[-1]
    assert crypto_volatility / stock_volatility == pytest.approx(math.sqrt(365 / 252))


def test_unknown_asset_class_defaults_to_252() -> None:
    assert periods_per_year("bond") == 252


def test_kpis_on_known_series() -> None:
    data = add_indicators(make_prices([float(i) for i in range(1, 61)]), periods=252)
    kpis = compute_kpis(data, periods=252)
    assert kpis.last_price == 60.0
    assert kpis.daily_change_pct == pytest.approx((60 / 59 - 1) * 100)
    assert kpis.distance_from_ma50_pct == pytest.approx((60 / 35.5 - 1) * 100)  # MA50 = mean of 11..60
    assert not math.isnan(kpis.volatility_30d_pct)


def test_kpis_are_nan_without_enough_history() -> None:
    data = add_indicators(make_prices([float(i) for i in range(1, 21)]), periods=252)
    kpis = compute_kpis(data, periods=252)
    assert math.isnan(kpis.volatility_30d_pct)  # only 19 returns, 30 needed
    assert math.isnan(kpis.distance_from_ma50_pct)  # no 50-day average yet


def test_alert_when_current_volatility_is_above_own_average() -> None:
    indicators = {
        "HOT": pd.DataFrame({"volatility_20d": [0.10, 0.10, 0.10, 0.50]}),  # average 0.20, now 0.50
        "CALM": pd.DataFrame({"volatility_20d": [0.30, 0.30, 0.10]}),  # now below its average
    }
    alerts = volatility_alerts(indicators)
    assert list(alerts["symbol"]) == ["HOT"]
    assert alerts.loc[0, "ratio"] == pytest.approx(2.5)


def test_no_alerts_returns_empty_table_with_columns() -> None:
    alerts = volatility_alerts({"CALM": pd.DataFrame({"volatility_20d": [0.3, 0.1]})})
    assert alerts.empty
    assert list(alerts.columns) == ["symbol", "current_volatility", "average_volatility", "ratio"]