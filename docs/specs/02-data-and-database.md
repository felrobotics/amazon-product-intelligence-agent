# Spec 02 — Dataset & SQLite Database

Draft refs: §2. Roadmap: Phase 1.

## 1. Source files

Downloaded by `just download` (spec 01 §6.1) into `data/raw/`:

| File | Columns (confirmed from the downloaded headers) |
| ---- | ------------------------------------------------------ |
| `amazon_products.csv` (~1.4M rows, 358.5 MB) | `asin, title, imgUrl, productURL, stars, reviews, price, listPrice, category_id, isBestSeller, boughtInLastMonth` |
| `amazon_categories.csv` (~250 rows) | `id, category_name` |

The source has **no brand, no description and no category hierarchy** (see D-02). If
`inspect_dataset.py` finds different columns, update this spec before writing the ingestion code.

### 1.1 Profile of the real data (`just inspect`, 2026-12-09)

1,426,337 products, 248 categories. No duplicate ASINs, no malformed ASINs, no orphan
categories. `price == 0`: 32,772. `listPrice == 0`: 1,080,503. `stars == 0`: 131,023, all of
them with `reviews == 0`. One title is the literal text `NULL` (ASIN `B00758A9CE`).

## 2. `scripts/inspect_dataset.py`

It reads both CSVs (products in chunks of 200,000 rows) and writes `data/dataset_profile.json`
with, for each file:

- `row_count`, and for each column: `dtype`, `null_count`, `distinct_count` (exact for categories, approximate is OK for products), `min`/`max` for numeric columns, and 5 sample values.
- Products only: count of `price == 0`, `listPrice == 0`, `stars == 0`, `stars == 0 AND reviews == 0`, duplicate `asin` count, `category_id` values missing from categories, and `asin` values that do not match `^[A-Z0-9]{10}$`.

It also prints a short readable summary. The script MUST NOT write to the database.

## 3. Schema

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE categories (
    category_id     INTEGER PRIMARY KEY,
    category_name   TEXT    NOT NULL
);

CREATE TABLE products (
    product_id              TEXT    PRIMARY KEY CHECK (length(product_id) = 10),
    product_title           TEXT    NOT NULL,
    category_id             INTEGER REFERENCES categories(category_id),
    product_price           REAL    CHECK (product_price IS NULL OR product_price > 0),
    product_original_price  REAL    CHECK (product_original_price IS NULL OR product_original_price > 0),
    product_rating          REAL    CHECK (product_rating IS NULL OR product_rating BETWEEN 0 AND 5),
    product_reviews_count   INTEGER NOT NULL DEFAULT 0 CHECK (product_reviews_count >= 0),
    product_brand           TEXT,
    product_url             TEXT    NOT NULL,
    product_image_url       TEXT,
    is_best_seller          INTEGER NOT NULL DEFAULT 0 CHECK (is_best_seller IN (0, 1)),
    bought_in_last_month    INTEGER NOT NULL DEFAULT 0 CHECK (bought_in_last_month >= 0)
);
```

`products` MUST stay a normal rowid table (no `WITHOUT ROWID`), because the FTS5
external-content index below joins on the integer `rowid`. `product_id` gets its unique index
automatically from `PRIMARY KEY`.

Full-text index (D-04):

```sql
CREATE VIRTUAL TABLE products_fts USING fts5(
    product_title,
    product_brand,
    content = 'products',
    content_rowid = 'rowid',
    tokenize = 'unicode61 remove_diacritics 2'
);
INSERT INTO products_fts(products_fts) VALUES ('rebuild');
```

`products_fts` is an index, not a domain table. The domain model stays "two tables" as draft
§11.3 asks. The database is read-only after it is built, so no FTS sync triggers are needed.

Secondary indexes (created **after** the bulk load):

```sql
CREATE INDEX ix_products_category        ON products(category_id);
CREATE INDEX ix_products_price           ON products(product_price);
CREATE INDEX ix_products_rating          ON products(product_rating);
CREATE INDEX ix_products_brand           ON products(product_brand COLLATE NOCASE);
CREATE INDEX ix_products_cat_price       ON products(category_id, product_price);
CREATE INDEX ix_products_cat_rating      ON products(category_id, product_rating, product_reviews_count);
CREATE INDEX ix_categories_name          ON categories(category_name COLLATE NOCASE);
```

Run `ANALYZE;` at the end.

## 4. Column mapping and cleaning rules (`ingestion/clean.py`)

Cleaning is done by pure functions on a pandas `DataFrame` chunk, so they can be unit-tested.

| Target column | Source | Rule |
| ------------- | ------ | ---- |
| `product_id` | `asin` | Strip and uppercase. Drop the row if empty or not `^[A-Z0-9]{10}$` (counted as `invalid_id`). |
| `product_title` | `title` | Strip, collapse whitespace. Drop the row if empty or a placeholder (`NULL`, `NaN`, `None`, `N/A`, any case) (`missing_title`). |
| `category_id` | `category_id` | Integer. If it is not in the categories table, set it to `NULL` (`orphan_category`). |
| `product_price` | `price` | Float rounded to 2 dp. `<= 0` or unparseable → `NULL` (`price_unknown`). |
| `product_original_price` | `listPrice` | Same as price. |
| `product_rating` | `stars` | Float. `stars == 0 AND reviews == 0` → `NULL` (`rating_unknown`). Outside `[0, 5]` → `NULL` (`rating_invalid`). |
| `product_reviews_count` | `reviews` | Integer ≥ 0. Invalid → `0`. |
| `product_brand` | derived from `title` | See §4.1. |
| `product_url` | `productURL` | Strip. If empty → `https://www.amazon.com/dp/{product_id}`. |
| `product_image_url` | `imgUrl` | Strip. Empty → `NULL`. |
| `is_best_seller` | `isBestSeller` | `True/true/1` → 1, anything else → 0. |
| `bought_in_last_month` | `boughtInLastMonth` | Integer ≥ 0, invalid → 0. |

