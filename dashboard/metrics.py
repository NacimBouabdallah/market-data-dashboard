"""Financial metrics for the dashboard.

Pure pandas functions: no Streamlit and no database, so they are easy to test.

Definitions:
    daily return       r_t = close_t / close_{t-1} - 1
    moving average     mean of the last n closes (n = 20 and 50)
    volatility         std of the last 20 daily returns * sqrt(periods per year)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

# Observations per year, used to annualize volatility.
PERIODS_PER_YEAR = {"stock": 252, "etf": 252, "fx": 260, "crypto": 365}

MA_SHORT_WINDOW = 20
MA_LONG_WINDOW = 50
VOLATILITY_WINDOW = 20
KPI_VOLATILITY_WINDOW = 30


def periods_per_year(asset_class: str) -> int:
    """Return the number of daily observations per year for an asset class."""
    return PERIODS_PER_YEAR.get(asset_class, 252)


def add_indicators(prices: pd.DataFrame, periods: int) -> pd.DataFrame:
    """Add daily return, 20/50-day moving averages and annualized 20-day volatility.

    Args:
        prices: Rows for ONE asset, with at least ``date`` and ``close`` columns.
        periods: Observations per year (see :func:`periods_per_year`).

    Returns:
        A sorted copy with columns ``daily_return``, ``ma_20``, ``ma_50`` and
        ``volatility_20d``. Values stay empty (NaN) until a full window of data
        is available, so an "MA50" is never computed from fewer than 50 closes.
    """
    frame = prices.sort_values("date").reset_index(drop=True).copy()
    frame["daily_return"] = frame["close"] / frame["close"].shift(1) - 1
    frame["ma_20"] = frame["close"].rolling(MA_SHORT_WINDOW, min_periods=MA_SHORT_WINDOW).mean()
    frame["ma_50"] = frame["close"].rolling(MA_LONG_WINDOW, min_periods=MA_LONG_WINDOW).mean()
    frame["volatility_20d"] = (
        frame["daily_return"].rolling(VOLATILITY_WINDOW, min_periods=VOLATILITY_WINDOW).std()
        * math.sqrt(periods)
    )
    return frame


@dataclass(frozen=True)
class Kpis:
    """Headline numbers for one asset (percentages are in percent, e.g. 1.5 = 1.5%)."""

    last_date: pd.Timestamp
    last_price: float
    daily_change_pct: float
    volatility_30d_pct: float
    distance_from_ma50_pct: float


def compute_kpis(indicators: pd.DataFrame, periods: int) -> Kpis:
    """Compute the KPI cards from the output of :func:`add_indicators`.

    Raises:
        ValueError: If there is no data.
    """
    if indicators.empty:
        raise ValueError("Cannot compute KPIs without data")

    last = indicators.iloc[-1]
    recent_returns = indicators["daily_return"].dropna().tail(KPI_VOLATILITY_WINDOW)
    if len(recent_returns) == KPI_VOLATILITY_WINDOW:
        volatility_30d = recent_returns.std() * math.sqrt(periods)
    else:
        volatility_30d = float("nan")

    return Kpis(
        last_date=last["date"],
        last_price=float(last["close"]),
        daily_change_pct=float(last["daily_return"]) * 100,
        volatility_30d_pct=float(volatility_30d) * 100,
        distance_from_ma50_pct=(float(last["close"]) / float(last["ma_50"]) - 1) * 100,
    )


def volatility_alerts(indicators_by_symbol: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """List assets whose current 20-day volatility is above their own historical average.

    Each asset is compared with itself: crypto is always more volatile than a
    stock index, so a common threshold would flag crypto every single day.

    Returns:
        Columns symbol, current_volatility, average_volatility, ratio
        (annualized volatilities as fractions), sorted by ratio, highest first.
    """
    columns = ["symbol", "current_volatility", "average_volatility", "ratio"]
    rows = []
    for symbol, frame in indicators_by_symbol.items():
        history = frame["volatility_20d"].dropna()
        if history.empty:
            continue
        current = float(history.iloc[-1])
        average = float(history.mean())
        if current > average:
            rows.append(
                {"symbol": symbol, "current_volatility": current, "average_volatility": average, "ratio": current / average}
            )
    return pd.DataFrame(rows, columns=columns).sort_values("ratio", ascending=False).reset_index(drop=True)