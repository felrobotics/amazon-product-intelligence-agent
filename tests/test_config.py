from pathlib import Path

from product_intel import PROJECT_ROOT
from product_intel.config import Settings


def test_settings_load_from_env_example_without_secrets(monkeypatch):
    """ENV-05: the app config loads with only .env.example values."""
    for var in ("TAVILY_API_KEY", "EXCHANGE_RATE_API_KEY", "GOOGLE_SHEETS_SPREADSHEET_ID"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=PROJECT_ROOT / ".env.example")
    assert s.database_path == Path("data/amazon_products.db")
    assert s.latex_engine == "pdflatex"
    assert s.tavily_api_key is None
    # Empty values in .env.example mean "unset".
    assert s.google_sheets_spreadsheet_id is None
    assert s.exchange_rate_api_key is None


def test_resolve_anchors_relative_paths_at_project_root():
    s = Settings(_env_file=None)
    assert s.resolve(Path("data/raw")) == PROJECT_ROOT / "data/raw"
    assert s.resolve(Path("/tmp/x")) == Path("/tmp/x")
