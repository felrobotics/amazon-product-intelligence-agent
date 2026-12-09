"""Spec 07 acceptance tests IT-01 to IT-06, against the fixture database."""

import json
import shutil
from contextlib import closing

import pandas as pd
import pytest
from pydantic import ValidationError

from product_intel.db import connect
from product_intel.errors import ErrorCode, ToolError
from product_intel.tools import similar_products
from product_intel.tools.data_quality import DataQualityInput, check_data_quality
from product_intel.tools.price_intelligence import PriceAnalysisInput, analyze_prices
from product_intel.tools.product_recommendation import RecommendInput, recommend_products
from product_intel.tools.similar_products import SimilarInput, find_similar_products


@pytest.fixture
def conn(fixture_db):
    with closing(connect(fixture_db)) as c:
        yield c


# --- recommend_products ---


def recommend(conn, **kw):
    return recommend_products(RecommendInput(**kw), conn=conn)


def test_it01_order_matches_hand_worked_scores(conn):
    """Pool: Sony 348/4.6/5000 (best seller), Bose 329/4.5/3200, JBL 29.95/5.0/2,
    Sennheiser 149.95/4.7/1500. median price 239.475, p95 reviews 4730, mean rating 4.7.
    Sennheiser: 47.0 rating + 30 price + 17.3 reviews = 94.3
    Sony:       46.0 + 20.6 + 20.0 + 2 best seller  = 88.7
    Bose:       45.0 + 21.8 + 19.1                  = 85.9
    JBL:        47.1 + 30.0 +  2.6                  = 79.7"""
    r = recommend(conn, category="headphones", min_rating=0, min_reviews=0, limit=10)
    assert [x.product.product_id for x in r.recommendations] == [
        "B0HEAD0006",
        "B0HEAD0001",
        "B0HEAD0002",
        "B0HEAD0003",
    ]
    assert [x.score for x in r.recommendations] == pytest.approx([94.3, 88.7, 85.9, 79.7], abs=0.1)
    assert [x.rank for x in r.recommendations] == [1, 2, 3, 4]
    assert r.candidates_considered == 4  # no price (B0HEAD0004) or no rating (B0HEAD0005) left out
    assert r.criteria["reference"] == {
        "median_price": 239.48,
        "p95_reviews": 4730,
        "mean_rating": 4.7,
    }
    sony = r.recommendations[1]
    assert sony.score_breakdown["best_seller_boost"] == 2.0


def test_it02_few_reviews_rank_below_many_reviews(conn):
    r = recommend(conn, category="headphones", min_rating=0, min_reviews=0, limit=10)
    order = [x.product.product_id for x in r.recommendations]
    assert order.index("B0HEAD0001") < order.index("B0HEAD0003")  # 4.6 x 5000 beats 5.0 x 2


def test_default_min_reviews_drops_tiny_samples(conn):
    r = recommend(conn, category="headphones", min_rating=0)
    assert "B0HEAD0003" not in [x.product.product_id for x in r.recommendations]


def test_preferred_brand_boost_and_budget(conn):
    r = recommend(conn, category="headphones", min_rating=0, preferred_brand="bose", max_price=340)
    ids = [x.product.product_id for x in r.recommendations]
    assert "B0HEAD0001" not in ids  # $348 is over budget
    bose = next(x for x in r.recommendations if x.product.product_id == "B0HEAD0002")
    assert bose.score_breakdown["brand_boost"] == 5.0


def test_required_features_must_all_be_in_the_title(conn):
    r = recommend(conn, query="headphones", required_features=["noise", "black"], min_rating=0)
    assert {x.product.product_id for x in r.recommendations} == {"B0HEAD0001", "B0HEAD0002"}


def test_empty_result_is_ok_with_a_hint(conn, fixture_db, monkeypatch):
    from product_intel.tools import product_recommendation as pr

    r = recommend(conn, category="headphones", max_price=1)
    assert r.recommendations == [] and r.candidates_considered == 0
    monkeypatch.setattr(pr, "connect", lambda: connect(fixture_db))
    out = json.loads(pr.recommend_products_tool.invoke({"category": "headphones", "max_price": 1}))
    assert out["ok"] is True and out["data"]["recommendations"] == []
    assert out["notes"][0].startswith("No product met all the criteria")


