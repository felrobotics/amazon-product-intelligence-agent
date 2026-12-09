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

# List the Google Sheets MCP tools; first run opens Google sign-in (options: --verbose, --json, --read)
mcp-tools *ARGS:
    uv run python scripts/list_mcp_tools.py {{ARGS}}

# Read the comparison pairs from the Google Sheet and print them
read-sheet:
    uv run python scripts/list_mcp_tools.py --read

# Make a comparison PDF with the rule-based summary (e.g. just report B098FH5P3C B09CGB6VRR --currency COP)
report ID1 ID2 *ARGS:
    uv run python scripts/make_report.py {{ID1}} {{ID2}} {{ARGS}}

# Chat with the agent (resume a session with: just run --thread <id>)
run *ARGS:
    uv run python main.py {{ARGS}}

# Ask the agent one question (e.g. just ask "best headphones under $100")
ask QUESTION:
    uv run python main.py ask "{{QUESTION}}"

# Compare every pair in the Google Sheet, one PDF per row (e.g. just compare-sheet --currency COP)
compare-sheet *ARGS:
    uv run python main.py sheet {{ARGS}}

# Record the spec 09 demo scenarios in docs/demo/ (real model, full DB): just demo --only 8 9
demo *ARGS:
    uv run python scripts/run_demo.py {{ARGS}}

# Run the offline tests (extra pytest options pass through, e.g. just test -k pairs)
test *ARGS:
    uv run pytest {{ARGS}}

# Run only the live tests against real services (Google Sheets, ...)
test-live:
    uv run pytest -m network -v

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
