# Amazon Product Intelligence Agent

An AI agent built with **LangGraph** that answers questions about a local SQLite catalog of
~1.4M Amazon products. It searches, compares, recommends, analyses prices and checks data
quality. It reads product pairs from a **Google Sheet** (through MCP) and generates one **LaTeX
PDF** comparison report per pair.

- Project overview: [`docs/project-draft.md`](docs/project-draft.md)
- Buildable specs: [`docs/specs/`](docs/specs/00-index.md) (when the two differ, the specs win)

## Example report

For each pair of products, the agent writes a two-page PDF comparison. It shows both products
side by side, prices converted to another currency (here Colombian pesos), a comparison table
with the better value shaded green, a value score, and a summary with a recommendation.

<p align="center">
  <img src="docs/images/report-example.png" alt="First page of a generated PDF comparison report: Bose QuietComfort 45 vs Sony WH-XB910N, with product cards, prices in COP and a comparison table" width="640">
  <br>
  <em>Page 1 of the Bose QuietComfort 45 vs Sony WH-XB910N report</em>
</p>

To make this report yourself:

```bash
# just report <product_id_1> <product_id_2> --currency <currency_code>
just report B098FH5P3C B09CGB6VRR --currency COP
```

## What it does

You talk to the agent in plain language. It picks the right tool for each request:

| Tool | Example request |
| ---- | --------------- |
| Product Search | "Find wireless headphones under $100 with at least 4.5 stars" |
| Product Comparison | "Compare B0ABC123 and B0DEF456. Which one is better value?" |
| Currency Converter | "How much does this laptop cost in Colombian pesos?" |
| Web Search | "Find the latest specifications for this laptop" |
| Product Recommendation | "Recommend five headphones under $150" |
| Similar Product Finder | "Find cheaper alternatives to this Logitech keyboard" |
| Price Intelligence | "What is the median price of wireless headphones by brand?" |
| Data Quality Checker | "How many products have missing prices?" |
| LaTeX PDF Generator | "Make a PDF report comparing these two products" |

### Combining tools

Most real questions need more than one tool. The agent chains them by itself: it turns a
product name into an ID, then calls the tool that answers the question, then checks the
candidates. The CLI shows each call as `→ tool(...)`. These are real runs:

**"Something like the Sony WH-XB910N but cheaper"**

```text
→ search_products(query='Sony WH-XB910N', limit=5)                      # name -> ASIN B09CGB6VRR
→ find_similar_products(product_id='B09CGB6VRR', cheaper_only=True, limit=8)
→ search_products(query='Soundcore Q30', category='Headphones & Earbuds', limit=5)
→ search_products(query='JBL Tune 760NC', category='Headphones & Earbuds', limit=4)
```

The agent found the product's ID, got the cheaper look-alikes, then searched for well-known
models from other brands too, since title similarity tends to return the same brand.

**"Find wireless headphones under 100 dollars with at least 4.5 stars, top 3"**

```text
→ recommend_products(query='wireless headphones', max_price=99.99, min_rating=4.5, limit=8)
→ recommend_products(query='wireless over ear headphones', max_price=99.99, min_rating=4.5, limit=20)
→ search_products(query='JBL Tune 510BT', min_rating=4.5, max_price=99.99, limit=3)
→ search_products(query='Soundcore Q30', min_rating=4.5, max_price=99.99, limit=3)
→ search_products(query='Sony WH-CH520', min_rating=4.5, max_price=99.99, limit=3)
```

The first ranking was mostly earbuds, so the agent narrowed the query to over-ear headphones,
then checked specific models before answering with a top-3 table.

**"Compare the products in the Google Sheet in COP"**

```text
→ get_product_comparison_pairs(currency='COP')
  [1/2] row 2 ✓ reports/generated/comparison_B0721L9N3P_B074QMLG8K.pdf
  [2/2] row 3 ✓ reports/generated/comparison_B098FH5P3C_B09CGB6VRR.pdf
```

