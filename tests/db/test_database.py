"""Building, validating and reading the database (spec 02 §5–§7, DB-02/03/05/06)."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from product_intel.db import PRODUCT_SELECT, connect, fts_query, row_to_product
from product_intel.errors import ErrorCode, ToolError
from product_intel.ingestion.load import BuildError, build_database
from product_intel.ingestion.validate import run_checks

FIXTURES = Path(__file__).parents[1] / "fixtures"


def test_ingestion_report_counts(fixture_build):
    r = fixture_build.report
    assert r["source_files"]["products"]["rows"] == 59
    assert r["source_files"]["categories"]["rows"] == 11
    assert r["categories"] == {"inserted": 9, "dropped": {"empty_name": 1, "duplicate_id": 1}}
    assert r["products"]["inserted"] == 55
    assert r["products"]["dropped"] == {"invalid_id": 1, "missing_title": 2, "duplicate_id": 1}
    nulled = r["products"]["nulled"]
    assert nulled["price_unknown"] == 2
    assert nulled["original_price_unknown"] == 23
    assert nulled["rating_unknown"] == 1
    assert nulled["rating_invalid"] == 1
    assert nulled["orphan_category"] == 1
    # first-word heuristic: "Mr. Coffee", "The North Face", "Under Armour", generic titles
    assert nulled["brand_unknown"] == 7
    assert r["duplicate_ids_sample"] == ["B0HEAD0001"]


def test_validation_passes_on_fixture_db(fixture_build):
    with closing(connect(fixture_build.database)) as conn:
        checks = run_checks(conn, fixture_build.report)
    assert [c.name for c in checks if not c.passed] == []
    assert len(checks) == 9


def test_validation_detects_count_mismatch(fixture_build):
    report = {**fixture_build.report, "products": {"inserted": 1}}
    with closing(connect(fixture_build.database)) as conn:
        failed = [c.name for c in run_checks(conn, report) if not c.passed]
    assert failed == ["row counts"]


def test_first_duplicate_row_wins_and_category_text_is_cleaned(fixture_db):
    with closing(connect(fixture_db)) as conn:
        title = conn.execute(
            "SELECT product_title FROM products WHERE product_id = 'B0HEAD0001'"
        ).fetchone()[0]
        names = [r[0] for r in conn.execute("SELECT category_name FROM categories")]
    assert title.startswith("Sony WH-1000XM5 Wireless")
    assert "Kids' Play Trucks" in names
    assert "Duplicate Headphones" not in names


def test_row_to_product(fixture_db):
    with closing(connect(fixture_db)) as conn:
        rows = {
            r["product_id"]: row_to_product(r)
            for r in conn.execute(
                PRODUCT_SELECT + " WHERE p.product_id IN (?, ?, ?)",
                ("B0HEAD0001", "B0HEAD0006", "B0ORPHAN01"),
            )
        }
    sony = rows["B0HEAD0001"]
    assert sony.brand == "Sony"
    assert sony.category.category_name == "Headphones & Earbuds"
    assert sony.price.amount == 348.0 and sony.price.currency == "USD"
    assert sony.discount_pct == 13.0
    assert sony.is_best_seller is True
    # lowercase ASIN, padded title and missing URL in the source
    sennheiser = rows["B0HEAD0006"]
    assert sennheiser.title == "Sennheiser HD 560S Open-Back Headphones"
    assert sennheiser.url == "https://www.amazon.com/dp/B0HEAD0006"
    assert rows["B0ORPHAN01"].category is None


def test_fts_finds_titles_with_special_characters(fixture_db):
    with closing(connect(fixture_db)) as conn:
        hits = conn.execute(
            "SELECT p.product_id FROM products_fts f JOIN products p ON p.rowid = f.rowid "
            "WHERE products_fts MATCH ?",
            (fts_query("sonos 50% {fun}"),),
        ).fetchall()
    assert [h[0] for h in hits] == ["B0SPKR0002"]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO categories VALUES (100, 'x')",
        "UPDATE products SET product_price = 1",
        "DELETE FROM products",
    ],
)
def test_readonly_connection_rejects_writes(fixture_db, sql):
    """DB-06."""
    with closing(connect(fixture_db)) as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute(sql)


def test_connect_missing_file_raises_db_unavailable(tmp_path):
    with pytest.raises(ToolError) as exc:
        connect(tmp_path / "nope.db")
    assert exc.value.code == ErrorCode.DB_UNAVAILABLE
    assert "just db" in exc.value.hint


def test_build_refuses_to_overwrite_without_force(tmp_path, fixture_db):
    """DB-02 (second half)."""
    db = tmp_path / "amazon_products.db"
    shutil.copy(fixture_db, db)
    with pytest.raises(BuildError, match="--force"):
        build_database(FIXTURES, db, progress=lambda _: None)
    build_database(FIXTURES, db, force=True, progress=lambda _: None)


def test_build_needs_both_csvs(tmp_path):
    with pytest.raises(BuildError, match="just download"):
        build_database(tmp_path, tmp_path / "x.db")


def test_interrupted_build_leaves_no_database(tmp_path, fixture_db):
    """DB-05: a failure mid-load keeps the old database and removes the temp file."""
    db = tmp_path / "amazon_products.db"
    shutil.copy(fixture_db, db)
    before = db.read_bytes()

    def boom(message: str) -> None:
        if message.startswith("products:"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        build_database(FIXTURES, db, force=True, progress=boom)
    assert db.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["amazon_products.db"]


def test_limit_loads_only_first_rows(tmp_path):
    result = build_database(FIXTURES, tmp_path / "x.db", limit=3, progress=lambda _: None)
    assert result.report["products"]["inserted"] == 3
    assert result.report["limit"] == 3
