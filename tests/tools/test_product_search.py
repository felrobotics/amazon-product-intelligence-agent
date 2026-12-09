"""CT-01 search_products and TC-03 resolve_category, against the fixture database."""

import json
from contextlib import closing

import pytest
from pydantic import ValidationError

from product_intel.db import connect, resolve_category
from product_intel.errors import ErrorCode, ToolError
from product_intel.tools.product_search import SearchInput, search_products, search_products_tool


@pytest.fixture
def conn(fixture_db):
    with closing(connect(fixture_db)) as c:
        yield c


def ids(result):
    return [p.product_id for p in result.products]


def search(conn, **kw):
    return search_products(SearchInput(**kw), conn=conn)


# --- resolve_category (TC-03) ---


def test_category_exact_any_case(conn):
    assert resolve_category(conn, "headphones & EARBUDS").category_id == 1


def test_category_single_partial_match(conn):
    assert resolve_category(conn, "play truck").category_name == "Kids' Play Trucks"


def test_category_ambiguous_lists_candidates(conn):
    with pytest.raises(ToolError) as exc:
        resolve_category(conn, "audio speakers")
    assert exc.value.code == ErrorCode.AMBIGUOUS_CATEGORY
    assert "Car Audio Speakers" in exc.value.message and "Home Audio Speakers" in exc.value.message


def test_category_missing_suggests_close_names(conn):
    with pytest.raises(ToolError) as exc:
        resolve_category(conn, "headphone and earbud")
    assert exc.value.code == ErrorCode.NOT_FOUND
    assert "Headphones & Earbuds" in exc.value.hint


def test_category_like_wildcards_are_literal(conn):
    with pytest.raises(ToolError) as exc:
        resolve_category(conn, "%")
    assert exc.value.code == ErrorCode.NOT_FOUND


# --- search_products (CT-01) ---


def test_lookup_by_ids_keeps_order_and_reports_missing(conn):
    r = search(conn, product_ids=["b0spkr0001", "B0NOTHERE1", "B0HEAD0001"])
    assert ids(r) == ["B0SPKR0001", "B0HEAD0001"]
    assert r.missing_ids == ["B0NOTHERE1"]


def test_lookup_ignores_other_filters(conn):
    r = search(conn, product_ids=["B0HEAD0001"], max_price=1)
    assert ids(r) == ["B0HEAD0001"]


def test_query_relevance(conn):
    r = search(conn, query="noise canceling headphones")
    assert set(ids(r)) == {"B0HEAD0001", "B0HEAD0002"}
    assert r.total_matches == 2


@pytest.mark.parametrize(
    "query", ['"', "headphones OR", "title:*", "NEAR(a b)", "-x ^y", "'; DROP TABLE products;--"]
)
def test_query_with_fts_or_sql_syntax_never_errors(conn, query):
    try:
        search(conn, query=query)
    except ToolError as exc:  # only "no searchable words" is acceptable
        assert exc.code == ErrorCode.INVALID_INPUT


def test_query_without_words_is_invalid(conn):
    with pytest.raises(ToolError) as exc:
        search(conn, query="!!! ***")
    assert exc.value.code == ErrorCode.INVALID_INPUT


def test_category_filter_and_default_sort_by_reviews(conn):
    r = search(conn, category="headphones")
    assert ids(r)[:3] == ["B0HEAD0001", "B0HEAD0002", "B0HEAD0006"]
    assert r.applied_filters["sort_by"] == "reviews"  # relevance needs a query
    assert r.total_matches == 6


def test_brand_filter_is_case_insensitive(conn):
    assert set(ids(search(conn, brand="jbl"))) == {"B0HEAD0003", "B0SPKR0001"}


def test_price_filters_exclude_unknown_prices(conn):
    r = search(conn, category="headphones", min_price=20, max_price=200)
    assert set(ids(r)) == {"B0HEAD0003", "B0HEAD0006"}


@pytest.mark.parametrize(
    ("sort_by", "first"),
    [
        ("price_asc", "B0HEAD0005"),  # 19.99, unknown price B0HEAD0004 left out
        ("price_desc", "B0HEAD0001"),
        ("rating", "B0HEAD0003"),  # 5.0 with 2 reviews
        ("reviews", "B0HEAD0001"),
        ("popularity", "B0HEAD0001"),  # 2000 bought last month
    ],
)
def test_sorts(conn, sort_by, first):
    r = search(conn, category="headphones", sort_by=sort_by)
    assert ids(r)[0] == first
    if sort_by.startswith("price"):
        assert "B0HEAD0004" not in ids(r)


def test_min_rating_reviews_and_best_sellers(conn):
    assert set(ids(search(conn, category="headphones", min_rating=4.6))) == {
        "B0HEAD0001",
        "B0HEAD0003",
        "B0HEAD0006",
    }
    assert ids(search(conn, category="headphones", min_reviews=4000)) == ["B0HEAD0001"]
    assert set(ids(search(conn, brand="jbl", best_sellers_only=True))) == {"B0SPKR0001"}


def test_limit(conn):
    assert len(search(conn, category="headphones", limit=2).products) == 2


@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"min_price": 10},
        {"query": "x", "min_price": 50, "max_price": 10},
        {"query": "x", "limit": 0},
        {"product_ids": ["SHORT"]},
        {"product_ids": []},
    ],
)
def test_invalid_input(kw):
    with pytest.raises(ValidationError):
        SearchInput(**kw)


def test_count_gives_up_after_the_time_limit(conn, monkeypatch):
    from product_intel.tools import product_search

    monkeypatch.setattr(product_search, "COUNT_TIMEOUT_S", -1)
    monkeypatch.setattr(product_search, "COUNT_CHECK_EVERY", 1)
    assert search(conn, query="headphones").total_matches is None


def test_tool_envelope_and_brand_note(fixture_db, monkeypatch):
    monkeypatch.setattr("product_intel.tools.product_search.connect", lambda: connect(fixture_db))
    out = json.loads(search_products_tool.invoke({"brand": "Sony"}))
    assert out["ok"] is True
    assert out["data"]["products"][0]["price"] == {"amount": 348.0, "currency": "USD"}
    assert any("inferred" in n for n in out["notes"])
