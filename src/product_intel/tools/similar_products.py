"""`find_similar_products` (spec 07 §2): TF-IDF cosine similarity on titles within a category."""

from __future__ import annotations

import sqlite3
import threading
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field
from scipy.sparse import spmatrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from product_intel.db import connect, resolve_category
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import Money, Product, ProductId
from product_intel.scoring import _db_key
from product_intel.tools.base import build_tool
from product_intel.tools.product_search import SearchInput, search_products

POOL_CAP = 50_000
CACHE_SIZE = 8
NEAR_DUPLICATE = 0.95
SMALL_POOL = 50  # below this, min_df=2 would leave almost no vocabulary


class SimilarInput(BaseModel):
    product_id: ProductId = Field(description="ASIN of the reference product.")
    category: str | None = Field(
        None, description="Search in this category. Default: the reference product's category."
    )
    cheaper_only: bool = Field(False, description="Only products cheaper than the reference.")
    limit: int = Field(5, ge=1, le=20, description="Number of similar products (1-20).")


class SimilarProduct(BaseModel):
    product: Product
    similarity: float
    price_difference: Money | None = None


class SimilarProductsResult(BaseModel):
    reference: Product
    similar: list[SimilarProduct]
    pool_size: int
    method: Literal["tfidf_title"] = "tfidf_title"


@dataclass
class _Index:
    ids: list[str]
    brands: list[str | None]
    prices: np.ndarray  # NaN when unknown
    vectorizer: TfidfVectorizer
    matrix: spmatrix


_cache: OrderedDict[tuple[str, int], _Index] = OrderedDict()
_lock = threading.Lock()


def _build_index(conn: sqlite3.Connection, category_id: int) -> _Index:
    rows = conn.execute(
        "SELECT product_id, product_title, product_brand, product_price FROM products "
        "WHERE category_id = ? ORDER BY product_reviews_count DESC, product_id LIMIT ?",
        (category_id, POOL_CAP),
    ).fetchall()
    titles = [r[1] for r in rows]
    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        min_df=1 if len(rows) < SMALL_POOL else 2,
        max_features=50_000,
        sublinear_tf=True,
        dtype=np.float32,
    )
    matrix = vectorizer.fit_transform(titles) if titles else None
    return _Index(
        ids=[r[0] for r in rows],
        brands=[r[2] for r in rows],
        prices=np.array([np.nan if r[3] is None else r[3] for r in rows], dtype=float),
        vectorizer=vectorizer,
        matrix=matrix,
    )


def _index(conn: sqlite3.Connection, category_id: int) -> _Index:
    """Fitted TF-IDF for a category; an LRU of CACHE_SIZE categories per process."""
    key = (_db_key(conn), category_id)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    index = _build_index(conn, category_id)
    with _lock:
        _cache[key] = index
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return index


def find_similar_products(
    params: SimilarInput, *, conn: sqlite3.Connection | None = None
) -> SimilarProductsResult:
    if conn is None:
        with closing(connect()) as own:
            return find_similar_products(params, conn=own)

    found = search_products(SearchInput(product_ids=[params.product_id]), conn=conn)
    if not found.products:
        raise ToolError(
            ErrorCode.NOT_FOUND,
            f"Product {params.product_id} is not in the catalog.",
            hint="Check the ID, or search for the product by name.",
        )
    ref = found.products[0]
    if params.category:
        category_id = resolve_category(conn, params.category).category_id
    elif ref.category:
        category_id = ref.category.category_id
    else:
        raise ToolError(
            ErrorCode.INVALID_INPUT,
            f"Product {ref.product_id} has no category; specify a category.",
        )
    if params.cheaper_only and ref.price is None:
        raise ToolError(
            ErrorCode.INVALID_INPUT,
            f"Product {ref.product_id} has no price, so 'cheaper' cannot be applied.",
            hint="Repeat without cheaper_only.",
        )

    index = _index(conn, category_id)
    if index.matrix is None or not index.ids:
        return SimilarProductsResult(reference=ref, similar=[], pool_size=0)

    scores = linear_kernel(index.vectorizer.transform([ref.title]), index.matrix).ravel()
    keep = np.array([pid != ref.product_id for pid in index.ids])
    if params.cheaper_only:
        keep &= index.prices < ref.price.amount  # NaN compares False: unknown prices drop out
    ref_brand = (ref.brand or "").lower()
    if ref_brand:
        same_brand = np.array([(b or "").lower() == ref_brand for b in index.brands])
        keep &= ~((scores >= NEAR_DUPLICATE) & same_brand)  # other sizes/colours of the item
    candidates = np.flatnonzero(keep & (scores > 0))
    top = candidates[np.argsort(-scores[candidates], kind="stable")][: params.limit]

    ids = [index.ids[i] for i in top]
    products = (
        {p.product_id: p for p in search_products(SearchInput(product_ids=ids), conn=conn).products}
        if ids
        else {}
    )
    similar = []
    for i in top:
        p = products[index.ids[i]]
        diff = None
        if p.price and ref.price:
            diff = Money(amount=round(p.price.amount - ref.price.amount, 2))
        similar.append(
            SimilarProduct(product=p, similarity=round(float(scores[i]), 3), price_difference=diff)
        )
    return SimilarProductsResult(reference=ref, similar=similar, pool_size=int(keep.sum()))


find_similar_products_tool = build_tool(
    "find_similar_products",
    "Finds products similar to a given product (by title wording, within its category), "
    "optionally only cheaper ones. Use it for 'alternatives to', 'something like', or "
    "'cheaper alternatives' requests. Negative price_difference means cheaper.",
    SimilarInput,
    find_similar_products,
    notes=lambda params, result: (
        ["Similarity compares titles only (the catalog has no descriptions)."]
        + ([] if result.similar else ["Nothing similar found; try another category."])
    ),
)
