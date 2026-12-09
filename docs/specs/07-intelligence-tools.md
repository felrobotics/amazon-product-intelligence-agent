# Spec 07 — Intelligence Tools: Recommendation, Similarity, Price, Data Quality

Draft refs: §4.5–4.8. Roadmap: Phase 5. Conventions: spec 04.

---

## 1. `recommend_products` (`tools/product_recommendation.py`)

### Input `RecommendInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `category` | str \| None | None | Category name. |
| `query` | str \| None | None | Keywords describing the product type, e.g. "noise cancelling headphones". |
| `max_price` | float > 0 \| None | None | USD budget. |
| `min_rating` | float 0–5 | 4.0 | Minimum rating. |
| `min_reviews` | int ≥ 0 | 20 | Minimum reviews, so a 5.0 rating from 1 review does not rank first. |
| `preferred_brand` | str \| None | None | Boosts this brand. It is not a hard filter. |
| `required_features` | list[str] (≤ 5) | [] | Words that MUST appear in the title (each one an FTS term, combined with AND). |
| `limit` | int 1–20 | 5 | Number of recommendations. |

At least one of `category` or `query` is required.

### Algorithm (transparent, draft §4.5)

1. **Filter in SQL:** category, FTS on `query` + `required_features`, `price IS NOT NULL AND price <= max_price`, rating and review minimums. Take the top 2,000 candidates by `product_reviews_count` as the pool.
2. **Score in Python** with `value_score` (spec 04 §6). Use `price_ref` = the pool's median price, `reviews_ref` = the pool's 95th-percentile review count, and `prior_mean` = the pool's mean rating.
3. **Boosts:** `+5` if the brand equals `preferred_brand` (case-insensitive), `+2` for a best seller. Cap the score at 100.
4. Sort by score descending and return the top `limit`. Each result includes the `score_breakdown` (rating, price and reviews components plus boosts), so the LLM can explain why it was picked.

### Output

```python
class Recommendation(BaseModel):
    product: Product
    score: float
    score_breakdown: dict[str, float]
    rank: int


class RecommendationResult(BaseModel):
    recommendations: list[Recommendation]
    candidates_considered: int
    criteria: dict
```

An empty result is `ok: true` with an empty list and a note that suggests relaxing the filters.

---

## 2. `find_similar_products` (`tools/similar_products.py`)

### Input `SimilarInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `product_id` | ProductId | — | Reference product. |
| `category` | str \| None | None | Search in this category. Default: the reference product's category. |
| `cheaper_only` | bool | False | Only products cheaper than the reference. |
| `limit` | int 1–20 | 5 | Number of results. |

### Algorithm

The source has no descriptions (D-02), so similarity uses **titles only**.

1. Load the reference product. Missing → `NOT_FOUND`.
2. Candidate pool: products in the target category, excluding the reference, with `cheaper_only` applied. Cap the pool at 50,000 rows (largest `reviews_count` first) so the run stays under ~3 s.
3. Fit a `TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=2, max_features=50_000, sublinear_tf=True)` on the pool titles plus the reference title.
4. Compute cosine similarity of the reference against the pool (`linear_kernel` on the L2-normalised TF-IDF).
5. Drop near-duplicates: similarity ≥ 0.95 and same brand (usually other sizes or colours of the same item).
6. Return the top `limit`, each with its `similarity` (0–1, 3 dp) and its `price_difference` from the reference.

Cache the fitted vectoriser and matrix per `(category_id, cheaper_only=False)` in an LRU of
size 8. With `cheaper_only`, filter the cached results rather than refitting.

If the reference has no category and none is given → `INVALID_INPUT` ("specify a category").

### Output

```python
class SimilarProduct(BaseModel):
    product: Product
    similarity: float
    price_difference: Money | None


class SimilarProductsResult(BaseModel):
    reference: Product
    similar: list[SimilarProduct]
    pool_size: int
    method: Literal["tfidf_title"]
```

---

## 3. `analyze_prices` (`tools/price_intelligence.py`)

### Input `PriceAnalysisInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `category` | str \| None | None | Limit to a category. |
| `brand` | str \| None | None | Limit to a brand (inferred). |
| `query` | str \| None | None | Limit to titles matching these keywords, e.g. "wireless headphones". |
| `group_by` | `none \| category \| brand` | `none` | Group the statistics. |
| `statistics` | list[`count \| mean \| median \| min \| max \| std \| p25 \| p75`] | all | Which statistics to return. |
| `min_group_size` | int ≥ 1 | 10 | Leave out groups smaller than this. |
| `top_n` | int 1–50 | 15 | Max groups returned, ordered by `count` descending. |

