"""`compare_products` (spec 05 §2). Its ProductComparison is the only input of the PDF (spec 06)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from product_intel.db import connect
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import CurrencyCode, Money, Product, ProductId
from product_intel.scoring import bayesian_rating, prior_mean_rating, value_score
from product_intel.tools.base import build_tool
from product_intel.tools.currency_converter import (
    ZERO_DECIMAL_CURRENCIES,
    ConversionRate,
    RateProvider,
    get_rate_provider,
    round_for,
)
from product_intel.tools.product_search import SearchInput, search_products

Winner = Literal["product_1", "product_2", "tie"]
Value = str | float | int | bool | None

TIE_EPSILON = 0.01
OVERALL_TIE_POINTS = 2.0
NAMES = {"product_1": "Product 1", "product_2": "Product 2"}


class CompareInput(BaseModel):
    product_id_1: ProductId = Field(description="First product ASIN (10 characters).")
    product_id_2: ProductId = Field(
        description="Second product ASIN. Must be different from the first."
    )
    currency: CurrencyCode | None = Field(
        None, description="Also show prices in this ISO 4217 currency, e.g. 'COP'."
    )

    @model_validator(mode="after")
    def _different(self) -> CompareInput:
        if self.product_id_1 == self.product_id_2:
            raise ValueError("product_id_1 and product_id_2 must be different products")
        return self


class AttributeComparison(BaseModel):
    attribute: str
    label: str
    value_1: Value
    value_2: Value
    display_1: str
    display_2: str
    difference: str | None
    winner: Winner | None


class ProductComparison(BaseModel):
    product_1: Product
    product_2: Product
    same_category: bool
    attributes: list[AttributeComparison]
    overall_winner: Winner
    value_scores: tuple[float, float]
    converted_prices: dict[str, Money] | None = None
    exchange_rate: ConversionRate | None = None
    notes: list[str] = []


# --- formatting -------------------------------------------------------------------------------


def fmt_money(amount: float | None, currency: str = "USD") -> str:
    if amount is None:
        return "—"
    if currency == "USD":
        return f"${amount:,.2f}"
    decimals = 0 if currency in ZERO_DECIMAL_CURRENCIES else 2
    return f"{amount:,.{decimals}f} {currency}"


def _fmt_number(value: float | int | None, suffix: str = "", decimals: int = 0) -> str:
    return "—" if value is None else f"{value:,.{decimals}f}{suffix}"


def _fmt_bought(n: int) -> str:
    """Amazon shows "2K+ bought in past month"; 0 means no figure was shown."""
    return f"{n:,}+" if n > 0 else "—"


def _fmt_rating(rating: float | None, reviews: int) -> str:
    return "—" if rating is None else f"{rating:.1f} ★ ({reviews:,})"


# --- winner rules -----------------------------------------------------------------------------


def _higher_wins(a: float | None, b: float | None, *, missing_loses: bool = False) -> Winner | None:
    if a is None or b is None:
        if missing_loses and (a is not None or b is not None):
            return "product_1" if a is not None else "product_2"
        return None
    if abs(a - b) < TIE_EPSILON:
        return "tie"
    return "product_1" if a > b else "product_2"


def _lower_wins(a: float | None, b: float | None) -> Winner | None:
    return _higher_wins(-a if a is not None else None, -b if b is not None else None)


def _difference(
    winner: Winner | None, a: float | None, b: float | None, describe: Callable[[float], str]
) -> str | None:
    if winner in (None, "tie") or a is None or b is None:
        return None
    return f"{NAMES[winner]} {describe(abs(a - b))}"


def _attr(
    attribute: str,
    label: str,
    v1: Value,
    v2: Value,
    d1: str,
    d2: str,
    winner: Winner | None,
    difference: str | None = None,
) -> AttributeComparison:
    return AttributeComparison(
        attribute=attribute,
        label=label,
        value_1=v1,
        value_2=v2,
        display_1=d1,
        display_2=d2,
        difference=difference,
        winner=winner,
    )


def build_attributes(
    p1: Product,
    p2: Product,
    *,
    bayes: tuple[float | None, float | None],
    scores: tuple[float, float],
) -> list[AttributeComparison]:
    a1 = p1.price.amount if p1.price else None
    a2 = p2.price.amount if p2.price else None
    price_winner = _lower_wins(a1, a2)
    price_diff = None
    if price_winner in ("product_1", "product_2") and a1 and a2:
        gap = abs(a1 - a2)
        price_diff = (
            f"{NAMES[price_winner]} is {fmt_money(gap)} ({gap / max(a1, a2) * 100:.1f}%) cheaper"
        )

    o1 = p1.original_price.amount if p1.original_price else None
    o2 = p2.original_price.amount if p2.original_price else None
    disc_winner = _higher_wins(p1.discount_pct, p2.discount_pct, missing_loses=True)
    rating_winner = _higher_wins(p1.rating, p2.rating)
    reviews_winner = _higher_wins(p1.reviews_count, p2.reviews_count)
    bayes_winner = _higher_wins(*bayes)
    score_winner = _higher_wins(*scores)
    bought_winner = _higher_wins(p1.bought_in_last_month, p2.bought_in_last_month)
    best_winner: Winner = (
        "tie"
        if p1.is_best_seller == p2.is_best_seller
        else "product_1"
        if p1.is_best_seller
        else "product_2"
    )
    cat1 = p1.category.category_name if p1.category else None
    cat2 = p2.category.category_name if p2.category else None

    return [
        _attr("price", "Price", a1, a2, fmt_money(a1), fmt_money(a2), price_winner, price_diff),
        _attr("original_price", "List price", o1, o2, fmt_money(o1), fmt_money(o2), None),
        _attr(
            "discount_pct",
            "Discount",
            p1.discount_pct,
            p2.discount_pct,
            _fmt_number(p1.discount_pct, "%", 1),
            _fmt_number(p2.discount_pct, "%", 1),
            disc_winner,
            _difference(
                disc_winner,
                p1.discount_pct,
                p2.discount_pct,
                lambda d: f"has a {d:.1f}-point bigger discount",
            ),
        ),
        _attr(
            "rating",
            "Rating",
            p1.rating,
            p2.rating,
            _fmt_rating(p1.rating, p1.reviews_count),
            _fmt_rating(p2.rating, p2.reviews_count),
            rating_winner,
            _difference(rating_winner, p1.rating, p2.rating, lambda d: f"is rated {d:.1f} higher"),
        ),
        _attr(
            "reviews_count",
            "Reviews",
            p1.reviews_count,
            p2.reviews_count,
            f"{p1.reviews_count:,}",
            f"{p2.reviews_count:,}",
            reviews_winner,
            _difference(
                reviews_winner,
                p1.reviews_count,
                p2.reviews_count,
                lambda d: f"has {d:,.0f} more reviews",
            ),
        ),
        _attr(
            "bayesian_rating",
            "Adjusted rating",
            *(round(b, 2) if b is not None else None for b in bayes),
            *(_fmt_number(b, " ★", 2) for b in bayes),
            bayes_winner,
            _difference(
                bayes_winner, *bayes, lambda d: f"is {d:.2f} higher after weighting by reviews"
            ),
        ),
        _attr(
            "value_score",
            "Value score",
            scores[0],
            scores[1],
            f"{scores[0]:.1f} / 100",
            f"{scores[1]:.1f} / 100",
            score_winner,
            _difference(score_winner, *scores, lambda d: f"scores {d:.1f} points higher"),
        ),
        _attr("brand", "Brand", p1.brand, p2.brand, p1.brand or "—", p2.brand or "—", None),
        _attr("category", "Category", cat1, cat2, cat1 or "—", cat2 or "—", None),
        _attr(
            "is_best_seller",
            "Best seller",
            p1.is_best_seller,
            p2.is_best_seller,
            "Yes" if p1.is_best_seller else "No",
            "Yes" if p2.is_best_seller else "No",
            best_winner,
            f"Only {NAMES[best_winner]} is a best seller" if best_winner != "tie" else None,
        ),
        _attr(
            "bought_in_last_month",
            "Bought last month",
            p1.bought_in_last_month,
            p2.bought_in_last_month,
            _fmt_bought(p1.bought_in_last_month),
            _fmt_bought(p2.bought_in_last_month),
            bought_winner,
            _difference(
                bought_winner,
                p1.bought_in_last_month,
                p2.bought_in_last_month,
                lambda d: f"sold {d:,.0f} more last month",
            ),
        ),
    ]


# --- service ----------------------------------------------------------------------------------


def compare_products(
    params: CompareInput,
    *,
    conn: sqlite3.Connection | None = None,
    rates: RateProvider | None = None,
) -> ProductComparison:
    if conn is None:
        with closing(connect()) as own:
            return compare_products(params, conn=own, rates=rates)

    ids = [params.product_id_1, params.product_id_2]
    found = search_products(SearchInput(product_ids=ids), conn=conn)
    if found.missing_ids:
        raise ToolError(
            ErrorCode.NOT_FOUND,
            f"Not in the catalog: {', '.join(found.missing_ids)}.",
            hint="Check the ID, or search for the product by name.",
        )
    p1, p2 = found.products
    c1 = p1.category.category_id if p1.category else None
    c2 = p2.category.category_id if p2.category else None
    same_category = c1 is not None and c1 == c2
    prior = prior_mean_rating(conn, c1 if same_category else None)

    prices = [p.price.amount for p in (p1, p2) if p.price]
    price_ref = min(prices) if prices else None
    reviews_ref = max(p1.reviews_count, p2.reviews_count, 1)
    scores = (
        value_score(p1, prior_mean=prior, price_ref=price_ref, reviews_ref=reviews_ref),
        value_score(p2, prior_mean=prior, price_ref=price_ref, reviews_ref=reviews_ref),
    )
    bayes = (
        bayesian_rating(p1.rating, p1.reviews_count, prior_mean=prior),
        bayesian_rating(p2.rating, p2.reviews_count, prior_mean=prior),
    )
    if abs(scores[0] - scores[1]) < OVERALL_TIE_POINTS:
        overall: Winner = "tie"
    else:
        overall = "product_1" if scores[0] > scores[1] else "product_2"

    notes = [
        f"Value score = 50% rating adjusted for review count (category mean {prior:.2f} ★), "
        "30% price relative to the cheaper product, 20% number of reviews."
    ]
    if not same_category:
        notes.append("The products are in different categories; the comparison is approximate.")
    if p1.reviews_count == 0 or p2.reviews_count == 0:
        notes.append("A product with 0 reviews has its rating pulled to the category mean.")

    comparison = ProductComparison(
        product_1=p1,
        product_2=p2,
        same_category=same_category,
        attributes=build_attributes(p1, p2, bayes=bayes, scores=scores),
        overall_winner=overall,
        value_scores=scores,
        notes=notes,
    )

    if params.currency and params.currency != "USD":
        try:
            rate = (rates or get_rate_provider()).get_rate("USD", params.currency)
        except ToolError as exc:
            comparison.notes.append(f"Prices are only in USD: {exc.message}")
        else:
            comparison.exchange_rate = rate
            comparison.converted_prices = {
                key: Money(
                    amount=round_for(rate.target, p.price.amount * rate.rate), currency=rate.target
                )
                for key, p in (("product_1", p1), ("product_2", p2))
                if p.price
            }
    return comparison


compare_products_tool = build_tool(
    "compare_products",
    "Compares two catalog products side by side (price, discount, rating, reviews, value score, "
    "best seller, sales) and says which is the better value. Optionally also shows prices in "
    "another currency. Use it whenever the user asks which of two products is better.",
    CompareInput,
    compare_products,
)
