"""Tests for the pandas cleaning rules."""

from __future__ import annotations

import pandas as pd
import pytest

from scraper.cleaning import CLEAN_PRICE_COLUMNS, clean_metadata, clean_prices

NOW = pd.Timestamp("2026-12-01 22:00", tz="UTC")


def test_messy_rows_are_dropped_or_repaired() -> None:
    raw = pd.DataFrame({
        "datetime": ["2026-11-30", "2026-11-30", "not-a-date", "2026-11-27", "2026-11-26", "2099-01-01"],
        "open": ["100", "100", "101", "abc", "100", "100"],
        "high": ["105", "105", "106", "104", "90", "105"],
        "low": ["99", "99", "100", "98", "95", "99"],
        "close": ["104", "104", "105", "103", "96", "104"],
        "symbol": ["TEST"] * 6,
        "exchange_timezone": ["America/New_York"] * 6,
    })
    clean = clean_prices(raw, now_utc=NOW)

    # Dropped: duplicate, bad date, impossible bar (high < low), future date.
    assert list(clean["date"].astype(str)) == ["2026-11-27", "2026-11-30"]
    # "abc" became missing, but the row is kept because its close is valid.
    assert pd.isna(clean.loc[0, "open"])
    assert clean["ingested_at"].iloc[0] == NOW


def test_fx_without_volume_is_kept() -> None:
    raw = pd.DataFrame({
        "datetime": ["2026-11-30"], "open": ["1.05"], "high": ["1.06"], "low": ["1.04"], "close": ["1.055"],
        "symbol": ["EUR/USD"], "exchange_timezone": ["UTC"],
    })
    clean = clean_prices(raw, now_utc=NOW)
    assert len(clean) == 1
    assert pd.isna(clean.loc[0, "volume"])


def test_future_date_depends_on_exchange_timezone() -> None:
    # 03:00 UTC on Dec 1 = Nov 30 evening in New York, but Dec 1 midday in Tokyo.
    now = pd.Timestamp("2026-12-01 03:00", tz="UTC")
    raw = pd.DataFrame({
        "datetime": ["2026-12-01", "2026-12-01"],
        "close": ["10", "20"],
        "symbol": ["NEWYORK", "TOKYO"],
        "exchange_timezone": ["America/New_York", "Asia/Tokyo"],
    })
    clean = clean_prices(raw, now_utc=now)
    assert list(clean["symbol"]) == ["TOKYO"]


def test_missing_required_column_raises() -> None:
    with pytest.raises(ValueError, match="close"):
        clean_prices(pd.DataFrame({"datetime": ["2026-11-30"], "symbol": ["X"]}), now_utc=NOW)


def test_empty_input_returns_empty_frame_with_columns() -> None:
    clean = clean_prices(pd.DataFrame(), now_utc=NOW)
    assert clean.empty
    assert list(clean.columns) == CLEAN_PRICE_COLUMNS


def test_clean_metadata_trims_and_deduplicates() -> None:
    raw = pd.DataFrame({
        "symbol": [" AAPL ", "AAPL", None],
        "company_name": ["Apple Inc. ", "Apple duplicate", "No symbol"],
        "sector": ["Information Technology", "IT", "Unknown"],
    })
    clean = clean_metadata(raw)
    assert list(clean["symbol"]) == ["AAPL"]
    assert clean.loc[0, "company_name"] == "Apple Inc."
    assert "headquarters" in clean.columns  # missing columns are added as empty