# Spec 09 — Testing & Acceptance

Draft refs: §9 Phase 7. Applies to every phase. Write the tests together with the code, not at
the end.

## 1. Test layout

```text
tests/
├── conftest.py              # fixture DB, settings override, fake models, respx router
├── fixtures/
│   ├── amazon_products.csv  # ~60 hand-picked rows (see §2)
│   ├── amazon_categories.csv
│   ├── sheet_values.json    # raw rows for StaticPairSource
│   └── snapshots/           # .tex and mermaid snapshots
├── unit/                    # pure functions: cleaning, brand, escape, scoring, parse_pairs, fts_query
├── tools/                   # each service and tool against the fixture DB
├── reporting/               # render + compile (latex marker)
├── graph/                   # routing, nodes, end-to-end with fakes
└── live/                    # network marker: real Tavily, exchange rate, Sheets MCP, LLM
```

## 2. Fixture database

- `tests/fixtures/*.csv` use **the same columns as the real source** and are built by the real ingestion code (`product_intel.ingestion`) into a `tmp_path` database, once per session (a session-scoped fixture).
- The data MUST include: ≥ 3 categories (one with an odd name for partial matching, two with similar names for the ambiguous case); a pair of near-identical headphones from different brands; products with `price=0`, `listPrice=0`, `stars=0/reviews=0`, a rating out of range, a duplicate ASIN, an orphan `category_id`, a lowercase ASIN, an empty title; a title with LaTeX special characters and an emoji; a 5.0-rated product with 2 reviews next to a 4.6-rated one with 5,000.
- A `settings` fixture overrides `DATABASE_PATH`, `REPORTS_DIR` (tmp), `CHECKPOINT_DB_PATH` (tmp), and clears the API keys.

## 3. Test doubles

| External | Double |
| -------- | ------ |
| LLM (agent) | `GenericFakeChatModel` / a small scripted `BaseChatModel` subclass that returns preset `AIMessage`s with `tool_calls`, with `bind_tools` returning itself. |
| LLM (narrative) | A fake that returns a fixed `ComparisonNarrative`, or raises to test the fallback. |
| Exchange-rate API | `respx` mock on `open.er-api.com`. |
| Tavily | Monkeypatched client returning canned results. |
| Sheets MCP | `StaticPairSource`, plus unit tests of `call_read_values` against recorded response shapes (from the spec 03 appendix). |
| LaTeX | Real for the `latex` marker. Otherwise `compile_pdf` is monkeypatched to write a dummy PDF. |

No default test run may touch the network. `addopts = "-m 'not network'"` enforces this.

## 4. Commands

| Command | Runs |
| ------- | ---- |
| `just test` | Everything except `network`. Includes `latex` tests, which skip themselves if `latexmk` is missing. |
| `just test -m network` | Live checks. They need real keys and the OAuth token. |
| `just test -k graph` | Filter as usual. |

## 5. Demo scenarios (draft Phase 7)

Run them against the full database with a real model. Record the transcripts in
`docs/demo/` (markdown). Each one passes when its expected behaviour happens.

| # | User input | Expected behaviour |
| - | ---------- | ------------------ |
| 1 | "Find wireless headphones under $100 with at least 4.5 stars" | `search_products` with query, max_price and min_rating; a table of results with IDs. |
| 2 | "Compare B0… and B0…. Which is better value?" | `compare_products`; the answer names the overall winner and quotes the value scores. |
| 3 | "How much is that first one in Colombian pesos?" | Uses the conversation memory to find the product; `convert_currency` to COP, 0 decimals. |
| 4 | "Look up the official specs of <product>" | `web_search`; the answer cites URLs. |
| 5 | "Compare the products in the Google Sheet in COP" | `get_product_comparison_pairs(currency="COP")` → batch; one PDF per valid row; summary table. |
| 6 | Open a PDF from scenario 5 | The layout follows spec 06 §4; the COP prices are shown. |
| 7 | Sheet with an unknown ID and an empty cell | Those rows are reported as FAILED / SKIPPED; the other rows still produce PDFs. |
| 8 | "Recommend 5 laptops under $800" | `recommend_products`; the answer explains the scoring. |
| 9 | "Find cheaper alternatives to B0…" | `find_similar_products(cheaper_only=True)`. |
| 10 | "What's the median price of headphones by brand?" | `analyze_prices(query=…, group_by="brand", statistics=["median",…])`. |
| 11 | "How many products have no price?" | `check_data_quality("missing_price")`. |

## 6. Definition of done (MVP)

- All acceptance criteria of specs 01–08 pass (ENV, DB, GS, TC, CT, PDF, IT, AG).
- `just lint` is clean. `just test` is green.
- Demo scenarios 1–11 are recorded.
- `README.md` covers setup (`just setup`, `just download`, `just db`, Google OAuth), configuration, the tool list, and an example PDF screenshot.

## 7. Implementation notes (2026-12-09)

- **Acceptance matrix.** [`docs/acceptance.md`](../acceptance.md) maps all 45 criteria of specs
  01–08 to their evidence. `tests/test_acceptance_matrix.py` fails if a spec gains a criterion
  that the matrix does not list, or if the matrix names a test that does not exist. GS-01 is
  the only criterion checked only by hand; DB-02 and DB-03 add the full-dataset results recorded
  in spec 02.
- **Fixture data.** `tests/fixtures/amazon_products.csv` has 59 rows: the 19 edge-case rows
  required by §2, plus 40 clean rows in three realistic categories (Laptops, Coffee Makers,
  Backpacks) for recommendations, brand statistics and similarity. Three of the new titles start
  with a stopword ("Mr. Coffee", "The North Face", "Under Armour"), so they get no brand, which
  is a known limit of the first-word heuristic.
- **Settings isolation.** Instead of a `settings` fixture, an autouse fixture in
  `tests/conftest.py` removes every project variable (`GOOGLE_`, `TAVILY_`, `EXCHANGE_RATE_`,
  `DATABASE_PATH`, `LLM_`) for offline tests, because `just` exports `.env` into the test
  process. Tests that need a database or reports folder pass a `tmp_path` explicitly.
- **Sheet values.** The raw sheet rows live inline in each test module instead of a shared
  `sheet_values.json`.
- **Speed checks.** CT-02 and IT-04 need the full database, so they run with the live tests
  (`just test-live`).
- **Demo.** `just demo` (`scripts/run_demo.py`) runs scenarios 1–11 with the real model and
  writes one transcript per scenario plus an index to [`docs/demo/`](../demo/README.md). Each
  scenario has a check that its expected behaviour happened. Notes:
  - Scenarios 2–4 share one conversation, so scenario 3 tests the memory.
  - Scenario 6 checks the PDF from scenario 5 with poppler (`pdfinfo`, `pdftotext`) and saves
    an image of its first page.
  - Scenario 7 gives the sheet rows locally (`StaticPairSource`), so the real sheet keeps only
    valid rows.
  - "Under $100" may reach the tools as `max_price=99.99`; the checks accept both readings.
- **Demo findings.**
  - The real catalog has no "Laptops" category. Laptops are in "Traditional Laptop Computers"
    and "Computers & Tablets", where most products have no reviews. The agent recovers from the
    `NOT_FOUND` hint on its own.
  - Scenario 8 first failed its "explains the scoring" check. The system prompt now asks the
    model to show each pick's score and to state the ranking rule in one sentence.
- **Result.** 325 offline tests pass, `just lint` is clean, and the 11 demo scenarios pass
  (2026-12-09, `openai:gpt-6.2-sol`).
