"""Profile the raw CSVs into a JSON-ready dict (spec 02 §2). Never touches the database."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pandas as pd

ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
NUMERIC_PRODUCT_COLUMNS = ("stars", "reviews", "price", "listPrice", "boughtInLastMonth")
N_SAMPLES = 5


class _ColumnStats:
    def __init__(self, numeric: bool, track_distinct: bool = True) -> None:
        self.numeric = numeric
        self.dtype: str | None = None
        self.null_count = 0
        self.distinct: set[Any] | None = set() if track_distinct else None
        self.min: float | None = None
        self.max: float | None = None
        self.samples: list[Any] = []

    def update(self, s: pd.Series) -> None:
        self.dtype = self.dtype or str(s.dtype)
        self.null_count += int(s.isna().sum())
        values = s.dropna()
        if self.distinct is not None:
            self.distinct.update(values.unique().tolist())
        if len(self.samples) < N_SAMPLES:
            for v in values.head(N_SAMPLES - len(self.samples)).tolist():
                self.samples.append(v)
        if self.numeric:
            nums = pd.to_numeric(values, errors="coerce").dropna()
            if len(nums):
                lo, hi = float(nums.min()), float(nums.max())
                self.min = lo if self.min is None else min(self.min, lo)
                self.max = hi if self.max is None else max(self.max, hi)

    def to_dict(self, distinct_override: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "dtype": self.dtype,
            "null_count": self.null_count,
            "distinct_count": distinct_override
            if distinct_override is not None
            else (len(self.distinct) if self.distinct is not None else None),
        }
        if self.numeric:
            out["min"], out["max"] = self.min, self.max
        out["samples"] = [_jsonable(v) for v in self.samples]
        return out


def _jsonable(v: Any) -> Any:
    if hasattr(v, "item"):  # numpy scalar
        return v.item()
    return v


def profile_categories(path: Path) -> tuple[dict[str, Any], set[int]]:
    df = pd.read_csv(path)
    columns = {}
    for col in df.columns:
        stats = _ColumnStats(numeric=pd.api.types.is_numeric_dtype(df[col]))
        stats.update(df[col])
        columns[col] = stats.to_dict()
    ids = set(pd.to_numeric(df["id"], errors="coerce").dropna().astype(int).tolist())
    return {"path": str(path), "row_count": len(df), "columns": columns}, ids


def profile_products(
    path: Path, category_ids: set[int], *, chunk_size: int = 200_000
) -> dict[str, Any]:
    chunks: Iterable[pd.DataFrame] = pd.read_csv(path, chunksize=chunk_size)
    stats: dict[str, _ColumnStats] = {}
    row_count = 0
    seen: set[str] = set()
    duplicate_asin = 0
    counts = {
        "price_eq_0": 0,
        "listPrice_eq_0": 0,
        "stars_eq_0": 0,
        "stars_eq_0_and_reviews_eq_0": 0,
    }
    orphan_category_ids: set[int] = set()
    orphan_category_rows = 0
    bad_asin = 0
    bad_asin_samples: list[str] = []

    for chunk in chunks:
        row_count += len(chunk)
        for col in chunk.columns:
            if col not in stats:
                # Distinct values of free-text columns would hold ~1.4M strings: skip those
                # (asin distinct count is derived from the duplicate check instead).
                track = col not in ("asin", "title", "imgUrl", "productURL")
                stats[col] = _ColumnStats(
                    numeric=col in NUMERIC_PRODUCT_COLUMNS, track_distinct=track
                )
            stats[col].update(chunk[col])

        price = pd.to_numeric(chunk["price"], errors="coerce")
        list_price = pd.to_numeric(chunk["listPrice"], errors="coerce")
        stars = pd.to_numeric(chunk["stars"], errors="coerce")
        reviews = pd.to_numeric(chunk["reviews"], errors="coerce")
        counts["price_eq_0"] += int((price == 0).sum())
        counts["listPrice_eq_0"] += int((list_price == 0).sum())
        counts["stars_eq_0"] += int((stars == 0).sum())
        counts["stars_eq_0_and_reviews_eq_0"] += int(((stars == 0) & (reviews == 0)).sum())

        cat = pd.to_numeric(chunk["category_id"], errors="coerce")
        orphan_mask = cat.notna() & ~cat.isin(category_ids)
        orphan_category_rows += int(orphan_mask.sum())
        orphan_category_ids.update(int(c) for c in cat[orphan_mask].unique())

        for asin in chunk["asin"].astype(str):
            if asin in seen:
                duplicate_asin += 1
            else:
                seen.add(asin)
            if not ASIN_RE.match(asin):
                bad_asin += 1
                if len(bad_asin_samples) < 20:
                    bad_asin_samples.append(asin)

    columns = {
        col: s.to_dict(distinct_override=len(seen) if col == "asin" else None)
        for col, s in stats.items()
    }
    return {
        "path": str(path),
        "row_count": row_count,
        "columns": columns,
        "checks": {
            **counts,
            "duplicate_asin": duplicate_asin,
            "orphan_category_rows": orphan_category_rows,
            "orphan_category_ids": sorted(orphan_category_ids),
            "asin_bad_format": bad_asin,
            "asin_bad_format_samples": bad_asin_samples,
        },
    }


def profile_dataset(products: Path, categories: Path) -> dict[str, Any]:
    cat_profile, cat_ids = profile_categories(categories)
    return {"products": profile_products(products, cat_ids), "categories": cat_profile}


def summary_lines(profile: dict[str, Any]) -> list[str]:
    p, c = profile["products"], profile["categories"]
    lines = [
        f"categories: {c['row_count']:,} rows, columns: {', '.join(c['columns'])}",
        f"products:   {p['row_count']:,} rows, columns: {', '.join(p['columns'])}",
        "",
        f"{'column':<20}{'nulls':>10}{'distinct':>12}{'min':>12}{'max':>14}",
    ]
    for name, col in p["columns"].items():
        distinct = col["distinct_count"]
        lines.append(
            f"{name:<20}{col['null_count']:>10,}"
            f"{(f'{distinct:,}' if distinct is not None else '-'):>12}"
            f"{_fmt(col.get('min')):>12}{_fmt(col.get('max')):>14}"
        )
    lines.append("")
    for key, value in p["checks"].items():
        if key.endswith("_samples") or key == "orphan_category_ids":
            continue
        lines.append(f"{key:<32}{value:>10,}")
    return lines


def _fmt(v: float | None) -> str:
    return "-" if v is None else f"{v:,.2f}"
