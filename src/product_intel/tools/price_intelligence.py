"""`analyze_prices` (spec 07 §3): price statistics, optionally grouped by category or brand."""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

from product_intel.db import connect, fts_query, resolve_category
from product_intel.errors import ErrorCode, ToolError
from product_intel.tools.base import build_tool

Statistic = Literal["count", "mean", "median", "min", "max", "std", "p25", "p75"]
ALL_STATS: list[Statistic] = ["count", "mean", "median", "min", "max", "std", "p25", "p75"]
MAX_ROWS = 2_000_000
SAMPLE_ROWS = 500_000
SAMPLE_SEED = 42

GROUP_SQL = {
    "none": "NULL",
    "category": "c.category_name",
    "brand": "p.product_brand",
}


class PriceAnalysisInput(BaseModel):
    category: str | None = Field(None, description="Limit to this category (name).")
    brand: str | None = Field(None, description="Limit to this brand (inferred from titles).")
    query: str | None = Field(
        None, description="Limit to titles matching these keywords, e.g. 'wireless headphones'."
    )
    group_by: Literal["none", "category", "brand"] = Field(
        "none", description="Group the statistics by category or brand, or not at all."
    )
    statistics: list[Statistic] = Field(
        default_factory=lambda: list(ALL_STATS),
        min_length=1,
        description="Statistics to return: count, mean, median, min, max, std, p25, p75.",
    )
    min_group_size: int = Field(10, ge=1, description="Leave out groups with fewer products.")
    top_n: int = Field(15, ge=1, le=50, description="Maximum number of groups, largest first.")


class PriceStats(BaseModel):
    group: str | None
    count: int
    mean: float | None = None
    median: float | None = None
    min: float | None = None
    max: float | None = None
    std: float | None = None
    p25: float | None = None
    p75: float | None = None


class PriceAnalysisResult(BaseModel):
    currency: Literal["USD"] = "USD"
    filters: dict[str, Any]
    group_by: str
    groups: list[PriceStats]
    excluded_null_prices: int
    excluded_unknown_brand: int | None = None  # only with group_by=brand
    sampled: bool


def _money(x: float | None) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 2)


def analyze_prices(
    params: PriceAnalysisInput, *, conn: sqlite3.Connection | None = None
) -> PriceAnalysisResult:
    if conn is None:
        with closing(connect()) as own:
            return analyze_prices(params, conn=own)

    if params.group_by == "brand" and not (params.category or params.brand or params.query):
        raise ToolError(
            ErrorCode.INVALID_INPUT,
            "Grouping by brand over the whole catalog is too broad.",
            hint="Narrow down with a category or query.",
        )

    joins = " LEFT JOIN categories AS c ON c.category_id = p.category_id"
    where: list[str] = []
    args: list[Any] = []
    filters: dict[str, Any] = {}
    if params.query:
        match = fts_query(params.query)
        if not match:
            raise ToolError(ErrorCode.INVALID_INPUT, "The query has no searchable words.")
        joins += " JOIN products_fts ON products_fts.rowid = p.rowid"
        where.append("products_fts MATCH ?")
        args.append(match)
        filters["query"] = params.query
    if params.category:
        category = resolve_category(conn, params.category)
        where.append("p.category_id = ?")
        args.append(category.category_id)
        filters["category"] = category.category_name
    if params.brand:
        where.append("p.product_brand = ? COLLATE NOCASE")
        args.append(params.brand.strip())
        filters["brand"] = params.brand.strip()

    base = f"FROM products AS p{joins}" + (" WHERE " + " AND ".join(where) if where else "")
    priced = base + (" AND " if where else " WHERE ") + "p.product_price IS NOT NULL"
    unknown_brand = None
    if params.group_by == "brand":
        # products without an inferred brand would form one big meaningless group
        unknown_brand = conn.execute(
            f"SELECT count(*) {priced} AND p.product_brand IS NULL", args
        ).fetchone()[0]
        priced += " AND p.product_brand IS NOT NULL"
    excluded = (
        conn.execute(f"SELECT count(*) {base}", args).fetchone()[0]
        - conn.execute(f"SELECT count(*) {priced}", args).fetchone()[0]
    )

    key = GROUP_SQL[params.group_by]
    sql_stats = conn.execute(
        f"SELECT {key} AS g, count(*), avg(p.product_price), min(p.product_price), "
        f"max(p.product_price) {priced} GROUP BY g HAVING count(*) >= ? "
        "ORDER BY count(*) DESC, g LIMIT ?",
        [*args, params.min_group_size, params.top_n],
    ).fetchall()

    wanted = set(params.statistics)
    needs_pandas = wanted & {"median", "std", "p25", "p75"}
    sampled = False
    quantiles: dict[Any, dict[str, float]] = {}
    if needs_pandas and sql_stats:
        groups = [r[0] for r in sql_stats]
        total = sum(r[1] for r in sql_stats)
        group_filter, group_args = "", []
        if params.group_by != "none":
            group_filter = f" AND {key} IN ({', '.join('?' * len(groups))})"
            group_args = groups
        frame = pd.DataFrame(
            conn.execute(
                f"SELECT {key} AS g, p.product_price {priced}{group_filter}", [*args, *group_args]
            ).fetchall(),
            columns=["g", "price"],
        )
        if total > MAX_ROWS:
            frame = frame.sample(n=SAMPLE_ROWS, random_state=SAMPLE_SEED)
            sampled = True
        frame["g"] = frame["g"].fillna("__all__")
        for g, prices in frame.groupby("g")["price"]:
            quantiles[g] = {
                "median": prices.median(),
                "std": prices.std(),
                "p25": prices.quantile(0.25),
                "p75": prices.quantile(0.75),
            }

    out = []
    for g, count, mean, lo, hi in sql_stats:
        q = quantiles.get(g if g is not None else "__all__", {})
        values = {
            "mean": _money(mean),
            "min": _money(lo),
            "max": _money(hi),
            **{k: _money(v) for k, v in q.items()},
        }
        out.append(
            PriceStats(group=g, count=count, **{k: v for k, v in values.items() if k in wanted})
        )
    return PriceAnalysisResult(
        filters=filters,
        group_by=params.group_by,
        groups=out,
        excluded_null_prices=excluded,
        excluded_unknown_brand=unknown_brand,
        sampled=sampled,
    )


def _notes(params: PriceAnalysisInput, result: PriceAnalysisResult) -> list[str]:
    notes = [f"Prices in USD. {result.excluded_null_prices:,} products without a price excluded."]
    if params.group_by == "brand" or params.brand:
        notes.append("Brands are inferred from the first word of the title (approximate).")
    if result.excluded_unknown_brand:
        notes.append(
            f"{result.excluded_unknown_brand:,} priced products with no inferred brand are not "
            "in any brand group."
        )
    if result.sampled:
        notes.append("Median, std and percentiles come from a random sample of 500,000 prices.")
    if not result.groups:
        notes.append("No group has enough priced products; lower min_group_size or widen filters.")
    return notes


analyze_prices_tool = build_tool(
    "analyze_prices",
    "Price statistics (count, mean, median, min, max, std, p25, p75) for the catalog, a "
    "category, a brand or a keyword search, optionally grouped by category or brand. Use it for "
    "'average/median price', 'price range' or 'which brand is cheapest' questions.",
    PriceAnalysisInput,
    analyze_prices,
    notes=_notes,
)
