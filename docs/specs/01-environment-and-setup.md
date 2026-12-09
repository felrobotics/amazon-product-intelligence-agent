# Spec 01 — Environment & Project Setup

Draft refs: §7, §7.1, §8. Roadmap: Phase 1 (first step).

## 1. Toolchain

| Tool      | Version / rule |
| --------- | -------------- |
| Python    | 3.13, pinned in `.python-version` (already present) and `requires-python = ">=3.13,<3.14"` |
| uv        | Manages the interpreter, `.venv/`, dependencies and `uv.lock`. No `pip`, no `requirements.txt`. |
| just      | Task runner. Install with `uv tool install rust-just` (installed on the dev machine: 1.59.0). |
| LaTeX     | `latexmk` + `pdflatex` (default) or `lualatex`. Already installed. |
| Kaggle CLI | Only for `just download`. Run it as `uvx --with six kaggle` (see §6.1), not as a project dependency. |

## 2. Repository layout

```text
amazon-product-intelligence-agent/
├── data/                       # entirely gitignored; scripts create it
│   ├── raw/                    # amazon_products.csv, amazon_categories.csv
│   ├── amazon_products.db
│   ├── checkpoints.db          # LangGraph conversation state
│   ├── dataset_profile.json    # output of inspect_dataset.py
│   └── ingestion_report.json   # output of create_database.py
├── scripts/
│   ├── download_dataset.py
│   ├── inspect_dataset.py
│   ├── create_database.py
│   ├── validate_database.py
│   └── list_mcp_tools.py
├── src/product_intel/
│   ├── __init__.py
│   ├── config.py               # Settings (pydantic-settings)
│   ├── db.py                   # connection factory, row → model mapping
│   ├── models.py               # shared Pydantic domain models (spec 04)
│   ├── errors.py               # ToolError, ErrorCode (spec 04)
│   ├── scoring.py              # bayesian_rating, value_score (spec 04 §6)
│   ├── cli.py                  # argparse entry used by main.py (§7)
│   ├── llm.py                  # get_chat_model()
│   ├── ingestion/              # cleaning + loading logic used by scripts/create_database.py
│   │   ├── clean.py
│   │   └── load.py
│   ├── integrations/
│   │   ├── google_oauth.py
│   │   └── google_sheets_mcp.py
│   ├── tools/
│   │   ├── __init__.py         # ALL_TOOLS registry
│   │   ├── product_search.py
│   │   ├── product_comparison.py
│   │   ├── currency_converter.py
│   │   ├── web_search.py
│   │   ├── product_recommendation.py
│   │   ├── similar_products.py
│   │   ├── price_intelligence.py
│   │   ├── data_quality.py
│   │   └── comparison_pdf.py
│   ├── reporting/
│   │   ├── latex.py            # escaping, rendering, compiling
│   │   └── images.py           # image download and cache
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   └── workflow.py
│   └── prompts/
│       ├── system_prompt.py
│       └── narrative_prompt.py
├── reports/
│   ├── templates/product_comparison.tex.j2
│   └── generated/              # gitignored; PDFs land here
├── tests/                      # see spec 09
├── .secrets/                   # gitignored; Google OAuth client + token
├── main.py                     # CLI entry point (thin; calls product_intel.cli)
├── justfile
├── pyproject.toml
├── uv.lock
├── .env / .env.example
├── .gitignore
└── README.md
```

`scripts/*.py` import from `product_intel` and hold no business logic. Ingestion logic lives in
`product_intel.ingestion` so tests can build a fixture database with the same code.

## 3. Dependencies

Runtime (`uv add`):

```
langgraph langchain langchain-core langchain-mcp-adapters langgraph-checkpoint-sqlite
langchain-anthropic langchain-openai langchain-tavily
pydantic pydantic-settings python-dotenv
pandas scikit-learn httpx jinja2
google-auth google-auth-oauthlib
```

Development (`uv add --dev`): `pytest pytest-asyncio respx ruff`.

Add more provider packages (`langchain-google-genai`, …) only when they are used. Do not pin
versions by hand in `pyproject.toml`. `uv.lock` pins them.

`pyproject.toml` MUST also set:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/product_intel"]

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
markers = [
  "latex: needs a local LaTeX installation",
  "network: calls a real external service (opt-in)",
]
addopts = "-m 'not network'"

