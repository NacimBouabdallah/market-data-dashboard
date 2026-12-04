"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sp500_html() -> str:
    """Saved copy of the Wikipedia S&P 500 table (no network access in tests)."""
    return (FIXTURES_DIR / "sp500_sample.html").read_text(encoding="utf-8")