"""Build the SQLite database from the raw CSVs (spec 02 §3 and §5)."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from product_intel.ingestion.clean import (
    PRODUCT_COLUMNS,
    clean_categories,
    clean_products,
    to_records,
)

log = logging.getLogger("product_intel.ingestion.load")

PRODUCTS_CSV = "amazon_products.csv"
CATEGORIES_CSV = "amazon_categories.csv"

SCHEMA_SQL = """
CREATE TABLE categories (
    category_id     INTEGER PRIMARY KEY,
    category_name   TEXT    NOT NULL
);

CREATE TABLE products (
    product_id TEXT PRIMARY KEY CHECK (length(product_id) = 10),
    product_title TEXT NOT NULL,
    category_id INTEGER REFERENCES categories(category_id),
    product_price REAL CHECK (product_price IS NULL OR product_price > 0),
    product_original_price REAL
        CHECK (product_original_price IS NULL OR product_original_price > 0),
    product_rating REAL CHECK (product_rating IS NULL OR product_rating BETWEEN 0 AND 5),
    product_reviews_count INTEGER NOT NULL DEFAULT 0 CHECK (product_reviews_count >= 0),
    product_brand TEXT,
    product_url TEXT NOT NULL,
    product_image_url TEXT,
    is_best_seller INTEGER NOT NULL DEFAULT 0 CHECK (is_best_seller IN (0, 1)),
    bought_in_last_month INTEGER NOT NULL DEFAULT 0 CHECK (bought_in_last_month >= 0)
);

