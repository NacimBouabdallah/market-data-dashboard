"""Streamlit monitoring dashboard. Reads only from the database.

Run from the project root:
    python -m streamlit run dashboard/app.py
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.exc import OperationalError

from dashboard.data import load_assets, load_prices
from dashboard.metrics import (
    KPI_VOLATILITY_WINDOW,
    add_indicators,
    compute_kpis,
    periods_per_year,
    volatility_alerts,
)
from db.storage import get_engine
from scraper.config import load_config

COLORS = {
    "close": "#3b82f6",
    "ma_20": "#f59e0b",
    "ma_50": "#a855f7",
    "up": "#16a34a",
    "down": "#dc2626",
    "volatility": "#0d9488",
}
DEFAULT_RANGE_DAYS = 180


@st.cache_data(ttl=600, show_spinner="Loading data from the database...")
def load_data(database_url: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load assets and prices once, then reuse them for 10 minutes."""
    engine = get_engine(database_url)
    return load_assets(engine), load_prices(engine)


def format_price(value: float, asset_class: str) -> str:
    """FX quotes need 4 decimals; everything else uses 2."""
    return f"{value:,.4f}" if asset_class == "fx" else f"{value:,.2f}"


def format_pct(value: float, signed: bool = False) -> str:
    """Format a percentage, showing 'n/a' when there is not enough data."""
    if pd.isna(value):
        return "n/a"
    return f"{value:+.2f}%" if signed else f"{value:.2f}%"


def price_chart(frame: pd.DataFrame) -> go.Figure:
    """Close price with 20- and 50-day moving averages."""
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=frame["date"], y=frame["close"], name="Close", line={"color": COLORS["close"], "width": 2}))
    figure.add_trace(go.Scatter(x=frame["date"], y=frame["ma_20"], name="20-day MA", line={"color": COLORS["ma_20"], "width": 1.5}))
    figure.add_trace(go.Scatter(x=frame["date"], y=frame["ma_50"], name="50-day MA", line={"color": COLORS["ma_50"], "width": 1.5}))
    figure.update_layout(
        title="Price and moving averages",
        hovermode="x unified",
        legend={"orientation": "h", "y": 1.12},
        margin={"l": 10, "r": 10, "t": 70, "b": 10},
        height=420,
    )
    return figure


def returns_chart(frame: pd.DataFrame) -> go.Figure:
    """Daily returns as bars, green for up days and red for down days."""
    returns_pct = frame["daily_return"] * 100
    colors = [COLORS["up"] if value >= 0 else COLORS["down"] for value in returns_pct.fillna(0)]
    figure = go.Figure(go.Bar(x=frame["date"], y=returns_pct, marker_color=colors, name="Daily return"))
    figure.update_layout(title="Daily returns (%)", margin={"l": 10, "r": 10, "t": 50, "b": 10}, height=320, showlegend=False)
    return figure


def volatility_chart(frame: pd.DataFrame, historical_average_pct: float) -> go.Figure:
    """Annualized 20-day volatility with the asset's historical average as a reference line."""
    figure = go.Figure(
        go.Scatter(x=frame["date"], y=frame["volatility_20d"] * 100, name="20-day volatility", line={"color": COLORS["volatility"], "width": 2})
    )
    if not pd.isna(historical_average_pct):
        figure.add_hline(y=historical_average_pct, line_dash="dash", annotation_text="Historical average")
    figure.update_layout(
        title="20-day rolling volatility, annualized (%)",
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        height=320,
        showlegend=False,
    )
    return figure


