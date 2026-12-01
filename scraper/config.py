"""Load and validate the project configuration from ``config.yaml`` and ``.env``."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"
VALID_ASSET_CLASSES = {"stock", "etf", "crypto", "fx"}
API_KEY_ENV_VAR = "TWELVE_DATA_API_KEY"


@dataclass(frozen=True)
class Asset:
    """One tracked instrument (stock, ETF, crypto pair or FX pair)."""

    symbol: str
    name: str
    asset_class: str
    currency: str


@dataclass(frozen=True)
class HttpSettings:
    """Settings shared by every HTTP request (API calls and web pages)."""

    user_agent: str
    timeout_seconds: float
    max_retries: int
    backoff_seconds: float


@dataclass(frozen=True)
class PricesApiSettings:
    """Settings for the Twelve Data price API."""

    base_url: str
    delay_between_requests_seconds: float
    daily_outputsize: int


@dataclass(frozen=True)
class Config:
    """Full project configuration."""

    assets: list[Asset]
    http: HttpSettings
    prices_api: PricesApiSettings
    metadata_url: str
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
        http=HttpSettings(**raw["http"]),
        prices_api=PricesApiSettings(**raw["prices_api"]),
        metadata_url=raw["metadata_page"]["url"],
        database_url=raw["database"]["url"],
        backfill_days=int(raw["backfill"]["days"]),
    )


def get_api_key() -> str:
    """Return the Twelve Data API key from the environment.

    Locally the key comes from ``.env`` (git-ignored). In GitHub Actions it comes
    from a repository secret exposed as an environment variable. ``load_dotenv``
    never overrides a variable that is already set, so both cases work.

    Raises:
        RuntimeError: If the key is missing or empty.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.environ.get(API_KEY_ENV_VAR, "").strip()
    if not api_key:
        raise RuntimeError(
            f"{API_KEY_ENV_VAR} is not set. Copy .env.example to .env and add your key."
        )
    return api_key


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    logger.info("Loaded %d assets: %s", len(config.assets), ", ".join(a.symbol for a in config.assets))
    logger.info("Database URL: %s", config.database_url)
    get_api_key()
    logger.info("API key found in environment (value not shown)")