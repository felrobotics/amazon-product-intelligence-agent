# Spec 04 — Shared Tool Conventions & Domain Models

Draft refs: §4 (cross-cutting). Every tool in specs 05–07 follows this spec.

## 1. Two layers per tool

Each `tools/<name>.py` module has:

1. A **pure service function** with typed Pydantic input and output:
   `def compare_products(params: CompareInput, *, conn: sqlite3.Connection | None = None, rates: RateProvider | None = None) -> ProductComparison`.
   It raises `ToolError` on failure and has no LangChain imports. Tests and graph nodes (spec 08)
   call it directly.
2. A thin **LangChain tool** (`@tool(name, args_schema=<Input>)`). It calls the service function,
   turns the result into the LLM-facing envelope (§3), and never raises.

`tools/__init__.py` exposes:

```python
LLM_TOOLS: list[BaseTool]  # everything bound to the agent model, in this order:
# search_products, compare_products, convert_currency, web_search,
# recommend_products, find_similar_products, analyze_prices, check_data_quality,
# generate_comparison_pdf, get_product_comparison_pairs
```

## 2. Input schemas

- Every input is a Pydantic v2 `BaseModel`, and every field has a `Field(description=...)`. The LLM reads these descriptions, so write them for the LLM.
- Use `ge`, `le`, `min_length` and `Literal` so the schema enforces constraints the LLM can see.
- Shared constrained types (`models.py`):

```python
ProductId = Annotated[str, AfterValidator(normalise_product_id)]  # strip, upper, ^[A-Z0-9]{10}$
CurrencyCode = Annotated[str, AfterValidator(normalise_currency)]  # strip, upper, ^[A-Z]{3}$
Limit = Annotated[int, Field(ge=1, le=50)]
```

- Category inputs are **names**, not IDs. They are resolved with `resolve_category(conn, name) -> Category`:
  case-insensitive exact match first, then the single `LIKE %name%` match. If several match →
  `AMBIGUOUS_CATEGORY`, listing up to 10 candidates. If none match → `NOT_FOUND`, listing the 5
  closest names (`difflib.get_close_matches`).

## 3. Result envelope (what the LLM sees)

Tools return a JSON string:

```json
{"ok": true,  "data": { ... }, "notes": ["optional caveats, e.g. brand is inferred from title"]}
{"ok": false, "error": {"code": "NOT_FOUND", "message": "Product B0XXXXXXX1 is not in the catalog.", "hint": "Check the ID or search by name."}}
```

- `data` is `model_dump(mode="json", exclude_none=True)` of the output model.
- Lists are capped by `limit`. A tool response SHOULD stay under ~8 KB. Long text fields (titles) are cut to 200 characters in tool output only, never in the database or the PDF.
- Prices in output always carry a currency: `{"amount": 19.99, "currency": "USD"}` (the `Money` model).

## 4. Errors (`errors.py`)

```python
class ErrorCode(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS_CATEGORY = "AMBIGUOUS_CATEGORY"
    DB_UNAVAILABLE = "DB_UNAVAILABLE"
    CONFIG_MISSING = "CONFIG_MISSING"
    EXTERNAL_API_ERROR = "EXTERNAL_API_ERROR"  # currency, web search
    MCP_ERROR = "MCP_ERROR"
    SHEET_FORMAT = "SHEET_FORMAT"
    LATEX_ERROR = "LATEX_ERROR"
    INTERNAL = "INTERNAL"


class ToolError(Exception):
    def __init__(self, code: ErrorCode, message: str, hint: str | None = None): ...
```

The tool wrapper catches `ToolError` → error envelope. It catches `pydantic.ValidationError` →
`INVALID_INPUT` with the field errors. Any other exception → `INTERNAL`, with the traceback
logged but **not** sent to the LLM.

## 5. Shared domain models (`models.py`)

```python
class Money(BaseModel):
    amount: float
    currency: CurrencyCode = "USD"


class Category(BaseModel):
    category_id: int
    category_name: str


class Product(BaseModel):
    product_id: ProductId
    title: str
    brand: str | None  # inferred from title (spec 02 §4.1)
    category: Category | None
    price: Money | None
    original_price: Money | None
    discount_pct: float | None  # computed: round((orig-price)/orig*100, 1) when orig > price
    rating: float | None
    reviews_count: int
    is_best_seller: bool
    bought_in_last_month: int
    url: str
    image_url: str | None
```

The other models (`ProductComparison`, `ConversionResult`, …) are defined in the spec of the
tool that owns them.

## 6. Shared scoring helpers (`scoring.py`)

Used by comparison (spec 05) and recommendation (spec 07), so both rank products the same way.

```python
def bayesian_rating(rating: float | None, reviews: int, *, prior_mean: float, prior_weight: int = 50) -> float | None
    # (reviews * rating + prior_weight * prior_mean) / (reviews + prior_weight); None if rating is None

def value_score(p: Product, *, prior_mean: float, price_ref: float, reviews_ref: int) -> float  # 0..100
    #   0.50 * (bayesian_rating / 5)
    # + 0.30 * price_component     where price_component = clamp(price_ref / price, 0, 1)  (cheaper relative to ref → 1); 0.5 if price unknown
    # + 0.20 * log1p(reviews) / log1p(reviews_ref)   clamped to 0..1
    # × 100, rounded to 1 dp
```

`prior_mean` is the mean rating of the category (or of all products if there is no category),
cached per process. The weights are module constants. They are explained to the user in
reports, so keep them simple and documented.

## 7. Logging

Use the standard `logging` module, logger name `product_intel.<module>`. Each tool logs one
INFO line per call (tool name, short arguments, duration in ms, ok or error code). Never log
API keys or OAuth tokens.

## Acceptance criteria

- **TC-01** Every tool in `LLM_TOOLS` has an args schema where every field has a description.
- **TC-02** One parametrised test calls each tool with invalid input and gets `ok: false, code: INVALID_INPUT`. Nothing is raised.
- **TC-03** `resolve_category` has tests for the exact, partial, ambiguous and missing cases.
- **TC-04** `bayesian_rating` and `value_score` have unit tests with values worked out by hand.
