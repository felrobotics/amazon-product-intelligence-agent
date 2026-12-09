"""CT-03 / CT-04: compare_products winner rules, ties, errors and currency."""

import json
from contextlib import closing
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from product_intel.db import connect
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import Money, Product
from product_intel.tools import product_comparison as pc
from product_intel.tools.currency_converter import ConversionRate


class FixedRate:
    def __init__(self, rate=4000.0, fail=False):
        self.rate, self.fail, self.calls = rate, fail, 0

    def get_rate(self, base, target):
        self.calls += 1
        if self.fail:
            raise ToolError(ErrorCode.EXTERNAL_API_ERROR, "rate service down")
        return ConversionRate(
            base=base,
            target=target,
            rate=self.rate,
            as_of=datetime(2026, 12, 9, tzinfo=UTC),
            provider="test",
        )


@pytest.fixture
def conn(fixture_db):
    with closing(connect(fixture_db)) as c:
        yield c


def compare(conn, a, b, currency=None, rates=None):
    return pc.compare_products(
        pc.CompareInput(product_id_1=a, product_id_2=b, currency=currency), conn=conn, rates=rates
    )


def attrs(result):
    return {a.attribute: a for a in result.attributes}


def test_sony_vs_bose(conn):
    """Sony: $348 (list 399.99), 4.6 ★ 5000, best seller. Bose: $329 (list 379), 4.5 ★ 3200."""
    r = compare(conn, "B0HEAD0001", "B0HEAD0002")
    a = attrs(r)
    assert a["price"].winner == "product_2"
    assert a["price"].difference == "Product 2 is $19.00 (5.5%) cheaper"
    assert a["rating"].winner == "product_1" and a["rating"].display_1 == "4.6 ★ (5,000)"
    assert a["reviews_count"].winner == "product_1"
    assert a["is_best_seller"].winner == "product_1"
    assert a["bought_in_last_month"].winner == "product_1"
    assert a["brand"].winner is None and a["category"].winner is None
    assert r.same_category is True
    assert r.converted_prices is None and r.exchange_rate is None
    assert len(r.attributes) == 11


def test_discount_values(conn):
    a = attrs(compare(conn, "B0HEAD0001", "B0HEAD0002"))
    # Sony (399.99-348)/399.99 = 13.0%; Bose (379-329)/379 = 13.2%
    assert (a["discount_pct"].value_1, a["discount_pct"].value_2) == (13.0, 13.2)
    assert a["discount_pct"].winner == "product_2"


def test_bayesian_rating_shrinks_few_reviews_toward_the_category_mean(conn):
    """JBL 5.0 ★ with 2 reviews vs Sony 4.6 ★ with 5,000 (spec 09 fixture)."""
    from product_intel.scoring import prior_mean_rating

    prior = prior_mean_rating(conn, 1)
    a = attrs(compare(conn, "B0HEAD0003", "B0HEAD0001"))
    assert a["rating"].value_1 == 5.0
    assert a["bayesian_rating"].value_1 == round((2 * 5.0 + 50 * prior) / 52, 2)
    assert a["bayesian_rating"].value_2 == round((5000 * 4.6 + 50 * prior) / 5050, 2)
    assert abs(a["bayesian_rating"].value_1 - prior) < 0.05  # 2 reviews barely move it


def test_missing_values(conn):
    """Soundcore has no price and no discount; the no-rating earbuds have a price."""
    a = attrs(compare(conn, "B0HEAD0004", "B0HEAD0006"))
    assert a["price"].winner is None and a["price"].display_1 == "—"
    assert a["discount_pct"].winner == "product_2"  # the missing discount loses
    b = attrs(compare(conn, "B0HEAD0005", "B0HEAD0006"))
    assert b["rating"].winner is None  # not comparable


def test_ties(conn):
    a = attrs(compare(conn, "B0HEAD0002", "B0HEAD0006"))
    assert a["is_best_seller"].winner == "tie"
    assert a["is_best_seller"].difference is None


def test_tie_threshold():
    assert pc._higher_wins(4.5, 4.505) == "tie"
    assert pc._higher_wins(4.5, 4.52) == "product_2"
    assert pc._lower_wins(10.0, 10.0) == "tie"
    assert pc._higher_wins(None, 3, missing_loses=True) == "product_2"
    assert pc._higher_wins(None, 3) is None


def test_overall_winner_and_tie_margin(conn, monkeypatch):
    # Sony vs Samsonite luggage: far apart in value score
    r = compare(conn, "B0HEAD0001", "B0LUGG0001")
    s1, s2 = r.value_scores
    assert abs(s1 - s2) >= pc.OVERALL_TIE_POINTS
    assert r.overall_winner == ("product_1" if s1 > s2 else "product_2")
    monkeypatch.setattr(pc, "OVERALL_TIE_POINTS", 100)
    assert compare(conn, "B0HEAD0001", "B0LUGG0001").overall_winner == "tie"


def test_different_categories_note(conn):
    r = compare(conn, "B0HEAD0001", "B0LUGG0001")
    assert r.same_category is False
    assert any("different categories" in n for n in r.notes)


def test_missing_product(conn):
    with pytest.raises(ToolError) as exc:
        compare(conn, "B0HEAD0001", "B0NOTHERE1")
    assert exc.value.code == ErrorCode.NOT_FOUND and "B0NOTHERE1" in exc.value.message


def test_same_product_twice_is_rejected():
    with pytest.raises(ValidationError):
        pc.CompareInput(product_id_1="B0HEAD0001", product_id_2="b0head0001")


def test_currency_fills_converted_prices_with_one_rate_call(conn):
    """CT-04."""
    rates = FixedRate(4000.0)
    r = compare(conn, "B0HEAD0001", "B0HEAD0004", currency="COP", rates=rates)
    assert rates.calls == 1
    assert r.converted_prices == {"product_1": Money(amount=1392000.0, currency="COP")}
    assert r.exchange_rate.target == "COP"


def test_currency_failure_still_returns_comparison(conn):
    """CT-04: ok with a note, no converted prices."""
    r = compare(conn, "B0HEAD0001", "B0HEAD0002", currency="EUR", rates=FixedRate(fail=True))
    assert r.converted_prices is None
    assert any("rate service down" in n for n in r.notes)


def test_usd_currency_needs_no_rate(conn):
    rates = FixedRate()
    compare(conn, "B0HEAD0001", "B0HEAD0002", currency="usd", rates=rates)
    assert rates.calls == 0


def test_tool_returns_envelope(fixture_db, monkeypatch):
    monkeypatch.setattr(pc, "connect", lambda: connect(fixture_db))
    out = json.loads(
        pc.compare_products_tool.invoke(
            {"product_id_1": "B0HEAD0001", "product_id_2": "B0XXXXXXX1"}
        )
    )
    assert out == {
        "ok": False,
        "error": {
            "code": "NOT_FOUND",
            "message": "Not in the catalog: B0XXXXXXX1.",
            "hint": "Check the ID, or search for the product by name.",
        },
    }


def test_product_model_round_trip(conn):
    r = compare(conn, "B0HEAD0001", "B0HEAD0002")
    assert Product.model_validate(r.product_1.model_dump()) == r.product_1