[tool.ruff]
line-length = 100
target-version = "py313"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "SIM"]
```

## 4. Configuration

### 4.1 `Settings` (`config.py`)

There is one `pydantic_settings.BaseSettings` class, loaded once through `get_settings()` (an
`lru_cache` function). It reads `.env`. Nothing else in the code calls `os.getenv`.

| Field | Env var | Type | Default |
| ----- | ------- | ---- | ------- |
| `llm_model` | `LLM_MODEL` | str | `anthropic:claude-sonnet-5-5` |
| `llm_temperature` | `LLM_TEMPERATURE` | float | `0.0` |
| `database_path` | `DATABASE_PATH` | Path | `data/amazon_products.db` |
| `raw_data_dir` | `RAW_DATA_DIR` | Path | `data/raw` |
| `checkpoint_db_path` | `CHECKPOINT_DB_PATH` | Path | `data/checkpoints.db` |
| `reports_dir` | `REPORTS_DIR` | Path | `reports/generated` |
| `latex_engine` | `LATEX_ENGINE` | `"pdflatex" \| "lualatex"` | `pdflatex` |
| `latex_timeout_s` | `LATEX_TIMEOUT_S` | int | `90` |
| `tavily_api_key` | `TAVILY_API_KEY` | SecretStr \| None | None |
| `exchange_rate_api_key` | `EXCHANGE_RATE_API_KEY` | SecretStr \| None | None |
| `exchange_rate_ttl_s` | `EXCHANGE_RATE_TTL_S` | int | `3600` |
| `http_timeout_s` | `HTTP_TIMEOUT_S` | float | `15.0` |
| `google_sheets_mcp_url` | `GOOGLE_SHEETS_MCP_URL` | str | `https://sheetsmcp.googleapis.com/mcp/v1` |
| `google_oauth_client_secrets_path` | `GOOGLE_OAUTH_CLIENT_SECRETS_PATH` | Path | `.secrets/google_client_secret.json` |
| `google_oauth_token_path` | `GOOGLE_OAUTH_TOKEN_PATH` | Path | `.secrets/google_token.json` |
| `google_sheets_spreadsheet_id` | `GOOGLE_SHEETS_SPREADSHEET_ID` | str \| None | None |
| `google_sheets_worksheet` | `GOOGLE_SHEETS_WORKSHEET` | str | `Comparisons` |
| `google_sheets_mcp_read_tool` | `GOOGLE_SHEETS_MCP_READ_TOOL` | str \| None | None (auto-detect, spec 03) |

Provider keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `LANGSMITH_*`, …) are read directly by
their LangChain packages and are not copied into `Settings`.

A missing optional key MUST NOT stop the app from starting. The tool that needs it returns a
`CONFIG_MISSING` error instead (spec 04).

### 4.2 `.env.example`

The existing `.env.example` is a general template for many projects. Add a block at the top
named `# --- Amazon Product Intelligence Agent ---` that lists every variable in the table above
with its default or an empty value. Keep the rest of the file. `.env.example` must never
contain real secrets.

### 4.3 `.gitignore`

It MUST ignore `.env`, `.venv/`, `.secrets/`, the whole `data/` folder (scripts create
`data/` and `data/raw/` on demand), `reports/generated/*` (except `.gitkeep`), `__pycache__/`,
`.pytest_cache/`, `.ruff_cache/`, and the LaTeX build leftovers `*.aux *.log *.fls *.fdb_latexmk *.out`.

## 5. LLM factory (`llm.py`)

```python
def get_chat_model(*, temperature: float | None = None) -> BaseChatModel:
    """init_chat_model(settings.llm_model, temperature=...)"""
```

It is the only place that builds a chat model. Tests pass in a fake model instead of calling it
(spec 09).

## 6. justfile

```just
set dotenv-load
set shell := ["bash", "-uc"]

default:
    @just --list

setup:                       # interpreter + .venv + locked deps
    uv python install 3.13
    uv sync

kaggle_dataset := "asaniczka/amazon-products-dataset-2023-1-4m-products"

download *ARGS:              # see §6.1; `just download --force` re-downloads
    uv run python scripts/download_dataset.py {{ARGS}}

inspect:
    uv run python scripts/inspect_dataset.py

db *ARGS:                    # e.g. just db --force
    uv run python scripts/create_database.py {{ARGS}}

validate-db:
    uv run python scripts/validate_database.py

mcp-tools:                   # list the Google Sheets MCP tools (spec 03)
    uv run python scripts/list_mcp_tools.py

run:                         # interactive agent
    uv run python main.py

compare-sheet *ARGS:         # one-shot spreadsheet run, e.g. just compare-sheet --currency COP
    uv run python main.py sheet {{ARGS}}

test *ARGS:
    uv run pytest {{ARGS}}

lint:
    uv run ruff check .
    uv run ruff format --check .

fmt:
    uv run ruff format .
    uv run ruff check --fix .

clean:
    rm -rf .pytest_cache .ruff_cache reports/generated/*.pdf
    find . -name __pycache__ -type d -prune -exec rm -rf {} +
```