def test_recommend_needs_category_or_query():
    with pytest.raises(ValidationError):
        RecommendInput(max_price=100)


# --- find_similar_products ---


def similar(conn, **kw):
    return find_similar_products(SimilarInput(**kw), conn=conn)


def test_it03_sibling_in_top_3_and_reference_excluded(conn):
    r = similar(conn, product_id="B0HEAD0001")
    ids = [x.product.product_id for x in r.similar]
    assert "B0HEAD0002" in ids[:3]  # Bose: same product type, other brand
    assert "B0HEAD0001" not in ids
    assert r.similar == sorted(r.similar, key=lambda x: -x.similarity)
    bose = next(x for x in r.similar if x.product.product_id == "B0HEAD0002")
    assert bose.price_difference.amount == -19.0  # 329 - 348
    assert 0 < bose.similarity <= 1


def test_cheaper_only(conn):
    r = similar(conn, product_id="B0HEAD0002", cheaper_only=True)
    assert all(x.product.price and x.product.price.amount < 329 for x in r.similar)
    assert "B0HEAD0001" not in [x.product.product_id for x in r.similar]  # $348


def test_near_duplicates_of_the_same_brand_are_dropped(conn, monkeypatch):
    monkeypatch.setattr(similar_products, "NEAR_DUPLICATE", 0.0)  # everything counts as a dup
    r = similar(conn, product_id="B0HEAD0003")  # JBL: drops other JBL items only
    assert all((x.product.brand or "").lower() != "jbl" for x in r.similar)


def test_index_is_cached_per_category(conn, monkeypatch):
    similar_products._cache.clear()
    calls = []
    real = similar_products._build_index
    monkeypatch.setattr(
        similar_products, "_build_index", lambda c, cid: calls.append(cid) or real(c, cid)
    )
    similar(conn, product_id="B0HEAD0001")
    similar(conn, product_id="B0HEAD0002", cheaper_only=True)
    assert calls == [1]


def test_similar_errors(conn):
    with pytest.raises(ToolError) as exc:
        similar(conn, product_id="B0NOTHERE1")
    assert exc.value.code == ErrorCode.NOT_FOUND
    with pytest.raises(ToolError) as exc:
        similar(conn, product_id="B0ORPHAN01")  # no category
    assert exc.value.code == ErrorCode.INVALID_INPUT and "category" in exc.value.message
    with pytest.raises(ToolError) as exc:
        similar(conn, product_id="B0HEAD0004", cheaper_only=True)  # no price
    assert exc.value.code == ErrorCode.INVALID_INPUT
    assert similar(conn, product_id="B0ORPHAN01", category="headphones").similar is not None


# --- analyze_prices ---


def prices(conn, **kw):
    return analyze_prices(PriceAnalysisInput(**kw), conn=conn)


def test_it05_statistics_match_pandas(conn):
    r = prices(conn, category="headphones", min_group_size=1)
    (g,) = r.groups
    s = pd.Series([348.0, 329.0, 29.95, 19.99, 149.95])
    assert g.count == 5
    assert g.median == round(s.median(), 2)
    assert g.p25 == round(s.quantile(0.25), 2)
    assert g.p75 == round(s.quantile(0.75), 2)
    assert g.std == round(s.std(), 2)
    assert (g.min, g.max, g.mean) == (19.99, 348.0, round(s.mean(), 2))
    assert r.excluded_null_prices == 1  # B0HEAD0004


def test_it05_group_by_brand_guard(conn):
    with pytest.raises(ToolError) as exc:
        prices(conn, group_by="brand")
    assert exc.value.code == ErrorCode.INVALID_INPUT and "category or query" in exc.value.hint


def test_group_by_brand_leaves_out_unknown_brands(conn):
    r = prices(conn, category="headphones", group_by="brand", min_group_size=1)
    assert {g.group for g in r.groups} == {"Sony", "Bose", "JBL", "Sennheiser"}
    assert r.excluded_unknown_brand == 1  # B0HEAD0005 "Wireless Earbuds ..."


def test_group_by_category_min_size_top_n_and_selected_stats(conn):
    r = prices(conn, group_by="category", min_group_size=2, top_n=2, statistics=["count", "median"])
    # the two 14-product categories; equal counts are ordered by name
    assert [g.group for g in r.groups] == ["Backpacks", "Laptops"]
    assert r.groups[0].mean is None and r.groups[0].median is not None


