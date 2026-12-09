"""Shared fixtures (spec 09 §2): a small database built by the real ingestion code."""

import json
import os
from pathlib import Path

import pytest

from product_intel.ingestion.load import BuildResult, build_database

FIXTURES = Path(__file__).parent / "fixtures"

# Settings that `just` exports from .env; offline tests must never see the real values.
PROJECT_ENV_PREFIXES = ("GOOGLE_", "TAVILY_", "EXCHANGE_RATE_", "DATABASE_PATH", "LLM_")


@pytest.fixture(autouse=True)
def isolated_env(request, monkeypatch):
    """Offline tests run as if .env were empty. Live (network) tests keep the real values."""
    if request.node.get_closest_marker("network"):
        return
    for name in list(os.environ):
        if name.startswith(PROJECT_ENV_PREFIXES):
            monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def fixture_build(tmp_path_factory) -> BuildResult:
    db = tmp_path_factory.mktemp("db") / "amazon_products.db"
    result = build_database(FIXTURES, db, chunk_size=7, progress=lambda _: None)
    # like scripts/create_database.py: the report sits next to the database
    (db.parent / "ingestion_report.json").write_text(json.dumps(result.report))
    return result


@pytest.fixture(scope="session")
def fixture_db(fixture_build: BuildResult) -> Path:
    return fixture_build.database
