"""Checks run by `just validate-db` (spec 02 §6)."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from product_intel.db import fts_query
from product_intel.ingestion.load import SECONDARY_INDEXES
from product_intel.models import PRODUCT_ID_RE

SMOKE_QUERY = "headphones"
SMOKE_MAX_MS = 500


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


def run_checks(conn: sqlite3.Connection, report: dict[str, Any] | None) -> list[Check]:
    checks: list[Check] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append(Check(name, passed, detail))

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    add("integrity", integrity == "ok", integrity)

    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    add("foreign keys", not fk, f"{len(fk)} violations")

    products = conn.execute("SELECT count(*) FROM products").fetchone()[0]
    categories = conn.execute("SELECT count(*) FROM categories").fetchone()[0]
    if report is None:
        add("row counts", False, "data/ingestion_report.json not found")
    else:
        want_p = report["products"]["inserted"]
        want_c = report["categories"]["inserted"]
        add(
            "row counts",
            products == want_p and categories == want_c,
            f"products {products:,}/{want_p:,}, categories {categories:,}/{want_c:,}",
        )

    fts = conn.execute("SELECT count(*) FROM products_fts").fetchone()[0]
    add("fts sync", fts == products, f"fts {fts:,} vs products {products:,}")

    present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    missing = sorted(set(SECONDARY_INDEXES) - present)
    add("indexes", not missing, f"missing: {', '.join(missing)}" if missing else "all present")

    bad_price = conn.execute(
        "SELECT count(*) FROM products WHERE product_price <= 0 OR product_original_price <= 0"
    ).fetchone()[0]
    add("price sanity", bad_price == 0, f"{bad_price} non-positive prices")

    bad_rating = conn.execute(
        "SELECT count(*) FROM products WHERE product_rating < 0 OR product_rating > 5"
    ).fetchone()[0]
    add("rating sanity", bad_rating == 0, f"{bad_rating} ratings outside [0, 5]")

    bad_ids = sum(
        1
        for (pid,) in conn.execute("SELECT product_id FROM products")
        if not PRODUCT_ID_RE.match(pid)
    )
    add("id format", bad_ids == 0, f"{bad_ids} malformed IDs")

    start = time.perf_counter()
    hits = conn.execute(
        "SELECT rowid FROM products_fts WHERE products_fts MATCH ? LIMIT 20",
        (fts_query(SMOKE_QUERY),),
    ).fetchall()
    ms = (time.perf_counter() - start) * 1000
    add(
        "smoke query",
        len(hits) >= 1 and ms < SMOKE_MAX_MS,
        f"'{SMOKE_QUERY}': {len(hits)} rows in {ms:.0f} ms",
    )
    return checks