CREATE VIRTUAL TABLE products_fts USING fts5(
    product_title,
    product_brand,
    content = 'products',
    content_rowid = 'rowid',
    tokenize = 'unicode61 remove_diacritics 2'
);
"""

# name -> CREATE statement; validate_database checks that every name exists.
SECONDARY_INDEXES: dict[str, str] = {
    "ix_products_category": "CREATE INDEX ix_products_category ON products(category_id)",
    "ix_products_price": "CREATE INDEX ix_products_price ON products(product_price)",
    "ix_products_rating": "CREATE INDEX ix_products_rating ON products(product_rating)",
    "ix_products_brand": "CREATE INDEX ix_products_brand ON products(product_brand COLLATE NOCASE)",
    "ix_products_cat_price": (
        "CREATE INDEX ix_products_cat_price ON products(category_id, product_price)"
    ),
    "ix_products_cat_rating": (
        "CREATE INDEX ix_products_cat_rating "
        "ON products(category_id, product_rating, product_reviews_count)"
    ),
    "ix_categories_name": (
        "CREATE INDEX ix_categories_name ON categories(category_name COLLATE NOCASE)"
    ),
}

INSERT_PRODUCT = (
    f"INSERT INTO products ({', '.join(PRODUCT_COLUMNS)}) "
    f"VALUES ({', '.join('?' * len(PRODUCT_COLUMNS))})"
)

DUPLICATE_SAMPLE_SIZE = 1000


class BuildError(Exception):
    """A precondition failed (missing CSV, database already exists)."""


@dataclass
class BuildResult:
    database: Path
    report: dict[str, Any]


def build_database(
    raw_dir: Path,
    database: Path,
    *,
    force: bool = False,
    chunk_size: int = 100_000,
    limit: int | None = None,
    progress: Callable[[str], None] = log.info,
) -> BuildResult:
    """Build `database` from the CSVs in `raw_dir` through a temp file and an atomic replace."""
    started = time.perf_counter()
    products_csv, categories_csv = raw_dir / PRODUCTS_CSV, raw_dir / CATEGORIES_CSV
    missing = [p.name for p in (products_csv, categories_csv) if not p.is_file()]
    if missing:
        raise BuildError(f"Missing {', '.join(missing)} in {raw_dir}. Run `just download` first.")
    if database.exists() and not force:
        raise BuildError(f"{database} already exists. Use --force to rebuild it.")

    database.parent.mkdir(parents=True, exist_ok=True)
    tmp = database.with_name(database.name + ".tmp")
    for leftover in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm"), Path(f"{tmp}-journal")):
        leftover.unlink(missing_ok=True)

    try:
        with closing(sqlite3.connect(tmp)) as conn:
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA cache_size=-200000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SCHEMA_SQL)

            cat_report, category_ids, cat_rows = _load_categories(conn, categories_csv)
            progress(f"categories: {cat_report['inserted']} inserted")

            prod_report, prod_rows, duplicate_ids = _load_products(
                conn, products_csv, category_ids, chunk_size, limit, progress
            )

            progress("creating indexes and full-text index ...")
            with conn:
                for sql in SECONDARY_INDEXES.values():
                    conn.execute(sql)
                conn.execute("INSERT INTO products_fts(products_fts) VALUES ('rebuild')")
            conn.execute("ANALYZE")

            conn.execute("PRAGMA journal_mode=WAL")
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise RuntimeError(f"integrity_check failed: {result}")
            # Fold the WAL back into the main file so the replace moves a complete database.
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for side in (Path(f"{database}-wal"), Path(f"{database}-shm")):
            side.unlink(missing_ok=True)
        os.replace(tmp, database)
    except BaseException:
        for leftover in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
            leftover.unlink(missing_ok=True)
        raise
    Path(f"{tmp}-wal").unlink(missing_ok=True)
    Path(f"{tmp}-shm").unlink(missing_ok=True)

    report = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source_files": {
            "products": {"path": str(products_csv), "rows": prod_rows},
            "categories": {"path": str(categories_csv), "rows": cat_rows},
        },
        "categories": cat_report,
        "products": prod_report,
        "duplicate_ids_sample": duplicate_ids,
        "duration_s": round(time.perf_counter() - started, 1),
    }
    if limit is not None:
        report["limit"] = limit
    return BuildResult(database=database, report=report)


def _load_categories(conn: sqlite3.Connection, path: Path) -> tuple[dict[str, Any], set[int], int]:
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    cats, stats = clean_categories(raw)
    with conn:
        conn.executemany(
            "INSERT INTO categories (category_id, category_name) VALUES (?, ?)",
            to_records(cats),
        )
    report = {
        "inserted": len(cats),
        "dropped": {"empty_name": stats["empty_name"], "duplicate_id": stats["duplicate_id"]},
    }
    return report, set(cats["category_id"].tolist()), len(raw)


def _load_products(
    conn: sqlite3.Connection,
    path: Path,
    category_ids: set[int],
    chunk_size: int,
    limit: int | None,
    progress: Callable[[str], None],
) -> tuple[dict[str, Any], int, list[str]]:
    totals: Counter = Counter()
    seen: set[str] = set()
    duplicate_ids: list[str] = []
    rows_read = inserted = 0

    reader = pd.read_csv(path, dtype=str, keep_default_na=False, chunksize=chunk_size, nrows=limit)
    for chunk in reader:
        rows_read += len(chunk)
        clean, stats = clean_products(
            chunk,
            category_ids=category_ids,
            seen_ids=seen,
            duplicate_ids=duplicate_ids,
            duplicate_sample_size=DUPLICATE_SAMPLE_SIZE,
        )
        totals.update(stats)
        with conn:
            conn.executemany(INSERT_PRODUCT, to_records(clean))
        inserted += len(clean)
        progress(
            f"products: read {rows_read:,}, inserted {inserted:,}, dropped {rows_read - inserted:,}"
        )

    report = {
        "inserted": inserted,
        "dropped": {k: totals[k] for k in ("invalid_id", "missing_title", "duplicate_id")},
        "nulled": {
            k: totals[k]
            for k in (
                "price_unknown",
                "original_price_unknown",
                "rating_unknown",
                "rating_invalid",
                "orphan_category",
                "brand_unknown",
            )
        },
    }
    return report, rows_read, duplicate_ids