def main() -> None:
    """Build the dashboard page."""
    st.set_page_config(page_title="Market Data Dashboard", page_icon="📈", layout="wide")
    st.title("📈 Market Data Dashboard")

    config = load_config()
    try:
        assets_df, prices = load_data(config.database_url)
    except OperationalError:
        st.error("No database found. Run `python -m scraper.run --backfill` first.")
        st.stop()
    if prices.empty:
        st.warning("The database has no prices yet. Run `python -m scraper.run --backfill` first.")
        st.stop()

    # Indicators are computed on the FULL history, then filtered by date. That way,
    # the first days of the selected range still have a correct 50-day average.
    indicators: dict[str, pd.DataFrame] = {}
    for row in assets_df.itertuples():
        asset_prices = prices[prices["symbol"] == row.symbol]
        if not asset_prices.empty:
            indicators[row.symbol] = add_indicators(asset_prices, periods_per_year(row.asset_class))

    # ---- Sidebar filters ----
    available = assets_df[assets_df["symbol"].isin(indicators)].set_index("symbol")
    st.sidebar.header("Filters")
    symbol = st.sidebar.selectbox(
        "Asset",
        options=list(available.index),
        format_func=lambda s: f"{s} — {available.loc[s, 'name']}",
    )
    asset = available.loc[symbol]
    data = indicators[symbol]

    min_date, max_date = data["date"].min().date(), data["date"].max().date()
    default_start = max(min_date, max_date - timedelta(days=DEFAULT_RANGE_DAYS))
    date_range = st.sidebar.date_input(
        "Date range", value=(default_start, max_date), min_value=min_date, max_value=max_date
    )
    if not isinstance(date_range, tuple) or len(date_range) != 2:
        st.info("Select both a start and an end date.")
        st.stop()
    start, end = date_range
    view = data[(data["date"].dt.date >= start) & (data["date"].dt.date <= end)]
    if view.empty:
        st.warning("No data in the selected date range.")
        st.stop()

    last_update = prices["ingested_at"].max()
    st.sidebar.caption(f"Last database update: {last_update:%Y-%m-%d %H:%M} UTC")

    # ---- Header and KPI cards (always based on the latest data, not the filter) ----
    st.subheader(f"{symbol} — {asset['name']}")
    details = [str(asset["asset_class"]).upper(), str(asset["currency"])]
    details += [str(asset[field]) for field in ("sector", "industry", "headquarters") if pd.notna(asset[field])]
    st.caption(" · ".join(details))

    kpis = compute_kpis(data, periods_per_year(asset["asset_class"]))
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Last price", format_price(kpis.last_price, asset["asset_class"]), help=f"Close on {kpis.last_date:%Y-%m-%d}")
    col2.metric("Daily change", format_pct(kpis.daily_change_pct, signed=True))
    col3.metric(
        f"{KPI_VOLATILITY_WINDOW}-day volatility (annualized)",
        format_pct(kpis.volatility_30d_pct),
        help="Standard deviation of the last 30 daily returns × √(periods per year)",
    )
    col4.metric("Distance from 50-day MA", format_pct(kpis.distance_from_ma50_pct, signed=True))

    # ---- Charts ----
    st.plotly_chart(price_chart(view), width="stretch")
    left, right = st.columns(2)
    left.plotly_chart(returns_chart(view), width="stretch")
    historical_average_pct = data["volatility_20d"].mean() * 100
    right.plotly_chart(volatility_chart(view, historical_average_pct), width="stretch")

    # ---- Alerts across all assets ----
    st.subheader("⚠️ Volatility alerts")
    st.caption("Assets whose current 20-day volatility is above their own historical average.")
    alerts = volatility_alerts(indicators)
    if alerts.empty:
        st.success("No asset is currently more volatile than usual.")
    else:
        alerts_display = alerts.assign(
            current_volatility=alerts["current_volatility"] * 100,
            average_volatility=alerts["average_volatility"] * 100,
        )
        st.dataframe(
            alerts_display,
            hide_index=True,
            width="stretch",
            column_config={
                "symbol": "Asset",
                "current_volatility": st.column_config.NumberColumn("Current volatility", format="%.1f%%"),
                "average_volatility": st.column_config.NumberColumn("Historical average", format="%.1f%%"),
                "ratio": st.column_config.NumberColumn("Ratio", format="%.2fx"),
            },
        )

    with st.expander("Raw data for the selected range"):
        st.dataframe(
            view[["date", "open", "high", "low", "close", "volume", "daily_return", "ma_20", "ma_50", "volatility_20d"]]
            .sort_values("date", ascending=False),
            hide_index=True,
            width="stretch",
        )

    st.caption(
        "Data: Twelve Data API (prices) · Wikipedia (company metadata, CC BY-SA). "
        "Educational project, not investment advice."
    )


main()