"""Shared helpers for the report tests: a fixture comparison and tiny valid images."""

from contextlib import closing

import pytest
from report_helpers import GENERATED_AT, FixedRate

from product_intel.config import Settings
from product_intel.db import connect
from product_intel.reporting import latex
from product_intel.reporting.models import ReportRequest
from product_intel.reporting.narrative import fallback_narrative
from product_intel.tools.product_comparison import CompareInput, compare_products


@pytest.fixture
def comparison(fixture_db):
    """Sony headphones vs the Sonos speaker whose title is full of LaTeX specials and an emoji."""
    with closing(connect(fixture_db)) as conn:
        return compare_products(
            CompareInput(product_id_1="B0HEAD0001", product_id_2="B0SPKR0002", currency="COP"),
            conn=conn,
            rates=FixedRate(),
        )


@pytest.fixture
def report_request(comparison, tmp_path):
    return ReportRequest(
        comparison=comparison,
        narrative=fallback_narrative(comparison),
        generated_at=GENERATED_AT,
        output_dir=tmp_path / "out",
    )


@pytest.fixture
def report_settings(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, reports_dir=tmp_path / "reports")
    monkeypatch.setattr(latex, "get_settings", lambda: settings)
    return settings
