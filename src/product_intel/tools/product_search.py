"""`search_products` (spec 05 §1): keyword search with filters, or exact lookup by ASIN."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from product_intel.db import PRODUCT_SELECT, connect, fts_query, resolve_category, row_to_product
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import Limit, Product, ProductId
from product_intel.tools.base import build_tool

COUNT_TIMEOUT_S = 1.0
COUNT_CHECK_EVERY = 10_000  # SQLite VM instructions between two timeout checks
BRAND_NOTE = (
    "Brands are inferred from the first word of the title, so brand filters are approximate."
)

SortBy = Literal["relevance", "price_asc", "price_desc", "rating", "reviews", "popularity"]

ORDER_BY: dict[str, str] = {
    "relevance": "bm25(products_fts), p.product_reviews_count DESC",
    "price_asc": "p.product_price ASC, p.product_reviews_count DESC",
    "price_desc": "p.product_price DESC, p.product_reviews_count DESC",
    "rating": "p.product_rating DESC NULLS LAST, p.product_reviews_count DESC",
    "reviews": "p.product_reviews_count DESC, p.product_rating DESC NULLS LAST",
    "popularity": "p.bought_in_last_month DESC, p.product_reviews_count DESC",
}


class SearchInput(BaseModel):
    query: str | None = Field(None, description="Keywords matched against product titles.")
    product_ids: list[ProductId] | None = Field(
        None,
        min_length=1,
        max_length=20,
        description="Exact lookup by Amazon ASIN (10 characters). When set, other filters are "
        "ignored.",
    )
    category: str | None = Field(
        None, description="Category name, case-insensitive; a partial name is allowed."
    )
    brand: str | None = Field(
        None,
        description="Brand name, case-insensitive. Brands are inferred from titles, so this is "
        "approximate.",
    )
    min_price: float | None = Field(None, ge=0, description="Minimum price in USD.")
    max_price: float | None = Field(None, ge=0, description="Maximum price in USD.")
    min_rating: float | None = Field(None, ge=0, le=5, description="Minimum average rating, 0-5.")
    min_reviews: int | None = Field(None, ge=0, description="Minimum number of reviews.")
    best_sellers_only: bool = Field(False, description="Only Amazon best sellers.")
    sort_by: SortBy = Field(
        "relevance",
        description="relevance (needs query), price_asc, price_desc, rating, reviews, or "
        "popularity (most bought last month).",
    )
    limit: Limit = Field(10, description="Maximum number of products to return (1-50).")

    @model_validator(mode="after")
    def _check(self) -> SearchInput:
        if not (self.query or self.product_ids or self.category or self.brand):
            raise ValueError("give at least one of query, product_ids, category or brand")
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price must not be greater than max_price")
        return self


class SearchResult(BaseModel):
    products: list[Product]
    total_matches: int | None = None
    missing_ids: list[str] = []
    applied_filters: dict[str, Any]


def _lookup_ids(conn: sqlite3.Connection, ids: list[str]) -> SearchResult:
    unique = list(dict.fromkeys(ids))
    marks = ", ".join("?" * len(unique))
    rows = conn.execute(f"{PRODUCT_SELECT} WHERE p.product_id IN ({marks})", unique).fetchall()
    found = {r["product_id"]: row_to_product(r) for r in rows}
    return SearchResult(
        products=[found[i] for i in unique if i in found],
        total_matches=len(found),
        missing_ids=[i for i in unique if i not in found],
        applied_filters={"product_ids": unique},
    )


def _count(conn: sqlite3.Connection, sql: str, args: list[Any]) -> int | None:
    """COUNT(*) for the same filters, or None if it takes longer than COUNT_TIMEOUT_S."""
    deadline = time.monotonic() + COUNT_TIMEOUT_S
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), COUNT_CHECK_EVERY)
    try:
        return conn.execute(sql, args).fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc):
            return None
        raise
    finally:
        conn.set_progress_handler(None, 0)


def search_products(params: SearchInput, *, conn: sqlite3.Connection | None = None) -> SearchResult:
    if conn is None:
        with closing(connect()) as own:
            return search_products(params, conn=own)

    if params.product_ids:
        return _lookup_ids(conn, params.product_ids)

    joins, where, args = "", [], []
    applied: dict[str, Any] = {}
    if params.query:
        match = fts_query(params.query)
        if not match:
            raise ToolError(
                ErrorCode.INVALID_INPUT,
                f"The query {params.query!r} has no searchable words.",
                hint="Use plain words, e.g. 'wireless headphones'.",
            )
        joins = " JOIN products_fts ON products_fts.rowid = p.rowid"
        where.append("products_fts MATCH ?")
        args.append(match)
        applied["query"] = params.query
    if params.category:
        category = resolve_category(conn, params.category)
        where.append("p.category_id = ?")
        args.append(category.category_id)
        applied["category"] = category.category_name
    if params.brand:
        where.append("p.product_brand = ? COLLATE NOCASE")
        args.append(params.brand.strip())
        applied["brand"] = params.brand.strip()
    for field, sql in (
        ("min_price", "p.product_price >= ?"),
        ("max_price", "p.product_price <= ?"),
        ("min_rating", "p.product_rating >= ?"),
        ("min_reviews", "p.product_reviews_count >= ?"),
    ):
        value = getattr(params, field)
        if value is not None:
            where.append(sql)
            args.append(value)
            applied[field] = value
    if params.best_sellers_only:
        where.append("p.is_best_seller = 1")
        applied["best_sellers_only"] = True

    sort = params.sort_by
    if sort == "relevance" and not params.query:
        sort = "reviews"
    if sort in ("price_asc", "price_desc"):
        where.append("p.product_price IS NOT NULL")
    applied["sort_by"] = sort

    where_sql = " WHERE " + " AND ".join(where) if where else ""
    rows = conn.execute(
        f"{PRODUCT_SELECT}{joins}{where_sql} ORDER BY {ORDER_BY[sort]} LIMIT ?",
        [*args, params.limit],
    ).fetchall()
    total = _count(conn, f"SELECT count(*) FROM products AS p{joins}{where_sql}", args)
    return SearchResult(
        products=[row_to_product(r) for r in rows], total_matches=total, applied_filters=applied
    )


def _notes(params: SearchInput, result: SearchResult) -> list[str]:
    notes = []
    if params.brand:
        notes.append(BRAND_NOTE)
    if result.missing_ids:
        notes.append(f"Not in the catalog: {', '.join(result.missing_ids)}.")
    if not result.products:
        notes.append("No products matched. Try fewer filters or other keywords.")
    return notes


search_products_tool = build_tool(
    "search_products",
    "Searches the local Amazon catalog (~1.4M products, USD prices) by keywords, category, "
    "brand, price, rating and reviews, or looks products up by ASIN. Use it to find products "
    "and to get exact prices and ratings. Never invent product data.",
    SearchInput,
    search_products,
    notes=_notes,
)