**Duplicates:** if an `asin` appears more than once, keep the first row and count the rest as
`duplicate_id`. Store the duplicated IDs (at most the first 1,000) in the ingestion report. Use
a Python `set` of seen IDs across chunks; it fits in memory at this size.

Category names: strip and collapse whitespace. Drop categories with an empty name or a
duplicate id (counted).

### 4.1 Brand heuristic

The source has no brand, so `product_brand` is a **best-effort guess** and the docs and tool
descriptions MUST say so.

```
brand = first token of title (split on whitespace), with trailing punctuation [,:;-|] removed
accept if:  2 <= len(brand) <= 30
       and  brand matches ^[A-Za-z0-9][A-Za-z0-9&'.+\-]*$
       and  brand.lower() not in BRAND_STOPWORDS
       and  not brand.isdigit()
else NULL
```

`BRAND_STOPWORDS` is a module constant that starts with: `the, a, an, new, for, with, and,
pack, set, men's, women's, kids, mens, womens, 1, 2, 3, premium, original, professional,
upgraded, portable, wireless, mini, large, small`. It was extended with the
generic words found among the most common first words of real titles (colours, materials,
audiences, product types…). A token that is a quantity or unit (`2pcs`, `10-pack`, `14k`, `12V`,
`65W`) is also rejected. Keep the casing from the title (`Samsung`, `JBL`). Result on the full
dataset: 541,708 products (38%) have no brand; the top brands are real (`uxcell`, `Disney`,
`LEGO`, `HP`, `3M`…).

## 5. Load procedure (`scripts/create_database.py`, `ingestion/load.py`)

```
create_database.py [--force] [--chunk-size 100000] [--limit N]
```

1. Stop with exit code 1 if a raw CSV is missing (message: run `just download`).
2. If `DATABASE_PATH` exists and `--force` is not given, stop with exit code 1 and a message.
3. Build into `<DATABASE_PATH>.tmp`, deleting any old temp file first.
4. Set pragmas for the bulk load: `journal_mode=OFF`, `synchronous=OFF`, `temp_store=MEMORY`, `cache_size=-200000`. Turn foreign keys **ON**.
5. Create the tables (§3) without the secondary indexes.
6. Load categories (one transaction).
7. Load products with `pd.read_csv(chunksize=…, dtype=str)`, then clean (§4), then `executemany` an `INSERT` with one transaction per chunk. Log progress per chunk (rows read, inserted, dropped).
8. Create the secondary indexes and rebuild FTS, then run `ANALYZE`.
9. Set `journal_mode=WAL`, run `PRAGMA integrity_check` (it must return `ok`), close, then atomically `os.replace` the temp file onto `DATABASE_PATH`.
10. Write `data/ingestion_report.json`:

