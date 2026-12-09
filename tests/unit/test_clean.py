"""DB-04: every cleaning rule of spec 02 §4, including the brand heuristic."""

import pandas as pd
import pytest

from product_intel.ingestion.clean import (
    clean_categories,
    clean_products,
    infer_brand,
    to_records,
)

RAW_COLUMNS = [
    "asin",
    "title",
    "imgUrl",
    "productURL",
    "stars",
    "reviews",
    "price",
    "listPrice",
    "category_id",
    "isBestSeller",
    "boughtInLastMonth",
]

GOOD = {
    "asin": "B000000001",
    "title": "Sony Headphones",
    "imgUrl": "https://img/x.jpg",
    "productURL": "https://www.amazon.com/dp/B000000001",
    "stars": "4.5",
    "reviews": "10",
    "price": "19.99",
    "listPrice": "29.99",
    "category_id": "1",
    "isBestSeller": "False",
    "boughtInLastMonth": "100",
}


def clean(*rows: dict, seen: set[str] | None = None, dups: list[str] | None = None):
    df = pd.DataFrame([{**GOOD, **r} for r in rows], columns=RAW_COLUMNS, dtype=str)
    return clean_products(
        df, category_ids={1, 2}, seen_ids=set() if seen is None else seen, duplicate_ids=dups
    )


@pytest.mark.parametrize(
    ("title", "brand"),
    [
        ("Sony WH-1000XM5 Wireless Headphones", "Sony"),
        ("JBL Flip 6 Speaker", "JBL"),
        ("Samsung, Galaxy Buds", "Samsung"),  # trailing comma stripped
        ("Logitech: MX Keys", "Logitech"),
        ("D&D Dice Set", "D&D"),
        ("Fisher-Price Rock-a-Stack", "Fisher-Price"),
        ("StarTech.com USB Cable", "StarTech.com"),
        ("3M Scotch Tape", "3M"),
        ("The Original Slinky", None),  # stopword
        ("Men's Running Shoes", None),  # stopword with apostrophe
        ("Wireless Earbuds Bluetooth", None),  # stopword, any casing
        ("2 Pack Batteries", None),  # number
        ("2PCS Keycaps", None),  # quantity
        ("10-Pack AA Batteries", None),  # quantity
        ("12V Charger", None),  # unit
        ("14K Gold Ring", None),  # quantity/karat
        ("X Box", None),  # too short
        ("Bose", "Bose"),
        ("(Renewed) Apple iPhone", None),  # starts with punctuation
        ("Thisisaveryveryveryverylongbrandname Thing", None),  # longer than 30
        ("", None),
        (None, None),
    ],
)
def test_infer_brand(title, brand):
    assert infer_brand(title) == brand


def test_good_row_maps_every_column():
    out, stats = clean(GOOD)
    row = out.iloc[0].to_dict()
    assert row["product_id"] == "B000000001"
    assert row["product_title"] == "Sony Headphones"
    assert row["category_id"] == 1
    assert row["product_price"] == 19.99
    assert row["product_original_price"] == 29.99
    assert row["product_rating"] == 4.5
    assert row["product_reviews_count"] == 10
    assert row["product_brand"] == "Sony"
    assert row["product_url"] == "https://www.amazon.com/dp/B000000001"
    assert row["product_image_url"] == "https://img/x.jpg"
    assert row["is_best_seller"] == 0
    assert row["bought_in_last_month"] == 100
    assert sum(stats.values()) == 0


def test_product_id_is_stripped_and_uppercased_or_dropped():
    out, stats = clean({"asin": "  b000000002 "}, {"asin": "B00SHORT"}, {"asin": ""})
    assert out["product_id"].tolist() == ["B000000002"]
    assert stats["invalid_id"] == 2


def test_title_whitespace_collapsed_and_empty_titles_dropped():
    out, stats = clean(
        {"asin": "B000000001", "title": "  Sony   Big\tHeadphones "},
        {"asin": "B000000002", "title": "   "},
        {"asin": "B000000003", "title": "NULL"},
    )
    assert out["product_title"].tolist() == ["Sony Big Headphones"]
    assert stats["missing_title"] == 2


