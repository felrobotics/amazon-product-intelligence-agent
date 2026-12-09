"""Shared fixtures (spec 09 §2): a small database built by the real ingestion code."""

from pathlib import Path

import pytest

from product_intel.ingestion.load import BuildResult, build_database

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fixture_build(tmp_path_factory) -> BuildResult:
    db = tmp_path_factory.mktemp("db") / "amazon_products.db"
    return build_database(FIXTURES, db, chunk_size=7, progress=lambda _: None)


@pytest.fixture(scope="session")
def fixture_db(fixture_build: BuildResult) -> Path:
    return fixture_build.database
