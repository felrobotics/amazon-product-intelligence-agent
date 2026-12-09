"""`recommend_products` (spec 07 §1): transparent ranking by value score plus small boosts."""

from __future__ import annotations

import sqlite3
import statistics
from contextlib import closing
from typing import Any

import numpy as np
from pydantic import BaseModel, Field, model_validator

from product_intel.db import PRODUCT_SELECT, connect, fts_query, resolve_category, row_to_product
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import Product
from product_intel.scoring import value_components
from product_intel.tools.base import build_tool
from product_intel.tools.currency_converter import round_for

POOL_SIZE = 2000
BRAND_BOOST = 5.0
BEST_SELLER_BOOST = 2.0


class RecommendInput(BaseModel):
    category: str | None = Field(
        None, description="Category name, case-insensitive; a partial name is allowed."
    )
    query: str | None = Field(
        None, description="Keywords for the product type, e.g. 'noise cancelling headphones'."
    )
    max_price: float | None = Field(None, gt=0, description="Budget: maximum price in USD.")
    min_rating: float = Field(4.0, ge=0, le=5, description="Minimum average rating, 0-5.")
    min_reviews: int = Field(
        20, ge=0, description="Minimum number of reviews, so a 5.0 from 1 review does not win."
    )
    preferred_brand: str | None = Field(
        None, description="Brand to favour (a score boost, not a filter)."
    )
    required_features: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="Words that must all appear in the title, e.g. ['bluetooth', 'waterproof'].",
    )
    limit: int = Field(5, ge=1, le=20, description="Number of recommendations (1-20).")

    @model_validator(mode="after")
    def _check(self) -> RecommendInput:
        if not (self.category or self.query):
            raise ValueError("give a category or a query")
        return self


class Recommendation(BaseModel):
    product: Product
    score: float
    score_breakdown: dict[str, float]
    rank: int


class RecommendationResult(BaseModel):
    recommendations: list[Recommendation]
    candidates_considered: int
    criteria: dict[str, Any]


def recommend_products(
    params: RecommendInput, *, conn: sqlite3.Connection | None = None
) -> RecommendationResult:
    if conn is None:
        with closing(connect()) as own:
            return recommend_products(params, conn=own)

    joins, where, args = "", ["p.product_price IS NOT NULL"], []
    criteria: dict[str, Any] = {
        "min_rating": params.min_rating,
        "min_reviews": params.min_reviews,
    }
    words = " ".join(filter(None, [params.query, *params.required_features]))
    if words:
        match = fts_query(words)
        if not match:
            raise ToolError(ErrorCode.INVALID_INPUT, "The query and features have no words.")
        joins = " JOIN products_fts ON products_fts.rowid = p.rowid"
        where.append("products_fts MATCH ?")
        args.append(match)
        if params.query:
            criteria["query"] = params.query
        if params.required_features:
            criteria["required_features"] = params.required_features
    if params.category:
        category = resolve_category(conn, params.category)
        where.append("p.category_id = ?")
        args.append(category.category_id)
        criteria["category"] = category.category_name
    if params.max_price is not None:
        where.append("p.product_price <= ?")
        args.append(params.max_price)
        criteria["max_price"] = params.max_price
    where += ["p.product_rating >= ?", "p.product_reviews_count >= ?"]
    args += [params.min_rating, params.min_reviews]
    if params.preferred_brand:
        criteria["preferred_brand"] = params.preferred_brand

    rows = conn.execute(
        f"{PRODUCT_SELECT}{joins} WHERE {' AND '.join(where)} "
        "ORDER BY p.product_reviews_count DESC, p.product_id LIMIT ?",
        [*args, POOL_SIZE],
    ).fetchall()
    pool = [row_to_product(r) for r in rows]
    if not pool:
        return RecommendationResult(recommendations=[], candidates_considered=0, criteria=criteria)

    # References come from the pool itself, so scores are relative to these candidates.
    price_ref = statistics.median(p.price.amount for p in pool)
    reviews_ref = max(1, round(float(np.percentile([p.reviews_count for p in pool], 95))))
    prior_mean = statistics.fmean(p.rating for p in pool)
    criteria["reference"] = {
        "median_price": round_for("USD", price_ref),
        "p95_reviews": reviews_ref,
        "mean_rating": round(prior_mean, 3),
    }

    brand = (params.preferred_brand or "").strip().lower()
    scored = []
    for p in pool:
        parts = value_components(
            p, prior_mean=prior_mean, price_ref=price_ref, reviews_ref=reviews_ref
        )
        breakdown = {k: round(v, 1) for k, v in parts.items()}
        if brand and p.brand and p.brand.lower() == brand:
            breakdown["brand_boost"] = BRAND_BOOST
        if p.is_best_seller:
            breakdown["best_seller_boost"] = BEST_SELLER_BOOST
        boosts = breakdown.get("brand_boost", 0) + breakdown.get("best_seller_boost", 0)
        score = round(min(100.0, sum(parts.values()) + boosts), 1)
        scored.append((score, p, breakdown))

    scored.sort(key=lambda t: (-t[0], -t[1].reviews_count, t[1].product_id))
    return RecommendationResult(
        recommendations=[
            Recommendation(product=p, score=score, score_breakdown=breakdown, rank=i)
            for i, (score, p, breakdown) in enumerate(scored[: params.limit], start=1)
        ],
        candidates_considered=len(pool),
        criteria=criteria,
    )


def _notes(params: RecommendInput, result: RecommendationResult) -> list[str]:
    if not result.recommendations:
        return [
            "No product met all the criteria. Relax them: raise max_price, lower min_rating or "
            "min_reviews, or remove required_features."
        ]
    return [
        "Score = rating adjusted for review count (max 50) + price vs. the candidates' median "
        "(max 30) + review volume (max 20), +5 for the preferred brand, +2 for best sellers."
    ]


recommend_products_tool = build_tool(
    "recommend_products",
    "Recommends the best-value products for a need: filters by category or keywords, budget, "
    "rating, reviews and required title words, then ranks with a transparent score (with a "
    "breakdown you can explain). Use it for 'recommend', 'best ... under $X' requests.",
    RecommendInput,
    recommend_products,
    notes=_notes,
)