```json
{
  "created_at": "ISO-8601",
  "source_files": {"products": {"path": "...", "rows": 0}, "categories": {"path": "...", "rows": 0}},
  "categories": {"inserted": 0, "dropped": {"empty_name": 0, "duplicate_id": 0}},
  "products":   {"inserted": 0,
                 "dropped": {"invalid_id": 0, "missing_title": 0, "duplicate_id": 0},
                 "nulled":  {"price_unknown": 0, "original_price_unknown": 0, "rating_unknown": 0,
                             "rating_invalid": 0, "orphan_category": 0, "brand_unknown": 0}},
  "duplicate_ids_sample": [],
  "duration_s": 0.0
}
```

`--limit N` loads only the first N product rows, for quick local runs. Target time for the full
load: **under 5 minutes** on a laptop.

## 6. `scripts/validate_database.py`

It runs every check below, prints a PASS/FAIL table, and exits non-zero if any check fails.

| Check | Pass condition |
| ----- | -------------- |
| integrity | `PRAGMA integrity_check` = `ok` |
| foreign keys | `PRAGMA foreign_key_check` returns no rows |
| row counts | `products` and `categories` counts equal the `inserted` values in `ingestion_report.json` |
| fts sync | `SELECT count(*) FROM products_fts` = products count |
| indexes | every index in §3 exists |
| price sanity | no `product_price <= 0` |
| rating sanity | no rating outside `[0,5]` |
| id format | no `product_id` outside `^[A-Z0-9]{10}$` (checked with a Python function, since SQLite has no regex) |
| smoke query | FTS query `headphones` returns ≥ 1 row in < 500 ms |

## 7. Database access layer (`db.py`)

```python
def connect(path: Path | None = None, *, readonly: bool = True) -> sqlite3.Connection
```

- When `readonly` is set, open with the URI `file:{path}?mode=ro`, so tools can never write.
- Set `row_factory = sqlite3.Row`, `PRAGMA foreign_keys=ON`, and `PRAGMA query_only=ON` when read-only.
- Raise `ToolError(DB_UNAVAILABLE)` (spec 04) if the file is missing, with the hint "run `just db`".
- `row_to_product(row) -> Product` maps a joined `products ⨝ categories` row to the shared model.
- `PRODUCT_SELECT` is the one shared SQL fragment that selects every product column and `category_name` through a `LEFT JOIN categories`.

Every SQL statement MUST use parameters (`?`). FTS `MATCH` input MUST go through
`fts_query(text) -> str`. That function splits the text into words, drops FTS syntax
characters, quotes each word, and joins them with spaces (implicit AND). A user can never send
raw FTS syntax.

Connections are cheap. Each tool call opens its own connection in a `with closing(...)` block.
Do not share a connection across threads.

## Acceptance criteria

- **DB-01** `just inspect` writes `dataset_profile.json`. Its column lists match §1, or the spec is updated.
- **DB-02** `just db` builds the full database in under 5 minutes, and `just db` again without `--force` refuses to overwrite.
- **DB-03** `just validate-db` passes every check in §6.
- **DB-04** The cleaning functions have unit tests for every rule in §4, including the brand heuristic (at least 10 example titles).
- **DB-05** An interrupted build never leaves a half-written `amazon_products.db` (the temp file plus atomic replace guarantee this).
- **DB-06** A connection from `db.connect()` rejects `INSERT`, `UPDATE` and `DELETE`.

## Results on the full dataset (2026-12-09)

- **DB-02** `just db` built 1,426,336 products and 248 categories in 34.8 s (`data/ingestion_report.json`). One product was dropped (its title is the literal `NULL`). `just db` again without `--force` refuses to overwrite.
- **DB-03** `just validate-db`: 9/9 checks passed (integrity, foreign keys, row counts, FTS sync, indexes, price sanity, rating sanity, ID format, smoke query).
