"""Application settings (spec 01 §4). The only place that reads the environment."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from product_intel import PROJECT_ROOT


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env holds many unrelated keys
        env_ignore_empty=True,  # `KEY=` in .env means "unset"
    )

    # LLM
    llm_model: str = "anthropic:claude-sonnet-5-5"
    # Unset by default: current reasoning models (GPT-6.x, Claude 5.x) reject a custom value.
    llm_temperature: float | None = None
    llm_reasoning_effort: str | None = None  # e.g. "low" for faster OpenAI reasoning models

    # Paths (relative paths are resolved against the project root)
    database_path: Path = Path("data/amazon_products.db")
    raw_data_dir: Path = Path("data/raw")
    checkpoint_db_path: Path = Path("data/checkpoints.db")
    reports_dir: Path = Path("reports/generated")

    # LaTeX
    latex_engine: Literal["pdflatex", "lualatex"] = "pdflatex"
    latex_timeout_s: int = 90

    # External APIs
    tavily_api_key: SecretStr | None = None
    exchange_rate_api_key: SecretStr | None = None
    exchange_rate_ttl_s: int = 3600
    http_timeout_s: float = 15.0

    # Google Sheets MCP
    google_sheets_mcp_url: str = "https://sheetsmcp.googleapis.com/mcp/v1"
    google_oauth_client_secrets_path: Path = Path(".secrets/google_client_secret.json")
    google_oauth_token_path: Path = Path(".secrets/google_token.json")
    google_sheets_spreadsheet_id: str | None = None
    google_sheets_worksheet: str = "Comparisons"
    google_sheets_mcp_read_tool: str | None = None

    def resolve(self, path: Path) -> Path:
        """Return `path` as absolute, anchored at the project root when relative."""
        return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache
def get_settings() -> Settings:
    return Settings()
