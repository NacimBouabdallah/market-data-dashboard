"""Load and validate the project configuration from ``config.yaml``."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"
VALID_ASSET_CLASSES = {"stock", "index", "crypto", "fx"}


@dataclass(frozen=True)
class Asset:
    """One tracked instrument (stock, index, crypto pair or FX pair)."""

    symbol: str
    name: str
    asset_class: str
    currency: str


@dataclass(frozen=True)
class ScraperSettings:
    """HTTP settings used by the scraper."""

    base_url: str
    user_agent: str
    timeout_seconds: float
    max_retries: int
    delay_between_requests_seconds: float


@dataclass(frozen=True)
class Config:
    """Full project configuration."""

    assets: list[Asset]
    scraper: ScraperSettings
    database_url: str
    backfill_days: int


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    """Read ``config.yaml`` and return a validated :class:`Config`.

    Args:
        path: Location of the YAML file. Defaults to the project root.

    Raises:
        ValueError: If the asset list is empty, has duplicate symbols,
            or uses an unknown asset class.
    """
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file)

    assets = [Asset(**item) for item in raw["assets"]]
    if not assets:
        raise ValueError("config.yaml must list at least one asset")

    symbols = [asset.symbol for asset in assets]
    if len(symbols) != len(set(symbols)):
        raise ValueError(f"Duplicate symbols in config.yaml: {symbols}")

    for asset in assets:
        if asset.asset_class not in VALID_ASSET_CLASSES:
            raise ValueError(
                f"Unknown asset_class '{asset.asset_class}' for {asset.symbol}; "
                f"expected one of {sorted(VALID_ASSET_CLASSES)}"
            )

    return Config(
        assets=assets,
        scraper=ScraperSettings(**raw["scraper"]),
        database_url=raw["database"]["url"],
        backfill_days=int(raw["backfill"]["days"]),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    logger.info("Loaded %d assets: %s", len(config.assets), ", ".join(a.symbol for a in config.assets))
    logger.info("Database URL: %s", config.database_url)