"""Phase 3 against the real database and services. Opt-in: `just test-live`."""

import time

import pytest

from product_intel.config import get_settings
from product_intel.tools.currency_converter import ConvertInput, convert_currency
from product_intel.tools.product_comparison import CompareInput, compare_products
from product_intel.tools.product_search import SearchInput, search_products
from product_intel.tools.web_search import WebSearchInput, web_search

pytestmark = pytest.mark.network


@pytest.fixture(autouse=True)
def needs_database():
    settings = get_settings()
    if not settings.resolve(settings.database_path).is_file():
        pytest.skip("run `just db` first")


def test_ct02_search_is_fast_on_the_full_database():
    started = time.perf_counter()
    result = search_products(SearchInput(query="wireless headphones", max_price=100))
    assert time.perf_counter() - started < 1.0
    assert result.products and all(p.price.amount <= 100 for p in result.products)


def test_real_exchange_rate_usd_to_cop():
    r = convert_currency(ConvertInput(amount=100, to_currency="COP"))
    assert 100_000 < r.converted.amount < 1_000_000  # a sanity band for USD -> COP


def test_compare_demo_pair_in_cop():
    r = compare_products(
        CompareInput(product_id_1="B098FH5P3C", product_id_2="B09CGB6VRR", currency="COP")
    )
    assert r.converted_prices and r.converted_prices["product_1"].currency == "COP"


def test_real_web_search():
    if get_settings().tavily_api_key is None:
        pytest.skip("TAVILY_API_KEY is not set")
    r = web_search(WebSearchInput(query="Sony WH-XB910N specifications", max_results=3))
    assert r.results and all(x.url.startswith("http") for x in r.results)


def test_it04_similar_products_speed_on_the_full_database():
    """Cold < 3 s and warm < 0.5 s in a mid-size category (Headphones & Earbuds, ~9k)."""
    from product_intel.tools import similar_products
    from product_intel.tools.similar_products import SimilarInput, find_similar_products

    similar_products._cache.clear()
    params = SimilarInput(product_id="B09CGB6VRR", cheaper_only=True)
    started = time.perf_counter()
    result = find_similar_products(params)
    cold = time.perf_counter() - started
    started = time.perf_counter()
    find_similar_products(params)
    warm = time.perf_counter() - started
    assert cold < 3.0 and warm < 0.5, (cold, warm)
    assert result.similar and all(x.price_difference.amount < 0 for x in result.similar)
