"""Shared ranking helpers (spec 04 §6), so comparison and recommendation rank the same way.

value_score (0-100) =
    50% quality  : Bayesian rating / 5 (few reviews -> pulled toward the category mean)
  + 30% price    : price_ref / price, capped at 1 (the cheapest of the set scores 1)
  + 20% evidence : log(1 + reviews) / log(1 + reviews_ref), capped at 1
"""

from __future__ import annotations

import math
import sqlite3

from product_intel.models import Product

WEIGHT_QUALITY = 0.50
WEIGHT_PRICE = 0.30
WEIGHT_EVIDENCE = 0.20
PRIOR_WEIGHT = 50  # reviews' worth of trust given to the category mean
UNKNOWN_PRICE_COMPONENT = 0.5

_prior_cache: dict[tuple[str, int | None], float] = {}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def bayesian_rating(
    rating: float | None, reviews: int, *, prior_mean: float, prior_weight: int = PRIOR_WEIGHT
) -> float | None:
    """(reviews * rating + prior_weight * prior_mean) / (reviews + prior_weight)."""
    if rating is None:
        return None
    reviews = max(reviews, 0)
    return (reviews * rating + prior_weight * prior_mean) / (reviews + prior_weight)


def value_components(
    p: Product, *, prior_mean: float, price_ref: float | None, reviews_ref: int
) -> dict[str, float]:
    """The three weighted parts of value_score, in points (they add up to the score)."""
    bayes = bayesian_rating(p.rating, p.reviews_count, prior_mean=prior_mean)
    quality = (bayes if bayes is not None else prior_mean) / 5
    if p.price is None or not price_ref:
        price_component = UNKNOWN_PRICE_COMPONENT
    else:
        price_component = _clamp(price_ref / p.price.amount)
    evidence = _clamp(math.log1p(p.reviews_count) / math.log1p(max(reviews_ref, 1)))
    return {
        "rating": WEIGHT_QUALITY * quality * 100,
        "price": WEIGHT_PRICE * price_component * 100,
        "reviews": WEIGHT_EVIDENCE * evidence * 100,
    }


def value_score(
    p: Product, *, prior_mean: float, price_ref: float | None, reviews_ref: int
) -> float:
    """0..100, rounded to 1 dp. An unknown rating counts as the prior (as if it had 0 reviews)."""
    parts = value_components(p, prior_mean=prior_mean, price_ref=price_ref, reviews_ref=reviews_ref)
    return round(sum(parts.values()), 1)


def _db_key(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA database_list").fetchone()
    return row[2] or ":memory:"


def prior_mean_rating(conn: sqlite3.Connection, category_id: int | None = None) -> float:
    """Mean rating of a category (or of all products), cached per process and database."""
    key = (_db_key(conn), category_id)
    if key not in _prior_cache:
        if category_id is None:
            row = conn.execute("SELECT avg(product_rating) FROM products").fetchone()
        else:
            row = conn.execute(
                "SELECT avg(product_rating) FROM products WHERE category_id = ?", (category_id,)
            ).fetchone()
        _prior_cache[key] = round(row[0], 4) if row[0] is not None else 4.0
    return _prior_cache[key]
