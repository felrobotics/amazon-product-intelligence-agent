"""Download the Amazon Products 2023 dataset from Kaggle into data/raw (spec 01 §6.1).

Usage: just download [--force]
"""

import argparse
import functools
import sys

from dotenv import load_dotenv

from product_intel import PROJECT_ROOT
from product_intel.config import get_settings
from product_intel.ingestion.download import download_dataset


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="re-download even if files exist")
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")  # exposes KAGGLE_* to the Kaggle CLI subprocess
    settings = get_settings()
    return download_dataset(
        settings.resolve(settings.raw_data_dir),
        force=args.force,
        out=functools.partial(print, flush=True),
    )


if __name__ == "__main__":
    sys.exit(main())
