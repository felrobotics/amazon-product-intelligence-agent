"""Build data/amazon_products.db from the raw CSVs (spec 02 §5).

Usage: just db [--force] [--chunk-size 100000] [--limit N]
"""

import argparse
import functools
import json
import sys

from product_intel.config import get_settings
from product_intel.ingestion.load import BuildError, build_database


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="replace an existing database")
    parser.add_argument("--chunk-size", type=int, default=100_000, help="CSV rows per chunk")
    parser.add_argument("--limit", type=int, default=None, help="load only the first N products")
    args = parser.parse_args()

    settings = get_settings()
    database = settings.resolve(settings.database_path)
    try:
        result = build_database(
            settings.resolve(settings.raw_data_dir),
            database,
            force=args.force,
            chunk_size=args.chunk_size,
            limit=args.limit,
            progress=functools.partial(print, flush=True),
        )
    except BuildError as exc:
        print(exc)
        return 1

    report_path = database.parent / "ingestion_report.json"
    report_path.write_text(json.dumps(result.report, indent=2) + "\n")
    p = result.report["products"]
    print(
        f"Done in {result.report['duration_s']} s: {p['inserted']:,} products, "
        f"{result.report['categories']['inserted']} categories -> {database}\n"
        f"Report: {report_path}. Next: `just validate-db`."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