Rules:

- Only rows with `product_price IS NOT NULL` are used. The output reports `excluded_null_prices`.
- `group_by=brand` without a `category`, `brand` or `query` filter → `INVALID_INPUT` ("narrow down with a category or query"). Otherwise the output is huge and meaningless.
- `count/mean/min/max` come from SQL aggregation. `median/std/p25/p75` come from pandas on the filtered prices, loaded with one query of `group_key, price`. If more than 2,000,000 rows would be loaded, use a fixed-seed sample of 500,000 and set `sampled: true`.

### Output

```python
class PriceStats(BaseModel):
    group: str | None
    count: int
    mean: float | None
    median: float | None
    min: float | None
    max: float | None
    std: float | None
    p25: float | None
    p75: float | None


class PriceAnalysisResult(BaseModel):
    currency: Literal["USD"]
    filters: dict
    group_by: str
    groups: list[PriceStats]
    excluded_null_prices: int
    sampled: bool
```

All money values are rounded to 2 dp.

---

## 4. `check_data_quality` (`tools/data_quality.py`)

### Input `DataQualityInput`

| Field | Type | Default | Description |
| ----- | ---- | ------- | ----------- |
| `check_type` | see table below | `summary` | Which check to run. |
| `category` | str \| None | None | Limit to a category (not used by `duplicate_ids`). |
| `limit` | int 1–50 | 10 | Max example rows returned. |

| `check_type` | Definition | Source |
| ------------ | ---------- | ------ |
| `summary` | The counts of every check below, plus the total number of products. No examples. | DB + report |
| `missing_price` | `product_price IS NULL` | DB |
| `missing_rating` | `product_rating IS NULL` | DB |
| `zero_reviews` | `product_reviews_count = 0` | DB |
| `invalid_rating` | Ratings nulled at ingestion because they were outside 0–5 | `ingestion_report.json` (count only) |
| `duplicate_ids` | Source rows dropped as duplicate ASINs, with the sample IDs | `ingestion_report.json` (D-11) |
| `missing_category` | `category_id IS NULL` (orphans in the source) | DB |
| `price_above_list` | `product_price > product_original_price` | DB |
| `missing_brand` | `product_brand IS NULL` (heuristic could not infer one) | DB |
| `missing_image` | `product_image_url IS NULL` | DB |

### Output

```python
class QualityCheck(BaseModel):
    check_type: str
    description: str
    affected: int
    total: int
    pct: float
    examples: list[dict]  # product_id, title, and the relevant field(s)


class DataQualityResult(BaseModel):
    checks: list[QualityCheck]
    source: Literal["database", "ingestion_report", "both"]
```

If `ingestion_report.json` is missing, checks that need it return a note instead of failing.

## 5. Implementation notes (2026-12-09)

- `analyze_prices` with `group_by=brand` leaves out products with no inferred brand (38% of the
  catalog). Otherwise they would be the largest group every time. The count is returned as
  `excluded_unknown_brand` and in a note.
- `find_similar_products` fits TF-IDF on the category pool only (not pool + reference), so one
  cached index serves every reference product in the category. The reference title is
  transformed with that index. Pools under 50 titles use `min_df=1`.
- `QualityCheck` has an extra `note` field (missing report, or "whole source file" scope).
- Full-text search has no stemming (`unicode61` tokenizer, spec 02): "speaker" does not match
  "Speakers". A `porter` tokenizer would fix this, at the cost of a database rebuild.
- Measured on the full database: recommend 18 ms, similar 0.26 s cold / 5 ms warm, prices for a
  category 22 ms (1.6 s for the whole catalog), data-quality summary 0.4 s.

## Acceptance criteria

- **IT-01** `recommend_products` on the fixture DB returns a deterministic order, which matches a scoring example worked out by hand in the test.
- **IT-02** A low-review 5.0 product ranks below a 4.6 product with many reviews (the Bayesian prior works).
- **IT-03** `find_similar_products` puts an obvious sibling in the fixture data (same product type, different brand) in the top 3, and excludes the reference itself.
- **IT-04** On the full DB, `find_similar_products` responds in < 3 s cold and < 0.5 s warm for a mid-size category.
- **IT-05** The `analyze_prices` median, p25 and p75 match `pandas` on the fixture data. The `group_by=brand` guard works.
- **IT-06** Each `check_data_quality` type has a fixture test with a known `affected` count.
