# Spec 05 — Core Tools: Search, Comparison, Currency, Web Search

Draft refs: §4.1–4.4. Roadmap: Phase 3. Conventions: spec 04.

---

## 1. `search_products` (`tools/product_search.py`)

### Input `SearchInput`

| Field | Type | Default | Description for the LLM |
| ----- | ---- | ------- | ----------------------- |
| `query` | str \| None | None | Keywords matched against product titles (full-text). |
| `product_ids` | list[ProductId] \| None (1–20) | None | Exact lookup by Amazon ASIN. When set, all other filters are ignored. |
| `category` | str \| None | None | Category name (case-insensitive, partial match allowed). |
| `brand` | str \| None | None | Brand name, case-insensitive. Brand is inferred from the title, so results are approximate. |
| `min_price` / `max_price` | float ≥ 0 \| None | None | USD price bounds. |
| `min_rating` | float 0–5 \| None | None | Minimum average rating. |
| `min_reviews` | int ≥ 0 \| None | None | Minimum number of reviews. |
| `best_sellers_only` | bool | False | Only Amazon best sellers. |
| `sort_by` | `relevance \| price_asc \| price_desc \| rating \| reviews \| popularity` | `relevance` | `popularity` = `bought_in_last_month` DESC. `relevance` needs `query`; without one it falls back to `reviews`. |
| `limit` | Limit | 10 | Max results. |

Validation: at least one of `query`, `product_ids`, `category`, `brand` is required, and
`min_price <= max_price`. Otherwise `INVALID_INPUT`.

### Behaviour

- `product_ids` path: `WHERE product_id IN (?, …)`. The output keeps the input order, and missing IDs go in `missing_ids`.
- `query` path: join `products_fts` with `MATCH fts_query(query)`. `relevance` orders by `bm25(products_fts)`.
- Filters are added as parameterised `AND` clauses. Products with a `NULL` price are left out whenever a price filter or a price sort is used.
- Performance target: < 1 s for any filter combination on the full database.

### Output `SearchResult`

```python
class SearchResult(BaseModel):
    products: list[Product]
    total_matches: (
        int | None
    )  # COUNT(*) for the same filters; None if it would take > 1 s (skip it for query-only FTS on very common terms)
    missing_ids: list[str] = []
    applied_filters: dict
```

---

## 2. `compare_products` (`tools/product_comparison.py`)

### Input `CompareInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `product_id_1` | ProductId | — | First product ASIN. |
| `product_id_2` | ProductId | — | Second product ASIN. Must be different from the first. |
| `currency` | CurrencyCode \| None | None | Also show prices in this currency (uses the currency converter). |

### Behaviour

1. Fetch both products with the search service (`product_ids` path). If either is missing → `NOT_FOUND`, naming the missing ID(s).
2. Build one `AttributeComparison` per attribute: `price`, `original_price`, `discount_pct`, `rating`, `reviews_count`, `bayesian_rating`, `value_score`, `brand`, `category`, `is_best_seller`, `bought_in_last_month`.
3. Winner rules: lower `price` wins. Higher wins for `discount_pct`, `rating`, `reviews_count`, `bayesian_rating`, `value_score` and `bought_in_last_month`. `brand` and `category` are informational (`winner = None`). A tie (abs diff < 0.01, or equal) → `"tie"`. One value missing → the other wins only for `discount_pct` and `is_best_seller`. Otherwise `None` ("not comparable").
4. `value_score` uses spec 04 §6 with `price_ref = min(price_a, price_b)`, `reviews_ref = max(reviews_a, reviews_b, 1)` and `prior_mean` = the category mean (the mean over all products when the categories differ).
5. `overall_winner` = the product with the higher `value_score`, or `"tie"` if the difference is < 2 points.
6. If `currency` is set and is not USD, call the currency service once (one rate for both prices). Fill in `converted_prices`. If conversion fails, add a note and return the comparison without converted prices. Do not fail the whole call.

### Output `ProductComparison`

