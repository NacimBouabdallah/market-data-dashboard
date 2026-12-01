"""HTTP helpers: one place for the User-Agent, timeouts, retries and robots.txt."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

from scraper.config import HttpSettings

logger = logging.getLogger(__name__)

# Temporary failures worth retrying: rate limit (429) and server-side errors (5xx).
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """Raised when a URL cannot be fetched (permanent error, or retries exhausted)."""


def create_session(settings: HttpSettings) -> requests.Session:
    """Create a ``requests`` session that sends our User-Agent on every request.

    A session also reuses the TCP connection between calls to the same host.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": settings.user_agent})
    return session


def get_with_retries(
    session: requests.Session,
    url: str,
    settings: HttpSettings,
    params: dict[str, str | int] | None = None,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    """GET a URL, retrying timeouts, connection errors, 429 and 5xx responses.

    Waits grow exponentially between attempts (e.g. 2s, then 4s), which gives a
    struggling server time to recover instead of hammering it.

    Raises:
        FetchError: On a non-retryable status (e.g. 404) or when all attempts fail.
    """
    reason = "unknown error"
    for attempt in range(1, settings.max_retries + 1):
        try:
            response = session.get(url, params=params, headers=headers, timeout=settings.timeout_seconds)
        except (requests.Timeout, requests.ConnectionError) as exc:
            reason = type(exc).__name__
        else:
            if response.status_code == 200:
                return response
            if response.status_code not in RETRYABLE_STATUS_CODES:
                raise FetchError(f"{url} returned HTTP {response.status_code}")
            reason = f"HTTP {response.status_code}"

        if attempt < settings.max_retries:
            wait_seconds = settings.backoff_seconds * 2 ** (attempt - 1)
            logger.warning(
                "Attempt %d/%d for %s failed (%s); retrying in %.0fs",
                attempt, settings.max_retries, url, reason, wait_seconds,
            )
            time.sleep(wait_seconds)

    raise FetchError(f"Giving up on {url} after {settings.max_retries} attempts (last error: {reason})")


def is_allowed_by_robots(session: requests.Session, url: str, settings: HttpSettings) -> bool:
    """Return True if the site's robots.txt allows our User-Agent to fetch ``url``.

    robots.txt is downloaded with our own session (so it uses our User-Agent)
    and interpreted with Python's standard-library parser.
    """
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    response = get_with_retries(session, robots_url, settings)
    parser = RobotFileParser()
    parser.parse(response.text.splitlines())
    allowed = parser.can_fetch(settings.user_agent, url)
    logger.info("robots.txt %s fetching %s", "allows" if allowed else "DISALLOWS", url)
    return allowed