def test_duplicates_keep_first_within_and_across_chunks():
    seen: set[str] = set()
    dups: list[str] = []
    out1, s1 = clean({"title": "First"}, {"title": "Second"}, seen=seen, dups=dups)
    out2, s2 = clean({"title": "Third"}, {"asin": "B000000009"}, seen=seen, dups=dups)
    assert out1["product_title"].tolist() == ["First"]
    assert out2["product_id"].tolist() == ["B000000009"]
    assert s1["duplicate_id"] == 1 and s2["duplicate_id"] == 1
    assert dups == ["B000000001", "B000000001"]


def test_orphan_category_becomes_null():
    out, stats = clean({"category_id": "999"}, {"asin": "B000000002", "category_id": ""})
    assert out["category_id"].isna().all()
    assert stats["orphan_category"] == 1  # an empty category is unknown, not an orphan


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("19.999", 20.0), ("0", None), ("0.0", None), ("-3", None), ("abc", None), ("", None)],
)
def test_price_rules(raw, expected):
    out, stats = clean({"price": raw, "listPrice": raw})
    for col in ("product_price", "product_original_price"):
        value = out.iloc[0][col]
        assert pd.isna(value) if expected is None else value == expected, col
    assert stats["price_unknown"] == stats["original_price_unknown"] == (expected is None)


@pytest.mark.parametrize(
    ("stars", "reviews", "rating", "unknown", "invalid"),
    [
        ("0.0", "0", None, 1, 0),  # no rating yet
        ("0.0", "5", 0.0, 0, 0),  # a real zero is kept
        ("5.0", "2", 5.0, 0, 0),
        ("7.5", "12", None, 0, 1),
        ("-1", "3", None, 0, 1),
        ("abc", "3", None, 0, 1),
    ],
)
def test_rating_rules(stars, reviews, rating, unknown, invalid):
    out, stats = clean({"stars": stars, "reviews": reviews})
    value = out.iloc[0]["product_rating"]
    assert pd.isna(value) if rating is None else value == rating
    assert (stats["rating_unknown"], stats["rating_invalid"]) == (unknown, invalid)


@pytest.mark.parametrize(("raw", "expected"), [("12", 12), ("-3", 0), ("x", 0), ("", 0)])
def test_counts_are_non_negative_integers(raw, expected):
    out, _ = clean({"reviews": raw, "boughtInLastMonth": raw})
    assert out.iloc[0]["product_reviews_count"] == expected
    assert out.iloc[0]["bought_in_last_month"] == expected


def test_missing_url_falls_back_to_dp_link_and_empty_image_is_null():
    out, _ = clean({"productURL": "  ", "imgUrl": ""})
    assert out.iloc[0]["product_url"] == "https://www.amazon.com/dp/B000000001"
    assert pd.isna(out.iloc[0]["product_image_url"])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("True", 1), ("true", 1), ("1", 1), ("False", 0), ("yes", 0), ("", 0)],
)
def test_best_seller_flag(raw, expected):
    out, _ = clean({"isBestSeller": raw})
    assert out.iloc[0]["is_best_seller"] == expected


def test_brand_unknown_is_counted():
    _, stats = clean({"title": "Wireless Mouse"})
    assert stats["brand_unknown"] == 1


def test_categories_cleaning():
    raw = pd.DataFrame(
        {"id": ["1", "2", "3", "1"], "category_name": ["  Home   Audio ", "", "Toys", "Dup"]}
    )
    cats, stats = clean_categories(raw)
    assert cats.to_dict("records") == [
        {"category_id": 1, "category_name": "Home Audio"},
        {"category_id": 3, "category_name": "Toys"},
    ]
    assert stats["empty_name"] == 1 and stats["duplicate_id"] == 1


def test_to_records_turns_missing_values_into_none():
    out, _ = clean({"price": "0", "category_id": "999", "imgUrl": ""})
    (record,) = list(to_records(out))
    assert record[2] is None  # category_id
    assert record[3] is None  # product_price
    assert record[9] is None  # product_image_url
