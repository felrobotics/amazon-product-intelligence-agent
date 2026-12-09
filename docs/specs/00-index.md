# Amazon Product Intelligence Agent — Specifications

These specs turn [`../project-draft.md`](../project-draft.md) into buildable contracts. The draft
says *what* and *why*. The specs say *exactly what to build*: names, schemas, inputs, outputs,
error behaviour and acceptance criteria. When the two disagree, the spec wins. Change the spec
first, then the code.

## Spec map

| #  | Spec                                                             | Covers (draft §)  | Roadmap phase |
| -- | ---------------------------------------------------------------- | ----------------- | ------------- |
| 01 | [Environment & project setup](01-environment-and-setup.md)        | §7, §7.1, §8      | Phase 1 ✅    |
| 02 | [Dataset & SQLite database](02-data-and-database.md)             | §2                | Phase 1 ✅    |
| 03 | [Google Sheets MCP integration](03-google-sheets-mcp.md)          | §3                | Phase 2 ✅    |
| 04 | [Shared tool conventions & domain models](04-tool-conventions.md) | §4 (cross-cutting) | Phase 3 ✅   |
| 05 | [Core tools](05-core-tools.md): search, compare, currency, web    | §4.1–4.4          | Phase 3 ✅    |
| 06 | [PDF comparison report](06-pdf-report.md)                         | §4.9              | Phase 4 ✅    |
| 07 | [Intelligence tools](07-intelligence-tools.md): recommend, similar, price, quality | §4.5–4.8 | Phase 5 ✅ |
| 08 | [LangGraph agent](08-agent-graph.md)                              | §5, §6            | Phase 6 ✅    |
| 09 | [Testing & acceptance](09-testing-and-acceptance.md)             | §9 Phase 7        | Phase 7       |

Build in spec order. Each spec ends with a numbered list of acceptance criteria (for example
`DB-03`). A phase is done when all of its criteria pass.

## Conventions used in the specs

- **MUST / SHOULD / MAY** have their RFC 2119 meanings.
- Code identifiers, file paths and env variables are written in `monospace`.
- The Python package is `product_intel` (see spec 01). Paths such as `tools/product_search.py`
  are relative to `src/product_intel/`, unless they start with `scripts/`, `tests/`, `data/` or
  `reports/`.
- "Product ID" always means the Amazon ASIN: 10 characters, `[A-Z0-9]`.
- Money is in **USD** unless a currency is stated. The dataset is scraped from amazon.com.

## Decisions taken while writing the specs

These fill gaps or correct assumptions in the draft. Each is explained in the spec it belongs to.

| ID   | Decision | Why |
| ---- | -------- | --- |
| D-01 | Source code lives in a `src/product_intel/` package. The draft's folders (`tools/`, `graph/`, `integrations/`, `prompts/`) become subpackages. `reports/` stays at the root for templates and output. | Top-level folders named `tools` and `graph` collide easily on `sys.path`. A src layout is the uv default and gives clean imports and tests. |
| D-02 | The source CSV has **no brand and no description column**. `product_brand` is derived from the title with a documented heuristic. `product_description` is dropped. | Real columns of the Kaggle dataset: `asin, title, imgUrl, productURL, stars, reviews, price, listPrice, category_id, isBestSeller, boughtInLastMonth`. **Confirmed** from the downloaded CSV headers (2026-12-09). |
| D-03 | `isBestSeller` and `boughtInLastMonth` are kept as `is_best_seller` and `bought_in_last_month`. | Useful ranking signals at no cost. The draft allows extra source columns. |
| D-04 | Keyword search uses a SQLite **FTS5** index on titles, not `LIKE '%…%'`. | `LIKE` with a leading wildcard scans all 1.4M rows on every query. |
| D-05 | A price of `0` and a list price of `0` in the source mean "unknown" and are stored as `NULL`. A rating of `0` with `0` reviews is stored as `NULL`. | Otherwise averages and "cheapest" queries are wrong. |
| D-06 | Web search uses **Tavily** (`TAVILY_API_KEY` already exists in `.env`). | The draft leaves the provider open. Tavily has a first-party LangChain integration. |
| D-07 | Currency conversion uses **ExchangeRate-API's open endpoint** (`open.er-api.com`, no key needed). A key-based endpoint is used when `EXCHANGE_RATE_API_KEY` is set. | Supports COP, which the draft's examples need. ECB-based free APIs (Frankfurter) do not include COP. |
| D-08 | The LLM is chosen by one setting, `LLM_MODEL` (`provider:model`, read by LangChain `init_chat_model`). The provider-native key variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, …) are used. The generic `LLM_API_KEY` from the draft is dropped. | LangChain chat models read provider-native variables, and the user's `.env` already has them. |
| D-09 | Product Search also does exact lookup by ID (`product_ids` input). No separate "get product" tool. | Draft §5.1 step 6 uses Product Search to fetch both products of a pair. |
| D-10 | The spreadsheet workflow is a **deterministic graph branch**. The LLM calls `get_product_comparison_pairs` once. A `process_pairs` node then loops over the rows without further tool-selection LLM calls. One LLM call per pair writes the summary. A `report_results` node writes the final answer. | Draft §6: keep deterministic operations away from the LLM. |
| D-11 | Data-quality "duplicate IDs" is answered from the ingestion report (`data/ingestion_report.json`). The primary key means the database cannot contain duplicates. | The two-table schema stays as the draft wants it. |
| D-12 | LaTeX is compiled with `latexmk` driving `pdflatex` by default. `LATEX_ENGINE=lualatex` switches the engine. | `pdflatex`, `lualatex` and `latexmk` are already installed on the dev machine. |
| D-13 | Conversation persistence uses the LangGraph SQLite checkpointer in `data/checkpoints.db`. | Draft Phase 6 asks for conversation persistence. It reuses SQLite and needs no new service. |
| D-14 | `just download` fetches the dataset from Kaggle automatically (Kaggle CLI through `uvx`, credentials from `KAGGLE_API_TOKEN` in `.env`, tested and working). It skips the download if the CSVs are already in `data/raw/`. | No manual download step. The pipeline can be fully reproduced with `just` commands. |

## Open questions (resolve before or during the named phase)

| ID   | Question | Phase | Default if unanswered |
| ---- | -------- | ----- | --------------------- |
| Q-01 | ~~Exact tool names and argument shapes of the Google Sheets MCP server.~~ **Answered 2026-12-09**: `get_values(spreadsheetId, range)` returns a `ValueRange` `{range, values}`. See spec 03 Appendix A. | 2 | — |
| Q-02 | ~~Does the Google MCP endpoint accept a user OAuth token from an installed-app flow?~~ **Answered 2026-12-09: yes**, with a *Desktop app* OAuth client, the `spreadsheets.readonly` scope, and the Sheets MCP API enabled in the client's project. | 2 | — |
| Q-03 | ~~Default target currency for spreadsheet runs.~~ **Kept the default:** USD unless the user asks (`just compare-sheet --currency COP`). | 6 | — |
| Q-04 | ~~Which chat model is used by default.~~ **Answered 2026-12-09:** `openai:gpt-6.2-sol` in `.env` (OpenAI's balanced model, positioned for agents; $2/$10 per 1M tokens). The code default stays `anthropic:claude-sonnet-5-5`. | 6 | — |

## Non-goals (MVP)

Everything in draft §10: discount finder, brand/category/rating explorers, ranking engine,
vector search, embeddings, price history, dashboards, Excel/CSV export and Sheets write-back.
Also out of scope: a web UI, multi-user auth and deployment. The agent is a local CLI.
