"""Tests for the Beautiful Soup parser, run against a saved HTML fixture."""

from __future__ import annotations

import logging

import pytest

from scraper.parsers import LayoutChangedError, parse_sp500_companies


def by_symbol(companies: list[dict[str, str | None]]) -> dict[str, dict[str, str | None]]:
    """Index parsed rows by symbol for easy lookups."""
    return {company["symbol"]: company for company in companies}


def test_parses_every_company_row(sp500_html: str) -> None:
    companies = parse_sp500_companies(sp500_html)
    assert [company["symbol"] for company in companies] == ["AAPL", "BRK.B", "MSFT", "NVDA"]


def test_header_split_by_line_break_is_recognised(sp500_html: str) -> None:
    # The page writes the header as "GICS<br />Sector".
    apple = by_symbol(parse_sp500_companies(sp500_html))["AAPL"]
    assert apple["sector"] == "Information Technology"


def test_links_and_footnotes_are_cleaned(sp500_html: str) -> None:
    apple = by_symbol(parse_sp500_companies(sp500_html))["AAPL"]
    assert apple["company_name"] == "Apple Inc."
    assert apple["headquarters"] == "Cupertino, California"  # "[1]" footnote removed
    assert apple["industry"] == "Technology Hardware, Storage & Peripherals"


def test_empty_cell_becomes_none(sp500_html: str) -> None:
    berkshire = by_symbol(parse_sp500_companies(sp500_html))["BRK.B"]
    assert berkshire["industry"] is None


def test_falls_back_when_table_id_changes(sp500_html: str) -> None:
    html = sp500_html.replace('id="constituents"', 'id="renamed-table"')
    companies = parse_sp500_companies(html)
    assert len(companies) == 4  # found by headers, and the decoy "changes" table was ignored


def test_missing_optional_column_gives_none_and_warns(sp500_html: str, caplog: pytest.LogCaptureFixture) -> None:
    html = sp500_html.replace("<th>Headquarters Location</th>", "<th>Head office</th>")
    with caplog.at_level(logging.WARNING, logger="scraper.parsers"):
        companies = parse_sp500_companies(html)
    assert all(company["headquarters"] is None for company in companies)
    assert "headquarters" in caplog.text


def test_missing_required_column_raises(sp500_html: str) -> None:
    html = sp500_html.replace("<th>Security</th>", "<th>Company</th>")
    with pytest.raises(LayoutChangedError, match="company_name"):
        parse_sp500_companies(html)


def test_page_without_table_raises() -> None:
    with pytest.raises(LayoutChangedError):
        parse_sp500_companies("<html><body><p>This page has moved.</p></body></html>")