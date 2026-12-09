"""Cleaning rules for the raw CSVs (spec 02 §4). Pure functions on pandas DataFrames."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

import pandas as pd

ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
WHITESPACE_RE = re.compile(r"\s+")
BRAND_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9&'.+\-]*$")
# Quantities and units that start a title ("2pcs", "10-pack", "14k", "12V", "65W"): never a brand.
QUANTITY_RE = re.compile(r"^\d+(-?(pcs?|pack|pk|ct)|k|x|v|w|mm|ft|oz)?$", re.IGNORECASE)
# Placeholder text the source uses for a missing value; such a title counts as empty.
MISSING_TEXT = frozenset({"null", "nan", "none", "n/a"})
BRAND_STRIP = ",:;-|"

# Words that often start a title but are not brands. The first block is the spec list; the
# rest come from the most common first words in data/dataset_profile.json (2026-12-09).
BRAND_STOPWORDS = frozenset(
    """
    the a an new for with and pack set men's women's kids mens womens 1 2 3 premium original
    professional upgraded portable wireless mini large small men women boys girls boys' girls'
    boy's girl's kids' baby toddler newborn youth unisex unisex-child unisex-adult little big my
    dr. mr. x replacement compatible universal genuine custom diy pro ultra super extra high
    heavy full simple classic vintage retro cute funny happy sweet creative magic hot soft hard
    solid double long clear smart digital electric automatic auto adjustable magnetic waterproof
    reusable disposable natural light power head key air water star black white red blue pink
    green yellow gold silver rainbow halloween christmas birthday fall 2023 3d led usb bluetooth
    vr rv car dog cat pet bird reptile aquarium toy learning jewelry makeup hair diaper shower
    bathroom toilet door wall outdoor travel laptop case backpack crossbody motorcycle silicone
    leather stainless metal rubber plastic acrylic glass wood wooden bamboo cotton canvas
    neoprene diamond sterling flower dinosaur monster princess cartoon anime western boho
    fashion american national girl boy kid kid's children's child adult ladies infant baby-girls
    baby-boys solar rechargeable front rear back battery safety handmade bath crystal colorful
    screen cable charger charging remote one two single dual multi best just under no all to
    kitchen beach steel aluminum copper brass ceramic nylon vinyl foam paper mesh microfiber
    handheld cordless foldable folding inflatable flexible retractable heated cooling hanging
    lightweight oversized protective slim flat wide round square short luggage watch tote
    sunglasses stroller controller tablet stylus phone bed shoe tool drill winter summer wedding
    gift gifts glitter glow purple orange brown golden heart love lcd hdmi wifi ac uv rfid tv
    game games gaming home modern organic pure official personalized unique luxury elegant
    inspirational educational industrial standard ipad iphone ps5 galaxy android switch usa us
    u.s. expandable hardside softside
    """.split()  # noqa: SIM905 (one readable block, not a 300-item list)
)

PRODUCT_COLUMNS = [
    "product_id",
    "product_title",
    "category_id",
    "product_price",
    "product_original_price",
    "product_rating",
    "product_reviews_count",
    "product_brand",
    "product_url",
    "product_image_url",
    "is_best_seller",
    "bought_in_last_month",
]


def collapse_ws(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.replace(WHITESPACE_RE, " ", regex=True).str.strip()


def infer_brand(title: str | None) -> str | None:
    """Best-effort brand guess from the first word of the title (spec 02 §4.1)."""
    if not title:
        return None
    parts = title.split()
    if not parts:
        return None
    brand = parts[0].rstrip(BRAND_STRIP)
    if not 2 <= len(brand) <= 30:
        return None
    if not BRAND_RE.match(brand) or brand.isdigit() or QUANTITY_RE.match(brand):
        return None
    if brand.lower() in BRAND_STOPWORDS:
        return None
    return brand


def clean_price(s: pd.Series) -> pd.Series:
    """Float rounded to 2 dp; <= 0 or unparseable -> NaN."""
    v = pd.to_numeric(s, errors="coerce").round(2)
    return v.where(v > 0)


def clean_count(s: pd.Series) -> pd.Series:
    """Integer >= 0; invalid -> 0."""
    v = pd.to_numeric(s, errors="coerce")
    v = v.where(v >= 0).fillna(0)
    return v.astype("int64")


def clean_bool(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip().str.lower().isin({"true", "1"}).astype("int64")


def clean_categories(df: pd.DataFrame) -> tuple[pd.DataFrame, Counter]:
    """Return (category_id, category_name) rows and drop counts."""
    stats: Counter = Counter()
    out = pd.DataFrame(
        {
            "category_id": pd.to_numeric(df["id"], errors="coerce"),
            "category_name": collapse_ws(df["category_name"]),
        }
    )
    empty = (out["category_name"] == "") | out["category_id"].isna()
    stats["empty_name"] = int(empty.sum())
    out = out[~empty]
    dup = out["category_id"].duplicated(keep="first")
    stats["duplicate_id"] = int(dup.sum())
    out = out[~dup].astype({"category_id": "int64"})
    return out.reset_index(drop=True), stats


def clean_products(
    df: pd.DataFrame,
    *,
    category_ids: set[int],
    seen_ids: set[str],
    duplicate_ids: list[str] | None = None,
    duplicate_sample_size: int = 1000,
) -> tuple[pd.DataFrame, Counter]:
    """Clean one raw chunk (read with dtype=str) into rows for the products table.

    `seen_ids` is updated in place so duplicates are detected across chunks. Duplicated IDs are
    appended to `duplicate_ids` until it holds `duplicate_sample_size` entries.
    """
    stats: Counter = Counter()

    pid = df["asin"].fillna("").astype(str).str.strip().str.upper()
    valid_id = pid.str.match(ASIN_RE)
    stats["invalid_id"] = int((~valid_id).sum())

    title = collapse_ws(df["title"])
    has_title = (title != "") & ~title.str.lower().isin(MISSING_TEXT)
    stats["missing_title"] = int((valid_id & ~has_title).sum())

    keep = valid_id & has_title
    df, pid, title = df[keep], pid[keep], title[keep]

    # Duplicates: first occurrence wins, within the chunk and across chunks.
    dup = pid.duplicated(keep="first") | pid.isin(seen_ids)
    stats["duplicate_id"] = int(dup.sum())
    if duplicate_ids is not None and dup.any():
        room = duplicate_sample_size - len(duplicate_ids)
        if room > 0:
            duplicate_ids.extend(pid[dup].head(room).tolist())
    df, pid, title = df[~dup], pid[~dup], title[~dup]
    seen_ids.update(pid.tolist())

    category = pd.to_numeric(df["category_id"], errors="coerce")
    orphan = category.notna() & ~category.isin(category_ids)
    stats["orphan_category"] = int(orphan.sum())
    category = category.where(~orphan).astype("Int64")

    price = clean_price(df["price"])
    original = clean_price(df["listPrice"])
    stats["price_unknown"] = int(price.isna().sum())
    stats["original_price_unknown"] = int(original.isna().sum())

    reviews = clean_count(df["reviews"])
    stars = pd.to_numeric(df["stars"], errors="coerce")
    unknown_rating = (stars == 0) & (reviews == 0)
    invalid_rating = ~unknown_rating & (stars.isna() | (stars < 0) | (stars > 5))
    stats["rating_unknown"] = int(unknown_rating.sum())
    stats["rating_invalid"] = int(invalid_rating.sum())
    rating = stars.where(~unknown_rating & ~invalid_rating)

    brand = title.map(infer_brand)
    stats["brand_unknown"] = int(brand.isna().sum())

    url = collapse_ws(df["productURL"])
    url = url.where(url != "", "https://www.amazon.com/dp/" + pid)
    image = collapse_ws(df["imgUrl"])
    image = image.where(image != "")

    out = pd.DataFrame(
        {
            "product_id": pid,
            "product_title": title,
            "category_id": category,
            "product_price": price,
            "product_original_price": original,
            "product_rating": rating,
            "product_reviews_count": reviews,
            "product_brand": brand,
            "product_url": url,
            "product_image_url": image,
            "is_best_seller": clean_bool(df["isBestSeller"]),
            "bought_in_last_month": clean_count(df["boughtInLastMonth"]),
        },
        columns=PRODUCT_COLUMNS,
    )
    return out.reset_index(drop=True), stats


def to_records(df: pd.DataFrame) -> Iterable[tuple]:
    """Rows as tuples with NaN/NA turned into None, ready for executemany."""
    obj = df.astype(object).where(df.notna(), None)
    return obj.itertuples(index=False, name=None)