def test_query_filter(conn):
    (g,) = prices(conn, query="speaker", min_group_size=1).groups
    assert g.count == 3  # JBL Flip, Sonos, "Broken rating speaker"; no stemming: not "Speakers"


# --- check_data_quality (IT-06) ---


@pytest.mark.parametrize(
    ("check", "affected", "example"),
    [
        ("missing_price", 2, "B0HEAD0004"),
        ("missing_rating", 2, "B0SPKR0004"),
        ("zero_reviews", 1, "B0HEAD0005"),
        ("invalid_rating", 1, None),
        ("duplicate_ids", 1, "B0HEAD0001"),
        ("missing_category", 1, "B0ORPHAN01"),
        ("price_above_list", 1, "B0TRUCK001"),
        ("missing_brand", 7, "B0COFF0005"),  # "Mr. Coffee": the first word is a stopword
        ("missing_image", 1, "B0SPKR0003"),
    ],
)
def test_it06_each_check(conn, check, affected, example):
    r = check_data_quality(DataQualityInput(check_type=check), conn=conn)
    (c,) = r.checks
    assert c.affected == affected
    if example:
        assert example in [e["product_id"] for e in c.examples]


def test_summary_has_every_check_and_no_examples(conn):
    r = check_data_quality(DataQualityInput(), conn=conn)
    assert len(r.checks) == 9 and r.source == "both"
    assert all(c.examples == [] for c in r.checks)
    missing_price = next(c for c in r.checks if c.check_type == "missing_price")
    assert (missing_price.total, missing_price.pct) == (55, 3.64)


def test_category_filter(conn):
    (c,) = check_data_quality(
        DataQualityInput(check_type="missing_price", category="headphones"), conn=conn
    ).checks
    assert (c.affected, c.total) == (1, 6)


def test_missing_report_gives_a_note_not_an_error(fixture_db, tmp_path):
    copy = tmp_path / "amazon_products.db"
    shutil.copy(fixture_db, copy)
    with closing(connect(copy)) as c:
        r = check_data_quality(DataQualityInput(check_type="duplicate_ids"), conn=c)
    assert "ingestion_report.json is missing" in r.checks[0].note
    assert r.source == "ingestion_report"


def test_report_is_written_next_to_the_fixture_db(fixture_db):
    report = json.loads((fixture_db.parent / "ingestion_report.json").read_text())
    assert report["products"]["dropped"]["duplicate_id"] == 1


# --- a realistic category (spec 09 demo scenarios 8-10, offline) ---


def test_recommend_laptops_under_a_budget(conn):
    r = recommend(conn, category="laptops", max_price=800, limit=5)
    assert r.candidates_considered == 10  # 14 laptops, 4 above $800
    assert [x.rank for x in r.recommendations] == [1, 2, 3, 4, 5]
    assert all(x.product.price.amount <= 800 for x in r.recommendations)
    scores = [x.score for x in r.recommendations]
    assert scores == sorted(scores, reverse=True)
    # Acer Aspire 5: cheap, with 8.2k reviews
    assert r.recommendations[0].product.product_id == "B0LAPT0009"


def test_similar_laptops_are_the_same_kind_of_machine(conn):
    ids = [x.product.product_id for x in similar(conn, product_id="B0LAPT0003").similar]
    assert ids[:3] == ["B0LAPT0001", "B0LAPT0005", "B0LAPT0009"]  # other 15.6" FHD laptops


def test_cheaper_coffee_makers(conn):
    r = similar(conn, product_id="B0COFF0001", cheaper_only=True)
    assert r.similar[0].product.product_id == "B0COFF0002"  # Keurig K-Mini
    assert all(x.product.price.amount < 89.99 for x in r.similar)


def test_laptop_median_price_by_brand(conn):
    r = prices(conn, category="laptops", group_by="brand", min_group_size=2)
    medians = {g.group: g.median for g in r.groups}
    assert medians == {
        "ASUS": 824.99, "Acer": 564.99, "Apple": 1099.0,
        "Dell": 874.5, "HP": 414.99, "Lenovo": 664.0,
    }  # fmt: skip
    assert r.excluded_unknown_brand == 0
