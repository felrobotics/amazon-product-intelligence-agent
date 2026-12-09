"""Shared Pydantic domain models (spec 04 §2 and §5)."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

PRODUCT_ID_RE = re.compile(r"^[A-Z0-9]{10}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def normalise_product_id(value: str) -> str:
    v = value.strip().upper()
    if not PRODUCT_ID_RE.match(v):
        raise ValueError(f"{value!r} is not a product ID (10 letters/digits, e.g. B014TMV5YE)")
    return v


def normalise_currency(value: str) -> str:
    v = value.strip().upper()
    if not CURRENCY_RE.match(v):
        raise ValueError(f"{value!r} is not a 3-letter ISO 4217 currency code")
    return v


ProductId = Annotated[str, AfterValidator(normalise_product_id)]
CurrencyCode = Annotated[str, AfterValidator(normalise_currency)]
Limit = Annotated[int, Field(ge=1, le=50)]


class Money(BaseModel):
    amount: float
    currency: CurrencyCode = "USD"


class Category(BaseModel):
    category_id: int
    category_name: str


class Product(BaseModel):
    product_id: ProductId
    title: str
    brand: str | None  # inferred from title (spec 02 §4.1)
    category: Category | None
    price: Money | None
    original_price: Money | None
    discount_pct: float | None
    rating: float | None
    reviews_count: int
    is_best_seller: bool
    bought_in_last_month: int
    url: str
    image_url: str | None


def discount_pct(price: float | None, original: float | None) -> float | None:
    """round((orig - price) / orig * 100, 1) when orig > price, else None."""
    if price is None or original is None or original <= price:
        return None
    return round((original - price) / original * 100, 1)


# --- Google Sheets comparison pairs (spec 03 §3) ---


class ComparisonPair(BaseModel):
    row_number: int  # sheet row, 1-based; the first data row is 2
    product_id_1: str  # normalised: stripped, uppercased
    product_id_2: str


class InvalidRow(BaseModel):
    row_number: int
    raw_values: list[str]
    reason: Literal["missing_id", "invalid_id_format", "same_product"]


class ComparisonPairsResult(BaseModel):
    spreadsheet_id: str
    worksheet: str
    pairs: list[ComparisonPair]
    invalid_rows: list[InvalidRow]
