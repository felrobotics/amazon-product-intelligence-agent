set dotenv-load
set shell := ["bash", "-uc"]

kaggle_dataset := "asaniczka/amazon-products-dataset-2023-1-4m-products"

default:
    @just --list

# Install Python 3.13 and sync .venv from uv.lock
setup:
    uv python install 3.13
    uv sync

# Download the Kaggle dataset into data/raw (--force to re-download)
download *ARGS:
    uv run python scripts/download_dataset.py {{ARGS}}

# Profile the raw CSVs into data/dataset_profile.json
inspect:
    uv run python scripts/inspect_dataset.py

# Build data/amazon_products.db from the CSVs (e.g. just db --force)
db *ARGS:
    uv run python scripts/create_database.py {{ARGS}}

# Validate the imported database
validate-db:
    uv run python scripts/validate_database.py

# List the Google Sheets MCP tools
mcp-tools:
    uv run python scripts/list_mcp_tools.py

# Interactive agent
run:
    uv run python main.py

# One-shot spreadsheet run (e.g. just compare-sheet --currency COP)
compare-sheet *ARGS:
    uv run python main.py sheet {{ARGS}}

# Run the test suite
test *ARGS:
    uv run pytest {{ARGS}}

# Lint and check formatting
lint:
    uv run ruff check .
    uv run ruff format --check .

# Format the code
fmt:
    uv run ruff format .
    uv run ruff check --fix .

# Remove caches and generated reports
clean:
    rm -rf .pytest_cache .ruff_cache reports/generated/*.pdf
    find . -name __pycache__ -type d -prune -exec rm -rf {} +
