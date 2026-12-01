"""Fetch raw data from external sources.

- Daily prices: Twelve Data REST API (official, keyed access).
- Company metadata: Wikipedia's S&P 500 list, scraped with Beautiful Soup.

Functions here return *raw* DataFrames (values still as strings). Type
conversion and validation happen in the cleaning step.
"""

from __future__ import annotations

import logging
import time

import pandas as pd
import requests

from scraper.config import Asset, Config
from scraper.http_client import FetchError, get_with_retries, is_allowed_by_robots
from scraper.parsers import parse_sp500_companies

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Raised when the price API answers but reports an error (bad symbol, quota...)."""


def fetch_price_history(
    session: requests.Session,
    asset: Asset,
    api_key: str,
    config: Config,
    outputsize: int,
) -> pd.DataFrame:
    """Download the last ``outputsize`` daily bars for one asset.

    The API key is sent in a header rather than in the URL, so it can never
    appear in logged URLs.

    Returns:
        Raw rows with columns datetime, open, high, low, close, (volume),
        plus symbol and exchange_timezone. FX pairs have no volume column.

    Raises:
        FetchError: If the HTTP request fails.
        ApiError: If the API returns an error payload.
    """
    url = f"{config.prices_api.base_url}/time_series"
    params = {"symbol": asset.symbol, "interval": "1day", "outputsize": outputsize}
    headers = {"Authorization": f"apikey {api_key}"}

    response = get_with_retries(session, url, config.http, params=params, headers=headers)
    payload = response.json()

    # Twelve Data reports errors (unknown symbol, quota exceeded) with HTTP 200 + status "error".
    if payload.get("status") != "ok":
        raise ApiError(f"Twelve Data error for {asset.symbol}: {payload.get('code')} {payload.get('message')}")

    values = payload.get("values", [])
    if not values:
        logger.warning("No price rows returned for %s", asset.symbol)
        return pd.DataFrame()

    frame = pd.DataFrame(values)
    frame["symbol"] = asset.symbol
    frame["exchange_timezone"] = payload.get("meta", {}).get("exchange_timezone", "UTC")
    logger.info("Fetched %d rows for %s", len(frame), asset.symbol)
    return frame


def fetch_all_prices(session: requests.Session, config: Config, api_key: str, outputsize: int) -> pd.DataFrame:
    """Fetch price history for every configured asset, pausing between requests.

    One failing asset is logged and skipped, so it never blocks the others.
    """
    frames: list[pd.DataFrame] = []
    for position, asset in enumerate(config.assets):
        if position > 0:
            time.sleep(config.prices_api.delay_between_requests_seconds)  # stay under the rate limit
        try:
            frames.append(fetch_price_history(session, asset, api_key, config, outputsize))
        except (FetchError, ApiError, ValueError) as exc:  # ValueError: response was not valid JSON
            logger.error("Skipping %s: %s", asset.symbol, exc)

    non_empty = [frame for frame in frames if not frame.empty]
    if not non_empty:
        logger.error("No price data fetched for any asset")
        return pd.DataFrame()
    return pd.concat(non_empty, ignore_index=True)


def fetch_company_metadata(session: requests.Session, config: Config) -> pd.DataFrame:
    """Scrape sector, industry and headquarters for the configured stocks.

    Checks robots.txt first, then downloads the page once and parses it.

    Raises:
        FetchError: If robots.txt disallows the page or the download fails.
        LayoutChangedError: If the page structure changed.
    """
    url = config.metadata_url
    if not is_allowed_by_robots(session, url, config.http):
        raise FetchError(f"robots.txt disallows fetching {url}")

    response = get_with_retries(session, url, config.http)
    metadata = pd.DataFrame(parse_sp500_companies(response.text))

    tracked_stocks = {asset.symbol for asset in config.assets if asset.asset_class == "stock"}
    metadata = metadata[metadata["symbol"].isin(tracked_stocks)].reset_index(drop=True)

    not_found = tracked_stocks - set(metadata["symbol"])
    if not_found:
        logger.warning("No Wikipedia metadata found for: %s", sorted(not_found))
    return metadata


if __name__ == "__main__":
    # Manual smoke test: python -m scraper.sources
    from scraper.config import get_api_key, load_config
    from scraper.http_client import create_session

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    http_session = create_session(cfg.http)

    prices = fetch_all_prices(http_session, cfg, get_api_key(), outputsize=cfg.prices_api.daily_outputsize)
    logger.info("Prices: %d rows, columns %s", len(prices), list(prices.columns))
    if not prices.empty:
        print(prices.head(10).to_string())

    companies = fetch_company_metadata(http_session, cfg)
    print(companies.to_string())