Here the model makes only one call. The application then runs the comparison, the currency
conversion, the AI summary and the LaTeX PDF for every row itself (see below).

### Spreadsheet comparison workflow

The main workflow uses a Google Sheet named **Amazon Product Comparisons**. Its
**Comparisons** worksheet has two columns:

| product_id_1 | product_id_2 |
| ------------ | ------------ |
| B0ABC123     | B0DEF456     |
| B0GHI789     | B0JKL012     |

Ask *"Compare the products in the Google Sheet"* (optionally *"…in COP"*). For each row, the agent then:

```text
Google Sheets (MCP) ─> read pairs ─> for each row:
    fetch both products (SQLite) ─> compare ─> optional currency conversion
    ─> LLM summary & recommendation ─> LaTeX ─> comparison_<id1>_<id2>.pdf
```

Each row is processed on its own. A bad or unknown product ID only fails that row, and the
final answer lists every row with its PDF path or the reason it failed.

Each PDF shows the two products side by side (image, name, brand, price, rating), a comparison
table with the better value highlighted, price and review analysis, and an AI-written summary
and recommendation.

## How it works

The agent is a **LangGraph** state graph with two kinds of path:

- **LLM-selected tools:** for normal questions, the chat model decides which tools to call
  (a ReAct loop) and answers from their results. It never invents prices or ratings.
- **Application-controlled steps:** once the spreadsheet pairs are loaded, the graph itself
  loops over every row and makes sure each one produces its own PDF. This saves LLM calls and
  makes batch runs predictable.

Tools are typed with **Pydantic** schemas. Google Sheets access goes through Google's
**Model Context Protocol (MCP)** server with OAuth 2.0 (read-only). Conversations are saved in
SQLite, so a session can be resumed.

## Tech stack

| Area | Technology |
| ---- | ---------- |
| Language & tooling | Python 3.13, uv, just, ruff, pytest |
| Agent | LangGraph, LangChain chat models (provider set in `.env`) |
| Data | SQLite 3 (with FTS5 full-text search), Pandas |
| Similarity | scikit-learn (TF-IDF + cosine similarity) |
| External services | Google Sheets MCP, Tavily web search, ExchangeRate-API |
| Reports | LaTeX (`latexmk` + `pdflatex`/`lualatex`), Jinja2 templates |

## Status

| Phase | Scope | State |
| ----- | ----- | ----- |
| 1 | Environment, dataset download, SQLite database | ✅ Done: `just download`, `just inspect`, `just db` (~35 s, 1,426,336 products), `just validate-db` (9/9 checks) |
| 2 | Google Sheets MCP integration | ✅ Done: OAuth sign-in, `just read-sheet` reads the demo sheet through Google's Sheets MCP server, `just test-live` passes |
| 3 | Core tools: search, comparison, currency, web search | ✅ Done: 4 tools + shared scoring; searches < 100 ms on the full catalog; live currency (COP) and Tavily checks pass |
| 4 | LaTeX PDF comparison report | ✅ Done: 2-page A4 report with images, shaded comparison table, prices in another currency, summary and recommendation; `just report ID1 ID2` |
| 5 | Intelligence tools: recommendation, similar products, price, data quality | ✅ Done: transparent recommendation scores, TF-IDF similar products (0.3 s cold, 5 ms cached), price statistics by category or brand, 9 data-quality checks |
| 6 | LangGraph agent | ✅ Done: GPT-6.2 Sol picks among 10 tools; the sheet batch runs every row itself (one model call) with AI-written PDF summaries; conversations persist |
| 7 | Testing and demonstration | ✅ Done: 325 offline tests; every acceptance criterion of specs 01–08 mapped to its evidence in [docs/acceptance.md](docs/acceptance.md); 11 demo scenarios recorded with the real model in [docs/demo/](docs/demo/README.md) (11/11 pass) |

## Prerequisites

