"""Profile the raw CSVs into data/dataset_profile.json (spec 02 §2).

Usage: just inspect
"""

import json
import sys

from product_intel.config import get_settings
from product_intel.ingestion.profiling import profile_dataset, summary_lines


def main() -> int:
    settings = get_settings()
    raw = settings.resolve(settings.raw_data_dir)
    products, categories = raw / "amazon_products.csv", raw / "amazon_categories.csv"
    missing = [str(p) for p in (products, categories) if not p.is_file()]
    if missing:
        print(f"Missing: {', '.join(missing)}. Run `just download` first.")
        return 1

    profile = profile_dataset(products, categories)
    out = raw.parent / "dataset_profile.json"
    out.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
    print("\n".join(summary_lines(profile)))
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
