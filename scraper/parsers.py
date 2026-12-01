"""HTML parsing with Beautiful Soup.

All knowledge about the page layout lives in this module. If Wikipedia changes
the S&P 500 page, this is the only file that needs fixing, and the tests run
against a saved copy of the page, so no network is needed to check a fix.
"""

from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

# Column header on the page -> field name used in our code.
COLUMN_MAP = {
    "Symbol": "symbol",
    "Security": "company_name",
    "GICS Sector": "sector",
    "GICS Sub-Industry": "industry",
    "Headquarters Location": "headquarters",
}
REQUIRED_FIELDS = {"symbol", "company_name", "sector"}


class LayoutChangedError(Exception):
    """Raised when the page no longer has the structure the parser expects."""


def _clean_text(cell: Tag) -> str | None:
    """Return a cell's visible text, normalised, or None if empty.

    Removes footnote markers like '[1]' and collapses any whitespace
    (spaces, newlines, tabs) into single spaces.
    """
    text = re.sub(r"\[.*?\]", "", cell.get_text())
    text = " ".join(text.split())
    return text or None


def _find_constituents_table(soup: BeautifulSoup) -> Tag:
    """Locate the S&P 500 constituents table, with a fallback if its id changes."""
    table = soup.find("table", id="constituents")
    if isinstance(table, Tag):
        return table

    logger.warning("Table id='constituents' not found; searching wikitables by header instead")
    for candidate in soup.find_all("table", class_="wikitable"):
        headers = [_clean_text(th) for th in candidate.find_all("th")]
        if "Symbol" in headers and "Security" in headers:
            return candidate

    raise LayoutChangedError("Could not find the S&P 500 constituents table on the page")


def parse_sp500_companies(html: str) -> list[dict[str, str | None]]:
    """Extract company metadata from the Wikipedia 'List of S&P 500 companies' page.

    Columns are matched by header name, not by position, so reordering or adding
    columns on the page does not break the parser.

    Args:
        html: Raw HTML of the page.

    Returns:
        One dict per company with keys from ``COLUMN_MAP`` values. Optional
        fields that are missing on the page are set to None.

    Raises:
        LayoutChangedError: If the table or a required column is missing.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Headers like "GICS<br>Sector" would otherwise read as "GICSSector".
    for line_break in soup.find_all("br"):
        line_break.replace_with(" ")

    table = _find_constituents_table(soup)
    rows = table.find_all("tr")
    if len(rows) < 2:
        raise LayoutChangedError("Constituents table has no data rows")

    headers = [_clean_text(cell) for cell in rows[0].find_all(["th", "td"])]
    column_index = {COLUMN_MAP[h]: i for i, h in enumerate(headers) if h in COLUMN_MAP}

    missing_required = REQUIRED_FIELDS - column_index.keys()
    if missing_required:
        raise LayoutChangedError(f"Missing required columns {sorted(missing_required)}; page headers: {headers}")

    missing_optional = set(COLUMN_MAP.values()) - column_index.keys()
    if missing_optional:
        logger.warning("Optional columns not found, will be empty: %s", sorted(missing_optional))

    companies: list[dict[str, str | None]] = []
    for row in rows[1:]:
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        record: dict[str, str | None] = {field: None for field in COLUMN_MAP.values()}
        for field, index in column_index.items():
            if index < len(cells):
                record[field] = _clean_text(cells[index])
        if record["symbol"] is None:
            logger.warning("Skipping a row without a symbol")
            continue
        companies.append(record)

    logger.info("Parsed %d companies from the constituents table", len(companies))
    return companies