| Tool | Notes |
| ---- | ----- |
| [uv](https://docs.astral.sh/uv/) | Manages Python 3.13, `.venv/` and dependencies |
| [just](https://just.systems/) | Task runner: `uv tool install rust-just` |
| LaTeX | `latexmk` + `pdflatex` (or `lualatex`), for the PDF reports (Phase 4) |
| Kaggle account | API token for the dataset download |

## Quick start

```bash
just setup                  # install Python 3.13 and sync .venv from uv.lock
cp .env.example .env        # then fill in the keys you need (see below)
just download               # Kaggle dataset -> data/raw/ (about 99 MB zipped, 359 MB unzipped)
just inspect                # profile the CSVs -> data/dataset_profile.json
just db                     # build data/amazon_products.db (~35 s, ~650 MB)
just validate-db            # integrity, counts, indexes, FTS smoke test
```

### Data pipeline

`just download` fetches the raw data. `just db` does not download anything: it turns the
downloaded CSVs into the SQLite database that the agent queries. Run the steps in this order:

| Step | What it does | Reads | Writes |
| ---- | ------------ | ----- | ------ |
| `just download` | Gets the dataset from Kaggle | Kaggle | `data/raw/amazon_products.csv`, `data/raw/amazon_categories.csv` |
| `just inspect` | Profiles the CSVs, read-only (optional) | the CSVs | `data/dataset_profile.json` |
| `just db` | Cleans the rows and builds the database | the CSVs | `data/amazon_products.db`, `data/ingestion_report.json` |
| `just validate-db` | Checks that the database is sound | the database | nothing (prints PASS/FAIL) |

- If the CSVs are missing, `just db` stops and tells you to run `just download` first.
- If the database already exists, `just db` refuses to overwrite it. Use `just db --force` to rebuild it.
- `just db --limit 10000` loads only the first 10,000 products, for a quick test build.

### Using the agent

```bash
just run                                     # chat; each tool the agent calls is shown as → tool(...)
just run --thread <id>                       # resume an earlier conversation (the id is printed at start)
just ask "best headphones under 100 dollars" # one question, then exit
just compare-sheet --currency COP            # one PDF per row of the Google Sheet
```

Example questions: *"Compare B098FH5P3C and B09CGB6VRR in COP"*, *"Find cheaper alternatives to
B09CGB6VRR"*, *"Median price of headphones by brand"*, *"How many products have no price?"*,
*"Make a PDF comparing B0721L9N3P and B074QMLG8K"*.

Run `just` with no arguments to list every recipe.

## Configuration (`.env`)

`.env` is gitignored. `.env.example` lists every variable with its default. The main ones:

| Variable | Used for |
| -------- | -------- |
| `KAGGLE_API_TOKEN` | `just download`. Create it at kaggle.com → Settings → API → Create New Token. `KAGGLE_USERNAME` + `KAGGLE_KEY`, or `~/.kaggle/kaggle.json`, also work. |
| `LLM_MODEL` + provider key | Chat model as `provider:model`, e.g. `openai:gpt-6.2-sol` with `OPENAI_API_KEY` (used here) or `anthropic:claude-sonnet-5-5` with `ANTHROPIC_API_KEY`. Leave `LLM_TEMPERATURE` empty for reasoning models. |
| `TAVILY_API_KEY` | Web search tool |
| `EXCHANGE_RATE_API_KEY` | Optional; currency conversion works without it |
| `GOOGLE_SHEETS_SPREADSHEET_ID`, `GOOGLE_OAUTH_CLIENT_SECRETS_PATH` | Google Sheets MCP input |

### Google Sheets setup (one time)

1. In Google Cloud Console, create or pick a project and enable the **Google Sheets API**
   (and the Google Sheets MCP API if it is listed).
2. Configure the OAuth consent screen and add yourself as a test user.
3. Create an OAuth client ID of type **Desktop app** and download the JSON to
   `.secrets/google_client_secret.json` (gitignored).
4. Create the sheet (worksheet `Comparisons`, header `product_id_1 | product_id_2` in row 1) and
   put its ID (the long part of its URL) in `GOOGLE_SHEETS_SPREADSHEET_ID` in `.env`.
5. Run `just read-sheet`. It opens the browser once for consent, saves the token to
   `.secrets/google_token.json` (mode 600), lists the server tools and prints the pairs it read.

The agent only gets read-only access (`spreadsheets.readonly`) and never writes to the sheet.

#### The `.secrets/` folder

`.secrets/` sits in the project root, next to `.env`. It holds the Google credentials and is
**gitignored**, so nothing in it is ever committed. Create it once with
`mkdir -p .secrets && chmod 700 .secrets`.

| File | What it is | Who creates it |
| ---- | ---------- | -------------- |
| `.secrets/google_client_secret.json` | The OAuth client ID of your Google Cloud project (type *Desktop app*). It identifies the app, not your account. | You: download it from Google Cloud Console (step 3) |
| `.secrets/google_token.json` | Your access and refresh token after you sign in. It gives read-only access to your sheets. Mode `600`. | The app, on the first `just mcp-tools` run (step 5) |

- Never share either file. If one leaks, delete the OAuth client in Google Cloud and create a new one.
- Delete `google_token.json` to sign in again (for example, with a different Google account).
- To keep the files elsewhere, set `GOOGLE_OAUTH_CLIENT_SECRETS_PATH` and `GOOGLE_OAUTH_TOKEN_PATH` in `.env`.

## Commands

| Recipe | Purpose | Available |
| ------ | ------- | --------- |
| `just setup` | Install Python 3.13 and sync `.venv` | ✅ |
| `just download [--force]` | Download the Kaggle dataset into `data/raw/`; skipped if already present | ✅ |
| `just test` / `just lint` / `just fmt` | Tests (pytest), lint and format (ruff) | ✅ |
| `just test-live` | Live tests against the real services and the full database; not part of `just test` | ✅ |
| `just demo [--only 8 9]` | Run the demo scenarios with the real model and record them in `docs/demo/` | ✅ |
| `just inspect` | Profile the raw CSVs into `data/dataset_profile.json` | ✅ |
| `just db [--force] [--limit N]` / `just validate-db` | Build and validate `data/amazon_products.db` (writes `data/ingestion_report.json`) | ✅ |
| `just mcp-tools [--json] [--read]` | List the Google Sheets MCP tools; `--read` also reads the configured sheet. The first run opens a browser for Google sign-in | ✅ |
| `just read-sheet` | Read the comparison pairs from the Google Sheet and print them | ✅ |
| `just report ID1 ID2 [--currency COP]` | Make a comparison PDF in `reports/generated/` with the rule-based summary (no LLM needed) | ✅ |
| `just run [--thread ID]` / `just ask "…"` | Chat with the agent / ask one question | ✅ |
| `just compare-sheet [--currency COP]` | Compare every pair in the Google Sheet, one PDF per row | ✅ |
| `just clean` | Remove caches and generated reports | ✅ |

## Dataset

[Amazon Products Dataset 2023 – 1.4M Products](https://www.kaggle.com/datasets/asaniczka/amazon-products-dataset-2023-1-4m-products)
(licence ODC-By). It is a catalog snapshot with these columns:
`asin, title, imgUrl, productURL, stars, reviews, price, listPrice, category_id, isBestSeller, boughtInLastMonth`,
plus a categories file (`id, category_name`). There is no brand or description column, so the
brand is inferred from the product title (spec 02). It is a best-effort guess: about 38% of
products get no brand, and some generic first words still slip through.

## Project layout

```text
src/product_intel/   Python package: config, ingestion, tools, reporting, graph, prompts
scripts/             Thin command-line scripts used by the justfile
reports/             LaTeX templates and generated PDFs
tests/               pytest suite
docs/                Project draft, specs, acceptance matrix, demo transcripts
data/                Raw CSVs and SQLite databases (gitignored)
.secrets/            Google OAuth client secret and token (gitignored)
```

## Known issue

Kaggle CLI 2.2.5 does not declare its `six` dependency, so the project runs it as
`uvx --with six kaggle`. `just download` already does this.
