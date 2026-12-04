"""Pipeline entry point: fetch -> clean -> store.

Usage:
    python -m scraper.run              # daily update: last few bars per asset
    python -m scraper.run --backfill   # first run: about one year of history

Exit code 0 means every configured asset was updated. Exit code 1 means at
least one asset failed (rows that did succeed are still stored), so that
schedulers such as GitHub Actions or cron can flag the run.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import pandas as pd

from db.storage import count_price_rows, get_engine, init_db, upsert_assets, upsert_prices
from scraper.cleaning import clean_metadata, clean_prices
from scraper.config import Config, get_api_key, load_config
from scraper.http_client import FetchError, create_session
from scraper.parsers import LayoutChangedError
from scraper.sources import fetch_all_prices, fetch_company_metadata

# Explicit name: when run with "python -m", __name__ would be "__main__".
logger = logging.getLogger("scraper.run")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description="Fetch daily market data and store it in the database.")
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="load about one year of history instead of the last few days",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="logging verbosity (default: INFO)",
    )
    return parser.parse_args(argv)


def run_pipeline(config: Config, backfill: bool) -> bool:
    """Run fetch -> clean -> store once.

    Args:
        config: Loaded project configuration.
        backfill: If True, request ``config.backfill_days`` bars per asset
            instead of the small daily window.

    Returns:
        True if every configured asset received data, False otherwise.
    """
    started = time.perf_counter()
    bars_per_asset = config.backfill_days if backfill else config.prices_api.daily_outputsize
    logger.info(
        "Starting %s run for %d assets (%d bars each)",
        "backfill" if backfill else "daily", len(config.assets), bars_per_asset,
    )

    engine = get_engine(config.database_url)
    init_db(engine)
    session = create_session(config.http)

    prices = clean_prices(fetch_all_prices(session, config, get_api_key(), bars_per_asset))

    try:
        company_metadata = clean_metadata(fetch_company_metadata(session, config))
    except (FetchError, LayoutChangedError) as exc:
        # Metadata is nice-to-have: a scraping failure must never block price updates.
        logger.error("Company metadata unavailable, keeping stored values: %s", exc)
        company_metadata = pd.DataFrame()

    asset_ids = upsert_assets(engine, config.assets, prices, company_metadata)
    upsert_prices(engine, prices, asset_ids)

    updated = set(prices["symbol"]) if not prices.empty else set()
    failed = sorted({asset.symbol for asset in config.assets} - updated)
    if failed:
        logger.error("No data stored this run for: %s", ", ".join(failed))

    logger.info(
        "Finished in %.1fs: %d/%d assets updated, daily_prices holds %d rows",
        time.perf_counter() - started, len(updated), len(config.assets), count_price_rows(engine),
    )
    return not failed


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the process exit code."""
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        success = run_pipeline(load_config(), backfill=args.backfill)
    except Exception:  # last line of defence: log the full traceback, then fail loudly
        logger.exception("Pipeline crashed")
        return 1
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())