### 6.1 Automatic dataset download (`just download`)

The dataset is downloaded from Kaggle with the official **Kaggle CLI**, run through `uvx --with six kaggle`.
It runs in its own throwaway environment and is not a project dependency.
`scripts/download_dataset.py` wraps that command so the recipe is safe to run more than once
and gives clear errors.

**Credentials.** Create a token at kaggle.com → *Settings → API → Create New Token*. Provide it in
one of these ways (checked in this order):

1. `KAGGLE_API_TOKEN` in `.env` (**preferred**, the current single-token format, verified
   with Kaggle CLI 2.2.5). just exports it through `set dotenv-load`, and the script also loads
   `.env` itself.
2. The legacy pair `KAGGLE_USERNAME` + `KAGGLE_KEY` in `.env`.
3. `~/.kaggle/kaggle.json`, which is the CLI default (file mode `600`).

Add `KAGGLE_API_TOKEN=` to the project block of `.env.example`. It is not a `Settings` field,
because only the download script uses it.

**CLI invocation:** run `uvx --with six kaggle ...`. Kaggle CLI 2.2.5 imports `six` but does not
declare it as a dependency, so plain `uvx kaggle` fails with `ModuleNotFoundError: six`. Drop
`--with six` once upstream fixes this.

**Behaviour of `scripts/download_dataset.py [--force]`:**

1. If `data/raw/amazon_products.csv` and `data/raw/amazon_categories.csv` both exist and
   `--force` is not given, print `dataset already present` and exit 0. The download is about
   376 MB of CSV, so this skip saves real time.
2. If no credential source is found, exit 2 with a message that gives the three options
   above. Do not call Kaggle.
3. Run `uvx --with six kaggle datasets download -d <dataset> -p data/raw --unzip --force` with
   `subprocess.run(check=True)`. The dataset slug is a constant in the script, matching
   `kaggle_dataset` in the justfile.
4. Check that both expected CSVs exist and are not empty. Delete any leftover `*.zip` in
   `data/raw/`.
5. Print each file name and size, then the next step: `just inspect`, then `just db`.

On HTTP 401/403 (bad key, or dataset terms not accepted), exit 1 and print the Kaggle error.
Remind the user to open the dataset page in a browser once and accept its terms if Kaggle asks.

Typical first run: `just setup && just download && just inspect && just db && just validate-db`.

## 7. CLI (`main.py`)

| Command | Behaviour |
| ------- | --------- |
| `python main.py` | Interactive REPL. Each line goes to the graph under one `thread_id` (a new UUID per session, printed at start). `--thread <id>` resumes an earlier conversation. `exit`/`quit`/Ctrl-D ends the session. |
| `python main.py ask "<question>"` | One question, prints the answer, exits. |
| `python main.py sheet [--currency XXX]` | Runs the spreadsheet workflow directly. It sends the graph a fixed message ("Compare the product pairs in the Google Sheet[ in XXX]") and prints the per-pair results table. Exit code 1 if every pair failed. |

Use `argparse`. Tool calls are printed as one dim line each (`→ search_products(query='…')`),
so the demo shows which tools the agent picks.

## Acceptance criteria

- **ENV-01** On a clean checkout, `just setup` creates `.venv/` with Python 3.13 and installs from `uv.lock`.
- **ENV-02** `uv run python -c "import product_intel"` works.
- **ENV-03** `just lint` and `just test` pass on the empty skeleton.
- **ENV-04** `git check-ignore .env .venv .secrets data/amazon_products.db` matches all four.
- **ENV-05** `get_settings()` loads with only `.env.example` values, so no secrets are needed to import the app.
- **ENV-06** With Kaggle credentials set, `just download` on an empty `data/raw/` produces both CSVs. A second run skips the download and exits 0. Without credentials it exits 2 with setup instructions.
