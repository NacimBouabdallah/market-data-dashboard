"""Tests for database upserts, using a temporary SQLite file (never the real database)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import Engine, select

from db.models import assets, daily_prices
from db.storage import count_price_rows, get_engine, init_db, upsert_assets, upsert_prices
from scraper.config import Asset

ASSETS = [
    Asset(symbol="AAPL", name="Apple Inc.", asset_class="stock", currency="USD"),
    Asset(symbol="EUR/USD", name="Euro / US Dollar", asset_class="fx", currency="USD"),
]


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    """A fresh database in a temporary folder that pytest deletes afterwards."""
    test_engine = get_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(test_engine)
    return test_engine


def make_prices(aapl_last_close: float) -> pd.DataFrame:
    """Three clean price rows, shaped like the output of clean_prices."""
    return pd.DataFrame({
        "symbol": ["AAPL", "AAPL", "EUR/USD"],
        "date": [date(2026, 11, 27), date(2026, 11, 30), date(2026, 11, 30)],
        "exchange_timezone": ["America/New_York", "America/New_York", "UTC"],
        "open": [100.0, 101.0, 1.05],
        "high": [102.0, 112.0, 1.06],
        "low": [99.0, 100.0, 1.04],
        "close": [101.0, aapl_last_close, 1.055],
        "volume": [1_000_000.0, 2_000_000.0, float("nan")],
        "ingested_at": pd.Timestamp("2026-12-01 22:30", tz="UTC"),
    })


def store(engine: Engine, prices: pd.DataFrame, metadata: pd.DataFrame | None = None) -> dict[str, int]:
    """Run the same two upserts as the pipeline."""
    asset_ids = upsert_assets(engine, ASSETS, prices, metadata if metadata is not None else pd.DataFrame())
    upsert_prices(engine, prices, asset_ids)
    return asset_ids


def test_rerunning_creates_no_duplicates_and_updates_values(engine: Engine) -> None:
    store(engine, make_prices(aapl_last_close=105.0))  # e.g. a partial intraday bar
    asset_ids = store(engine, make_prices(aapl_last_close=110.0))  # the final close, next run

    assert count_price_rows(engine) == 3
    with engine.connect() as connection:
        close = connection.execute(
            select(daily_prices.c.close).where(
                daily_prices.c.asset_id == asset_ids["AAPL"], daily_prices.c.date == date(2026, 11, 30)
            )
        ).scalar_one()
    assert close == 110.0


def test_missing_volume_is_stored_as_null(engine: Engine) -> None:
    asset_ids = store(engine, make_prices(aapl_last_close=105.0))
    with engine.connect() as connection:
        volume = connection.execute(
            select(daily_prices.c.volume).where(daily_prices.c.asset_id == asset_ids["EUR/USD"])
        ).scalar_one()
    assert volume is None


def test_metadata_is_kept_when_a_later_scrape_fails(engine: Engine) -> None:
    metadata = pd.DataFrame({
        "symbol": ["AAPL"],
        "company_name": ["Apple Inc."],
        "sector": ["Information Technology"],
        "industry": ["Technology Hardware, Storage & Peripherals"],
        "headquarters": ["Cupertino, California"],
    })
    store(engine, make_prices(105.0), metadata)
    store(engine, make_prices(105.0), metadata=None)  # Wikipedia unavailable this time

    with engine.connect() as connection:
        sector = connection.execute(select(assets.c.sector).where(assets.c.symbol == "AAPL")).scalar_one()
    assert sector == "Information Technology"