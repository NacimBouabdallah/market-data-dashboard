"""Read-only database access for the dashboard."""

from __future__ import annotations

import pandas as pd
from sqlalchemy import Engine, select

from db.models import assets, daily_prices


def load_assets(engine: Engine) -> pd.DataFrame:
    """Return one row per asset with its descriptive attributes."""
    statement = select(
        assets.c.symbol,
        assets.c.name,
        assets.c.asset_class,
        assets.c.currency,
        assets.c.sector,
        assets.c.industry,
        assets.c.headquarters,
    ).order_by(assets.c.symbol)
    with engine.connect() as connection:
        return pd.read_sql(statement, connection)


def load_prices(engine: Engine) -> pd.DataFrame:
    """Return all daily prices joined with their symbol, sorted by symbol and date."""
    statement = (
        select(
            assets.c.symbol,
            daily_prices.c.date,
            daily_prices.c.open,
            daily_prices.c.high,
            daily_prices.c.low,
            daily_prices.c.close,
            daily_prices.c.volume,
            daily_prices.c.ingested_at,
        )
        .join_from(daily_prices, assets, daily_prices.c.asset_id == assets.c.asset_id)
        .order_by(assets.c.symbol, daily_prices.c.date)
    )
    with engine.connect() as connection:
        frame = pd.read_sql(statement, connection)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame