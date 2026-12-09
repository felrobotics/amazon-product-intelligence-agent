"""`check_data_quality` (spec 07 §4): data problems from the database and the ingestion report."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from product_intel.db import connect, resolve_category
from product_intel.tools.base import build_tool
from product_intel.tools.base import shorten_titles as _shorten

CheckType = Literal[
    "summary",
    "missing_price",
    "missing_rating",
    "zero_reviews",
    "invalid_rating",
    "duplicate_ids",
    "missing_category",
    "price_above_list",
    "missing_brand",
    "missing_image",
]


@dataclass(frozen=True)
class _DbCheck:
    description: str
    where: str
    columns: str  # extra columns shown in the examples


DB_CHECKS: dict[str, _DbCheck] = {
    "missing_price": _DbCheck(
        "Products without a price (0 or missing in the source).",
        "product_price IS NULL",
        "product_original_price",
    ),
    "missing_rating": _DbCheck(
        "Products without a rating (no reviews yet, or an invalid value).",
        "product_rating IS NULL",
        "product_reviews_count",
    ),
    "zero_reviews": _DbCheck(
        "Products with no reviews.",
        "product_reviews_count = 0",
        "product_rating",
    ),
    "missing_category": _DbCheck(
        "Products whose category is not in the category list.",
        "category_id IS NULL",
        "product_price",
    ),
    "price_above_list": _DbCheck(
        "Products priced above their list price.",
        "product_price > product_original_price",
        "product_price, product_original_price",
    ),
    "missing_brand": _DbCheck(
        "Products where no brand could be inferred from the title.",
        "product_brand IS NULL",
        "product_price",
    ),
    "missing_image": _DbCheck(
        "Products without an image URL.",
        "product_image_url IS NULL",
        "product_price",
    ),
}
REPORT_CHECKS = {
    "invalid_rating": "Ratings outside 0-5 in the source, set to empty at import.",
    "duplicate_ids": "Source rows dropped because their ASIN appeared earlier in the file.",
}
CHECK_ORDER = [
    "missing_price",
    "missing_rating",
    "zero_reviews",
    "invalid_rating",
    "duplicate_ids",
    "missing_category",
    "price_above_list",
    "missing_brand",
    "missing_image",
]


class DataQualityInput(BaseModel):
    check_type: CheckType = Field(
        "summary",
        description="summary (all counts), missing_price, missing_rating, zero_reviews, "
        "invalid_rating, duplicate_ids, missing_category, price_above_list, missing_brand, "
        "or missing_image.",
    )
    category: str | None = Field(
        None, description="Limit to this category (not used by duplicate_ids/invalid_rating)."
    )
    limit: int = Field(10, ge=1, le=50, description="Maximum example products to return.")


class QualityCheck(BaseModel):
    check_type: str
    description: str
    affected: int
    total: int
    pct: float
    examples: list[dict[str, Any]] = []
    note: str | None = None


class DataQualityResult(BaseModel):
    checks: list[QualityCheck]
    source: Literal["database", "ingestion_report", "both"]


def _report_path(conn: sqlite3.Connection) -> Path | None:
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    return Path(db_file).parent / "ingestion_report.json" if db_file else None


def load_report(conn: sqlite3.Connection) -> dict[str, Any] | None:
    path = _report_path(conn)
    if path is None or not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _pct(affected: int, total: int) -> float:
    return round(affected / total * 100, 2) if total else 0.0


def _db_check(
    conn: sqlite3.Connection, name: str, category_id: int | None, total: int, limit: int
) -> QualityCheck:
    check = DB_CHECKS[name]
    scope, args = "", []
    if category_id is not None:
        scope, args = " AND category_id = ?", [category_id]
    affected = conn.execute(
        f"SELECT count(*) FROM products WHERE {check.where}{scope}", args
    ).fetchone()[0]
    examples = []
    if limit:
        rows = conn.execute(
            f"SELECT product_id, product_title AS title, {check.columns} FROM products "
            f"WHERE {check.where}{scope} ORDER BY product_reviews_count DESC, product_id LIMIT ?",
            [*args, limit],
        )
        examples = [_shorten(dict(r)) for r in rows]
    return QualityCheck(
        check_type=name,
        description=check.description,
        affected=affected,
        total=total,
        pct=_pct(affected, total),
        examples=examples,
    )


def _report_check(name: str, report: dict[str, Any] | None, limit: int) -> QualityCheck:
    if report is None:
        return QualityCheck(
            check_type=name,
            description=REPORT_CHECKS[name],
            affected=0,
            total=0,
            pct=0.0,
            note="data/ingestion_report.json is missing; run `just db` to recreate it.",
        )
    source_rows = report["source_files"]["products"]["rows"]
    if name == "invalid_rating":
        affected = report["products"]["nulled"]["rating_invalid"]
        examples: list[dict[str, Any]] = []
    else:
        affected = report["products"]["dropped"]["duplicate_id"]
        examples = [{"product_id": i} for i in report.get("duplicate_ids_sample", [])[:limit]]
    return QualityCheck(
        check_type=name,
        description=REPORT_CHECKS[name],
        affected=affected,
        total=source_rows,
        pct=_pct(affected, source_rows),
        examples=examples,
        note="Counted over the whole source file at import (no category filter).",
    )


def check_data_quality(
    params: DataQualityInput, *, conn: sqlite3.Connection | None = None
) -> DataQualityResult:
    if conn is None:
        with closing(connect()) as own:
            return check_data_quality(params, conn=own)

    category_id = None
    if params.category:
        category_id = resolve_category(conn, params.category).category_id
    total = conn.execute(
        "SELECT count(*) FROM products" + (" WHERE category_id = ?" if category_id else ""),
        [category_id] if category_id else [],
    ).fetchone()[0]

    names = CHECK_ORDER if params.check_type == "summary" else [params.check_type]
    limit = 0 if params.check_type == "summary" else params.limit
    report = load_report(conn) if any(n in REPORT_CHECKS for n in names) else None
    checks = [
        _report_check(n, report, limit)
        if n in REPORT_CHECKS
        else _db_check(conn, n, category_id, total, limit)
        for n in names
    ]
    uses_db = any(n in DB_CHECKS for n in names)
    uses_report = any(n in REPORT_CHECKS for n in names)
    source = "both" if uses_db and uses_report else "database" if uses_db else "ingestion_report"
    return DataQualityResult(checks=checks, source=source)


check_data_quality_tool = build_tool(
    "check_data_quality",
    "Reports data-quality problems in the catalog: missing prices, ratings, brands, images or "
    "categories, products with no reviews, prices above list price, invalid ratings and "
    "duplicate IDs at import. 'summary' gives all counts; other check types also list examples.",
    DataQualityInput,
    check_data_quality,
)
