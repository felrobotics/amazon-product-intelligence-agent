"""DB-01: the dataset profile (`just inspect`) on the fixture CSVs."""

import json
import os
import subprocess
import sys

from product_intel import PROJECT_ROOT
from product_intel.ingestion.profiling import profile_dataset, summary_lines

FIXTURES = PROJECT_ROOT / "tests" / "fixtures"

# Spec 02 §1: the columns of the real source files.
PRODUCT_COLUMNS = [
    "asin", "title", "imgUrl", "productURL", "stars", "reviews", "price", "listPrice",
    "category_id", "isBestSeller", "boughtInLastMonth",
]  # fmt: skip


def test_db01_profile_columns_match_the_spec_and_checks_are_counted():
    p = profile_dataset(FIXTURES / "amazon_products.csv", FIXTURES / "amazon_categories.csv")
    products, categories = p["products"], p["categories"]
    assert list(products["columns"]) == PRODUCT_COLUMNS
    assert list(categories["columns"]) == ["id", "category_name"]
    assert (products["row_count"], categories["row_count"]) == (59, 11)

    stars = products["columns"]["stars"]
    # the out-of-range 7.5 is reported, not hidden
    assert (stars["min"], stars["max"]) == (0.0, 7.5)
    checks = products["checks"]
    assert checks["duplicate_asin"] == 1
    assert checks["orphan_category_ids"] == [999]
    assert sorted(checks["asin_bad_format_samples"]) == ["BADID", "b0head0006"]
    assert checks["stars_eq_0_and_reviews_eq_0"] == 1

    lines = summary_lines(p)
    assert lines[0].startswith("categories: 11 rows")
    json.dumps(p)  # the profile must be serialisable as written by the script


def test_db01_script_writes_the_profile_and_never_the_database(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("amazon_products.csv", "amazon_categories.csv"):
        (raw / name).write_bytes((FIXTURES / name).read_bytes())
    env = {"RAW_DATA_DIR": str(raw), "DATABASE_PATH": str(tmp_path / "amazon_products.db")}
    done = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "inspect_dataset.py")],
        capture_output=True,
        text=True,
        check=False,
        env={**_base_env(), **env},
    )
    assert done.returncode == 0, done.stderr
    profile = json.loads((tmp_path / "dataset_profile.json").read_text())
    assert profile["products"]["row_count"] == 59
    assert not (tmp_path / "amazon_products.db").exists()


def _base_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "VIRTUAL_ENV")}
