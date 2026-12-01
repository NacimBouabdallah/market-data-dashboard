"""Database access: engine creation, table creation and idempotent upserts."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import make_url

from db.models import assets, daily_prices, metadata
from scraper.config import Asset

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PRICE_TABLE_COLUMNS = ["asset_id", "date", "open", "high", "low", "close", "volume", "ingested_at"]


def get_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine from a database URL.

    A relative SQLite path is resolved against the project root, so the same
    file is used whether the code runs from the terminal, cron or Streamlit.
    SQLite does not enforce foreign keys unless asked to, so we switch them on.
    """
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        if not Path(url.database).is_absolute():
            url = url.set(database=str(PROJECT_ROOT / url.database))

    engine = create_engine(url)

    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

    return engine


def init_db(engine: Engine) -> None:
    """Create the tables if they do not exist yet (safe to call on every run)."""
    metadata.create_all(engine)


def _insert_for(engine: Engine) -> Any:
    """Return the dialect-specific ``insert`` that supports ON CONFLICT upserts."""
    if engine.dialect.name == "postgresql":
        return postgresql.insert
    if engine.dialect.name == "sqlite":
        return sqlite.insert
    raise NotImplementedError(f"Upserts are not implemented for {engine.dialect.name}")


def _none_if_missing(value: Any) -> Any:
    """Convert pandas missing markers (NaN, NA, NaT) to None, i.e. SQL NULL."""
    return None if pd.isna(value) else value


def _to_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert a DataFrame to a list of dicts with missing values as None."""
    return frame.astype(object).where(frame.notna(), None).to_dict(orient="records")


def upsert_assets(
    engine: Engine,
    configured_assets: list[Asset],
    prices: pd.DataFrame,
    company_metadata: pd.DataFrame,
) -> dict[str, int]:
    """Insert or update one row per configured asset and return {symbol: asset_id}.

    If today's metadata or prices are missing for an asset (e.g. the scrape
    failed), previously stored values are kept rather than overwritten with NULL.
    """
    timezone_by_symbol: dict[str, str] = (
        prices.groupby("symbol")["exchange_timezone"].first().to_dict() if not prices.empty else {}
    )
    metadata_by_symbol: dict[str, dict[str, Any]] = (
        company_metadata.set_index("symbol").to_dict(orient="index") if not company_metadata.empty else {}
    )
    now_utc = pd.Timestamp.now(tz="UTC").to_pydatetime()

    rows = []
    for asset in configured_assets:
        company = metadata_by_symbol.get(asset.symbol, {})
        rows.append(
            {
                "symbol": asset.symbol,
                "name": asset.name,
                "asset_class": asset.asset_class,
                "currency": asset.currency,
                "exchange_timezone": _none_if_missing(timezone_by_symbol.get(asset.symbol)),
                "sector": _none_if_missing(company.get("sector")),
                "industry": _none_if_missing(company.get("industry")),
                "headquarters": _none_if_missing(company.get("headquarters")),
                "updated_at": now_utc,
            }
        )

    statement = _insert_for(engine)(assets)
    statement = statement.on_conflict_do_update(
        index_elements=[assets.c.symbol],
        set_={
            "name": statement.excluded.name,
            "asset_class": statement.excluded.asset_class,
            "currency": statement.excluded.currency,
            "exchange_timezone": func.coalesce(statement.excluded.exchange_timezone, assets.c.exchange_timezone),
            "sector": func.coalesce(statement.excluded.sector, assets.c.sector),
            "industry": func.coalesce(statement.excluded.industry, assets.c.industry),
            "headquarters": func.coalesce(statement.excluded.headquarters, assets.c.headquarters),
            "updated_at": statement.excluded.updated_at,
        },
    )

    with engine.begin() as connection:  # one transaction: all rows or none
        connection.execute(statement, rows)
        asset_ids = {symbol: asset_id for symbol, asset_id in connection.execute(select(assets.c.symbol, assets.c.asset_id))}

    logger.info("Upserted %d assets", len(rows))
    return asset_ids


def upsert_prices(engine: Engine, prices: pd.DataFrame, asset_ids: dict[str, int]) -> int:
    """Insert or update daily price rows; the (asset_id, date) key prevents duplicates.

    Args:
        prices: Output of ``scraper.cleaning.clean_prices``.
        asset_ids: Mapping returned by :func:`upsert_assets`.

    Returns:
        Number of rows sent to the database.
    """
    if prices.empty:
        logger.warning("No price rows to store")
        return 0

    frame = prices.copy()
    frame["asset_id"] = frame["symbol"].map(asset_ids)
    unknown = frame["asset_id"].isna()
    if unknown.any():
        logger.warning("Skipping rows for unknown symbols: %s", sorted(frame.loc[unknown, "symbol"].unique()))
        frame = frame.loc[~unknown]
    frame["asset_id"] = frame["asset_id"].astype(int)

    rows = _to_records(frame[PRICE_TABLE_COLUMNS])

    statement = _insert_for(engine)(daily_prices)
    statement = statement.on_conflict_do_update(
        index_elements=[daily_prices.c.asset_id, daily_prices.c.date],
        set_={
            column: statement.excluded[column]
            for column in ["open", "high", "low", "close", "volume", "ingested_at"]
        },
    )

    with engine.begin() as connection:
        connection.execute(statement, rows)

    logger.info("Upserted %d price rows", len(rows))
    return len(rows)


def count_price_rows(engine: Engine) -> int:
    """Return the number of rows in ``daily_prices``."""
    with engine.connect() as connection:
        return int(connection.execute(select(func.count()).select_from(daily_prices)).scalar_one())


if __name__ == "__main__":
    # Manual smoke test: python -m db.storage
    # Fetches 60 days, cleans and stores them. Run it twice: the row count must not change.
    from scraper.cleaning import clean_metadata, clean_prices
    from scraper.config import get_api_key, load_config
    from scraper.http_client import FetchError, create_session
    from scraper.parsers import LayoutChangedError
    from scraper.sources import fetch_all_prices, fetch_company_metadata

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    db_engine = get_engine(cfg.database_url)
    init_db(db_engine)

    http_session = create_session(cfg.http)
    clean = clean_prices(fetch_all_prices(http_session, cfg, get_api_key(), outputsize=60))
    try:
        companies = clean_metadata(fetch_company_metadata(http_session, cfg))
    except (FetchError, LayoutChangedError) as exc:
        logger.error("Metadata unavailable, keeping stored values: %s", exc)
        companies = pd.DataFrame()

    ids = upsert_assets(db_engine, cfg.assets, clean, companies)
    upsert_prices(db_engine, clean, ids)
    logger.info("daily_prices now holds %d rows", count_price_rows(db_engine))