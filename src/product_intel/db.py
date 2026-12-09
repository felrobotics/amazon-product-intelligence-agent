"""Database access layer (spec 02 §7): connections, the shared SELECT, row -> Product."""

from __future__ import annotations

import difflib
import re
import sqlite3
from pathlib import Path

from product_intel.errors import ErrorCode, ToolError
from product_intel.models import Category, Money, Product, discount_pct

PRODUCT_SELECT = """
SELECT p.product_id, p.product_title, p.category_id, c.category_name,
       p.product_price, p.product_original_price, p.product_rating, p.product_reviews_count,
       p.product_brand, p.product_url, p.product_image_url, p.is_best_seller,
       p.bought_in_last_month
FROM products AS p
LEFT JOIN categories AS c ON c.category_id = p.category_id
"""

# Anything that is not a letter or digit separates words, so FTS operators, quotes, column
# filters (`title:`), prefixes (`*`) and grouping can never reach MATCH.
_FTS_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def connect(path: Path | None = None, *, readonly: bool = True) -> sqlite3.Connection:
    """Open the catalog database. Read-only connections can never write."""
    if path is None:
        from product_intel.config import get_settings

        settings = get_settings()
        path = settings.resolve(settings.database_path)
    if not path.is_file():
        raise ToolError(
            ErrorCode.DB_UNAVAILABLE,
            f"The product database {path} does not exist.",
            hint="run `just db`",
        )
    if readonly:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if readonly:
        conn.execute("PRAGMA query_only=ON")
    return conn


def fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 query: quoted words joined by spaces (implicit AND)."""
    words = _FTS_WORD_RE.findall(text)
    return " ".join(f'"{w}"' for w in words)


def row_to_product(row: sqlite3.Row) -> Product:
    """Map a row selected with PRODUCT_SELECT to the shared Product model."""
    price, original = row["product_price"], row["product_original_price"]
    category = (
        Category(category_id=row["category_id"], category_name=row["category_name"])
        if row["category_id"] is not None and row["category_name"] is not None
        else None
    )
    return Product(
        product_id=row["product_id"],
        title=row["product_title"],
        brand=row["product_brand"],
        category=category,
        price=Money(amount=price) if price is not None else None,
        original_price=Money(amount=original) if original is not None else None,
        discount_pct=discount_pct(price, original),
        rating=row["product_rating"],
        reviews_count=row["product_reviews_count"],
        is_best_seller=bool(row["is_best_seller"]),
        bought_in_last_month=row["bought_in_last_month"],
        url=row["product_url"],
        image_url=row["product_image_url"],
    )


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def resolve_category(conn: sqlite3.Connection, name: str) -> Category:
    """Category by name (spec 04 §2): exact (any case), else the single partial match."""
    wanted = " ".join(name.split())
    if not wanted:
        raise ToolError(ErrorCode.INVALID_INPUT, "The category name is empty.")
    row = conn.execute(
        "SELECT category_id, category_name FROM categories "
        "WHERE category_name = ? COLLATE NOCASE LIMIT 1",
        (wanted,),
    ).fetchone()
    if row:
        return Category(category_id=row[0], category_name=row[1])

    rows = conn.execute(
        "SELECT category_id, category_name FROM categories "
        "WHERE category_name LIKE ? ESCAPE '\\' ORDER BY category_name",
        (f"%{_like_escape(wanted)}%",),
    ).fetchall()
    if len(rows) == 1:
        return Category(category_id=rows[0][0], category_name=rows[0][1])
    if len(rows) > 1:
        names = [r[1] for r in rows]
        shown = ", ".join(names[:10]) + (f" (+{len(names) - 10} more)" if len(names) > 10 else "")
        raise ToolError(
            ErrorCode.AMBIGUOUS_CATEGORY,
            f"'{wanted}' matches {len(names)} categories: {shown}.",
            hint="Repeat the call with one of these exact category names.",
        )
    all_names = [r[0] for r in conn.execute("SELECT category_name FROM categories")]
    lowered = {n.lower(): n for n in all_names}
    close = [
        lowered[n] for n in difflib.get_close_matches(wanted.lower(), lowered, n=5, cutoff=0.4)
    ]
    raise ToolError(
        ErrorCode.NOT_FOUND,
        f"No category matches '{wanted}'.",
        hint=f"Closest categories: {', '.join(close)}." if close else "Search without a category.",
    )
