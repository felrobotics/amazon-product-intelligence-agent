"""Download the Kaggle dataset into data/raw (spec 01 §6.1)."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

KAGGLE_DATASET = "asaniczka/amazon-products-dataset-2023-1-4m-products"
EXPECTED_FILES = ("amazon_products.csv", "amazon_categories.csv")

# Kaggle CLI 2.2.5 imports `six` without declaring it; drop `--with six` once fixed upstream.
KAGGLE_CLI = ("uvx", "--with", "six", "kaggle")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NO_CREDENTIALS = 2

CREDENTIALS_HELP = """\
No Kaggle credentials found. Create a token at kaggle.com -> Settings -> API ->
Create New Token, then use one of:
  1. KAGGLE_API_TOKEN=<token> in .env          (preferred)
  2. KAGGLE_USERNAME=<user> and KAGGLE_KEY=<key> in .env
  3. ~/.kaggle/kaggle.json                     (chmod 600)"""


def dataset_present(raw_dir: Path) -> bool:
    return all((raw_dir / name).is_file() for name in EXPECTED_FILES)


def find_credentials(env: Mapping[str, str], home: Path) -> str | None:
    """Return a label for the first credential source found, or None."""
    if env.get("KAGGLE_API_TOKEN"):
        return "KAGGLE_API_TOKEN"
    if env.get("KAGGLE_USERNAME") and env.get("KAGGLE_KEY"):
        return "KAGGLE_USERNAME/KAGGLE_KEY"
    if (home / ".kaggle" / "kaggle.json").is_file():
        return "~/.kaggle/kaggle.json"
    return None


def build_command(raw_dir: Path) -> list[str]:
    return [
        *KAGGLE_CLI,
        "datasets",
        "download",
        "-d",
        KAGGLE_DATASET,
        "-p",
        str(raw_dir),
        "--unzip",
        "--force",
    ]


def _human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    raise AssertionError("unreachable")


def download_dataset(
    raw_dir: Path,
    *,
    force: bool = False,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    runner=subprocess.run,
    out=print,
) -> int:
    """Download and unzip the dataset. Returns a process exit code."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home

    if dataset_present(raw_dir) and not force:
        out(f"dataset already present in {raw_dir} (use --force to re-download)")
        return EXIT_OK

    source = find_credentials(env, home)
    if source is None:
        out(CREDENTIALS_HELP)
        return EXIT_NO_CREDENTIALS

    raw_dir.mkdir(parents=True, exist_ok=True)
    out(f"Downloading {KAGGLE_DATASET} using {source} ...")
    result = runner(build_command(raw_dir), env=dict(env), check=False)
    if result.returncode != 0:
        out(
            f"Kaggle download failed (exit {result.returncode}). If the error is 401/403, check "
            "the token, and open the dataset page once in a browser to accept its terms:\n"
            f"  https://www.kaggle.com/datasets/{KAGGLE_DATASET}"
        )
        return EXIT_FAILED

    for leftover in raw_dir.glob("*.zip"):
        leftover.unlink()

    problems = [
        name
        for name in EXPECTED_FILES
        if not (raw_dir / name).is_file() or (raw_dir / name).stat().st_size == 0
    ]
    if problems:
        out(f"Download finished but these files are missing or empty: {', '.join(problems)}")
        return EXIT_FAILED

    for name in EXPECTED_FILES:
        out(f"  {name:<24} {_human_size((raw_dir / name).stat().st_size)}")
    out("Done. Next: `just inspect`, then `just db`.")
    return EXIT_OK
