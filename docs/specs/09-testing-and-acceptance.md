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