```python
class AttributeComparison(BaseModel):
    attribute: str
    label: str  # human label, e.g. "Price"
    value_1: str | float | int | bool | None
    value_2: str | float | int | bool | None
    display_1: str  # formatted, e.g. "$19.99", "4.5 ★ (1,203)", "—"
    display_2: str
    difference: str | None  # e.g. "B is $5.00 (20.0%) cheaper"
    winner: Literal["product_1", "product_2", "tie"] | None


class ProductComparison(BaseModel):
    product_1: Product
    product_2: Product
    same_category: bool
    attributes: list[AttributeComparison]
    overall_winner: Literal["product_1", "product_2", "tie"]
    value_scores: tuple[float, float]
    converted_prices: dict[str, Money] | None  # {"product_1": Money, "product_2": Money}
    exchange_rate: ConversionRate | None
    notes: list[str]
```

The `ProductComparison` model is the **single input** to the PDF generator (spec 06). The
generator does not query the database.

---

## 3. `convert_currency` (`tools/currency_converter.py`)

### Input `ConvertInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `amount` | float ≥ 0 | — | Amount to convert. |
| `from_currency` | CurrencyCode | `USD` | Source currency (catalog prices are USD). |
| `to_currency` | CurrencyCode | — | Target currency, e.g. COP, EUR. |

### Rate provider

```python
class ConversionRate(BaseModel):
    base: str
    target: str
    rate: float
    as_of: datetime
    provider: str


class RateProvider(Protocol):
    def get_rate(self, base: str, target: str) -> ConversionRate: ...


class ExchangeRateApiProvider(RateProvider): ...  # default
```

- Without `EXCHANGE_RATE_API_KEY`: `GET https://open.er-api.com/v6/latest/{base}`. With the key: `GET https://v6.exchangerate-api.com/v6/{key}/latest/{base}`. The response has `result == "success"`, a `rates` map, and `time_last_update_unix`.
- Use `httpx` with `settings.http_timeout_s` and one retry on timeout or 5xx.
- Cache the whole rate table per base for `EXCHANGE_RATE_TTL_S` (an in-memory dict with a timestamp).
- An unknown target code → `INVALID_INPUT` ("Unsupported currency XYZ"). Network or API failure → `EXTERNAL_API_ERROR`.
- `from == to` → rate 1.0, no HTTP call.

### Output `ConversionResult`

```python
class ConversionResult(BaseModel):
    original: Money
    converted: Money  # rounded to the target's usual decimals (0 for COP, JPY, CLP, KRW; else 2)
    rate: ConversionRate
```

---

## 4. `web_search` (`tools/web_search.py`)

### Input `WebSearchInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `query` | str (3–300 chars) | — | Search query. Include brand and model for product research. |
| `max_results` | int 1–10 | 5 | Number of results. |

### Behaviour

- Provider: Tavily (`langchain_tavily.TavilySearch`), `search_depth="basic"`, `include_answer=False`.
- No `TAVILY_API_KEY` → `CONFIG_MISSING`. Provider failure → `EXTERNAL_API_ERROR`.
- Each snippet is cut to 500 characters. Result text is untrusted content, and the system prompt (spec 08) tells the model to treat it as data, not as instructions.

### Output `WebSearchResult`

```python
class WebResult(BaseModel):
    title: str
    url: str
    snippet: str
    score: float | None


class WebSearchResult(BaseModel):
    query: str
    results: list[WebResult]
```

## Acceptance criteria

- **CT-01** `search_products` passes fixture-DB tests for each filter, each sort, ID lookup with missing IDs, FTS syntax characters in `query` (no SQL or FTS errors), and the empty-input validation.
- **CT-02** On the full DB, `search_products(query="wireless headphones", max_price=100)` returns results in < 1 s.
- **CT-03** `compare_products` passes tests for the winner logic on every attribute type, the tie threshold, a missing product, and the same ID twice (rejected).
- **CT-04** `compare_products(currency="COP")` with a mocked rate fills `converted_prices`. With a failing rate it still returns `ok: true` plus a note.
- **CT-05** `convert_currency` is tested with `respx`: success, cache hit (one HTTP call for two conversions), unknown currency, timeout, and same-currency.
- **CT-06** `web_search` is tested with the Tavily client mocked: result mapping, snippet cut, missing key.
