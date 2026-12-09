"""Validate data/amazon_products.db (spec 02 §6). Exits 1 if any check fails.

Usage: just validate-db
"""

import json
import sys
from contextlib import closing

from product_intel.config import get_settings
from product_intel.db import connect
from product_intel.errors import ToolError
from product_intel.ingestion.validate import run_checks


def main() -> int:
    settings = get_settings()
    database = settings.resolve(settings.database_path)
    report_path = database.parent / "ingestion_report.json"
    report = json.loads(report_path.read_text()) if report_path.is_file() else None

    try:
        conn = connect(database)
    except ToolError as exc:
        print(f"{exc.message} Hint: {exc.hint}")
        return 1
    with closing(conn):
        checks = run_checks(conn, report)

    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"{'PASS' if c.passed else 'FAIL'}  {c.name:<{width}}  {c.detail}")
    failed = [c for c in checks if not c.passed]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
