"""Database schema, defined once with SQLAlchemy Core.

These table definitions are the single source of truth. ``db/schema.sql`` is
the equivalent SQL, regenerated with ``python -m db.models`` so it can be read
on GitHub without running anything.

Normalisation: asset attributes (name, class, sector...) live once in
``assets``; ``daily_prices`` only holds per-day facts and references the asset
by ``asset_id``.
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
)
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateIndex, CreateTable

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

metadata = MetaData()

assets = Table(
    "assets",
    metadata,
    Column("asset_id", Integer, primary_key=True, autoincrement=True),
    Column("symbol", String(20), nullable=False, unique=True),
    Column("name", String(200), nullable=False),
    Column("asset_class", String(10), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("exchange_timezone", String(50)),
    Column("sector", String(100)),
    Column("industry", String(200)),
    Column("headquarters", String(200)),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("asset_class IN ('stock', 'etf', 'crypto', 'fx')", name="ck_assets_asset_class"),
)

daily_prices = Table(
    "daily_prices",
    metadata,
    Column("asset_id", Integer, ForeignKey("assets.asset_id"), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("open", Float),
    Column("high", Float),
    Column("low", Float),
    Column("close", Float, nullable=False),
    Column("volume", Float),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("close > 0", name="ck_daily_prices_close_positive"),
)

# The primary key (asset_id, date) already serves per-asset lookups;
# this index serves "latest date across all assets" queries.
Index("ix_daily_prices_date", daily_prices.c.date)


def generate_schema_sql() -> str:
    """Render the CREATE TABLE / CREATE INDEX statements for SQLite."""
    dialect = sqlite.dialect()
    statements: list[str] = []
    for table in metadata.sorted_tables:  # sorted so referenced tables come first
        statements.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";")
        for index in table.indexes:
            statements.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";")
    header = "-- Generated from db/models.py by `python -m db.models`. Do not edit by hand.\n\n"
    return header + "\n\n".join(statements) + "\n"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    SCHEMA_PATH.write_text(generate_schema_sql(), encoding="utf-8")
    logger.info("Wrote %s", SCHEMA_PATH)