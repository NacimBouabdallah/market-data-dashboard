"""Clean and validate raw data with pandas before it reaches the database.

Rules applied to prices, in order:
1. Types: numeric columns are converted; unparseable values become missing (logged).
2. Missing values: rows without a date or close price are dropped. Missing
   open/high/low/volume are kept as missing (we never invent prices; FX has no volume).
3. Sanity checks: non-positive prices, negative volume and impossible bars
   (high below low, close outside the high-low range) are dropped.
4. Dates: a bar dated after "today" in the exchange's own time zone is dropped.
5. Duplicates: one row per (symbol, date).
"""

from __future__ import annotations

import logging

import pandas as pd

logger = logging.getLogger(__name__)

PRICE_COLUMNS = ["open", "high", "low", "close", "volume"]
CLEAN_PRICE_COLUMNS = ["symbol", "date", "exchange_timezone", *PRICE_COLUMNS, "ingested_at"]
METADATA_COLUMNS = ["symbol", "company_name", "sector", "industry", "headquarters"]


def _drop_rows(frame: pd.DataFrame, mask: pd.Series, reason: str) -> pd.DataFrame:
    """Drop rows where ``mask`` is True, logging how many were removed and why."""
    count = int(mask.sum())
    if count:
        logger.warning("Dropping %d row(s): %s", count, reason)
    return frame.loc[~mask]


def clean_prices(raw: pd.DataFrame, now_utc: pd.Timestamp | None = None) -> pd.DataFrame:
    """Validate and normalise raw daily price rows.

    Args:
        raw: Output of ``scraper.sources.fetch_all_prices`` (values as strings).
        now_utc: Current time as a timezone-aware UTC timestamp. Defaults to
            now; passing it explicitly makes tests deterministic.

    Returns:
        One row per (symbol, date) with columns ``CLEAN_PRICE_COLUMNS``:
        numeric prices as floats, ``date`` as a calendar date (the trading day
        in the exchange's time zone) and ``ingested_at`` as a UTC timestamp.

    Raises:
        ValueError: If a column the pipeline cannot work without is missing.
    """
    if raw.empty:
        logger.warning("No raw price rows to clean")
        return pd.DataFrame(columns=CLEAN_PRICE_COLUMNS)

    missing_columns = {"datetime", "symbol", "close"} - set(raw.columns)
    if missing_columns:
        raise ValueError(f"Raw price data is missing columns: {sorted(missing_columns)}")

    now_utc = now_utc if now_utc is not None else pd.Timestamp.now(tz="UTC")
    frame = raw.copy()
    rows_in = len(frame)

    # Optional columns may be absent (e.g. FX pairs have no volume).
    for column in PRICE_COLUMNS:
        if column not in frame.columns:
            frame[column] = float("nan")
    if "exchange_timezone" not in frame.columns:
        frame["exchange_timezone"] = "UTC"
    frame["exchange_timezone"] = frame["exchange_timezone"].fillna("UTC")

    # 1. Types: strings -> numbers and dates. Bad values become missing instead of crashing.
    for column in PRICE_COLUMNS:
        was_missing = frame[column].isna()
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        newly_missing = int((frame[column].isna() & ~was_missing).sum())
        if newly_missing:
            logger.warning("%d non-numeric value(s) in '%s' set to missing", newly_missing, column)
    frame["date"] = pd.to_datetime(frame["datetime"], format="ISO8601", errors="coerce").dt.date

    # 2. Missing values: a bar without a date, symbol or close price is unusable.
    frame = _drop_rows(
        frame,
        frame["date"].isna() | frame["close"].isna() | frame["symbol"].isna(),
        "missing date, symbol or close price",
    )

    # 3. Sanity checks (comparisons with a missing value are False, so missing values pass).
    frame = _drop_rows(frame, (frame[["open", "high", "low", "close"]] <= 0).any(axis=1), "non-positive price")
    frame = _drop_rows(frame, frame["volume"] < 0, "negative volume")
    body_high = frame[["open", "close"]].max(axis=1)
    body_low = frame[["open", "close"]].min(axis=1)
    impossible_bar = (frame["high"] < frame["low"]) | (frame["high"] < body_high) | (frame["low"] > body_low)
    frame = _drop_rows(frame, impossible_bar, "impossible bar (high/low inconsistent with open/close)")

    # 4. Dates: "today" depends on the exchange's time zone (Tokyo is a day ahead of New York).
    today_by_timezone = {tz: now_utc.tz_convert(tz).date() for tz in frame["exchange_timezone"].unique()}
    local_today = frame["exchange_timezone"].map(today_by_timezone)
    frame = _drop_rows(frame, frame["date"] > local_today, "date in the future (exchange local time)")

    # 5. Duplicates: keep the first occurrence (the API returns newest data first).
    frame = _drop_rows(frame, frame.duplicated(subset=["symbol", "date"], keep="first"), "duplicate (symbol, date)")

    frame["ingested_at"] = now_utc
    frame = frame.sort_values(["symbol", "date"]).reset_index(drop=True)

    logger.info(
        "Cleaned prices: %d raw rows -> %d valid rows for %d symbol(s)",
        rows_in, len(frame), frame["symbol"].nunique(),
    )
    return frame[CLEAN_PRICE_COLUMNS]


def clean_metadata(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalise scraped company metadata: trimmed strings, one row per symbol.

    Columns missing from the input are added as empty, so later steps can rely
    on ``METADATA_COLUMNS`` always being present.
    """
    if raw.empty:
        return pd.DataFrame(columns=METADATA_COLUMNS)

    frame = raw.reindex(columns=METADATA_COLUMNS).copy()
    for column in METADATA_COLUMNS:
        frame[column] = frame[column].astype("string").str.strip()

    frame = _drop_rows(frame, frame["symbol"].isna(), "metadata row without symbol")
    frame = _drop_rows(frame, frame.duplicated(subset=["symbol"], keep="first"), "duplicate metadata symbol")
    return frame.reset_index(drop=True)


if __name__ == "__main__":
    # Manual smoke test on real data: python -m scraper.cleaning
    from scraper.config import get_api_key, load_config
    from scraper.http_client import create_session
    from scraper.sources import fetch_all_prices, fetch_company_metadata

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    http_session = create_session(cfg.http)

    prices = clean_prices(fetch_all_prices(http_session, cfg, get_api_key(), cfg.prices_api.daily_outputsize))
    print(prices.tail(10).to_string())
    print(prices.dtypes.to_string())

    companies = clean_metadata(fetch_company_metadata(http_session, cfg))
    print(companies.to_string())