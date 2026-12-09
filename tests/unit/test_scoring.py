"""TC-04: scoring helpers with values worked out by hand."""

import pytest

from product_intel.models import Money, Product
from product_intel.scoring import bayesian_rating, value_score


def product(price=None, rating=None, reviews=0) -> Product:
    return Product(
        product_id="B000000001",
        title="x",
        brand=None,
        category=None,
        price=Money(amount=price) if price is not None else None,
        original_price=None,
        discount_pct=None,
        rating=rating,
        reviews_count=reviews,
        is_best_seller=False,
        bought_in_last_month=0,
        url="u",
        image_url=None,
    )


def test_bayesian_rating_by_hand():
    # (2 * 5.0 + 50 * 4.0) / 52 = 210 / 52 = 4.0385
    assert bayesian_rating(5.0, 2, prior_mean=4.0) == pytest.approx(4.0385, abs=1e-4)
    # (5000 * 4.6 + 50 * 4.0) / 5050 = 23200 / 5050 = 4.5941
    assert bayesian_rating(4.6, 5000, prior_mean=4.0) == pytest.approx(4.5941, abs=1e-4)
    # no reviews -> the prior
    assert bayesian_rating(5.0, 0, prior_mean=4.0) == 4.0
    assert bayesian_rating(None, 10, prior_mean=4.0) is None


def test_few_reviews_do_not_beat_many_reviews():
    assert bayesian_rating(5.0, 2, prior_mean=4.0) < bayesian_rating(4.6, 5000, prior_mean=4.0)


def test_value_score_by_hand():
    # quality 0.5 * (4.0 / 5) = 0.40; price 0.3 * (50 / 100) = 0.15;
    # evidence 0.2 * ln(1+99)/ln(1+99) = 0.20  -> 75.0
    p = product(price=100, rating=4.0, reviews=99)
    assert value_score(p, prior_mean=4.0, price_ref=50, reviews_ref=99) == 75.0


def test_value_score_cheapest_full_price_points_and_no_reviews():
    # quality 0.5 * (4.0 / 5) = 0.40 (0 reviews -> prior); price 0.30; evidence 0 -> 70.0
    p = product(price=50, rating=5.0, reviews=0)
    assert value_score(p, prior_mean=4.0, price_ref=50, reviews_ref=1000) == 70.0


def test_value_score_unknown_price_and_rating():
    # quality 0.5 * (4.0 / 5) = 0.40; unknown price 0.3 * 0.5 = 0.15; evidence 0 -> 55.0
    p = product(price=None, rating=None, reviews=0)
    assert value_score(p, prior_mean=4.0, price_ref=None, reviews_ref=1) == 55.0
