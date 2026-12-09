"""Spec 01 acceptance criteria ENV-01 to ENV-04: the project skeleton and its tooling."""

import shutil
import subprocess
import sys
import tomllib

import pytest

from product_intel import PROJECT_ROOT


def test_env01_python_313_and_a_lockfile():
    """ENV-01: `just setup` installs Python 3.13 from uv.lock (checked here on the running venv)."""
    assert sys.version_info[:2] == (3, 13)
    assert (PROJECT_ROOT / "uv.lock").is_file()
    assert (PROJECT_ROOT / ".python-version").read_text().strip() == "3.13"
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())["project"]
    assert project["requires-python"].startswith(">=3.13")


def test_env02_package_imports_in_a_fresh_interpreter():
    """ENV-02: `uv run python -c "import product_intel"` works."""
    done = subprocess.run(
        [sys.executable, "-c", "import product_intel, product_intel.cli"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.skipif(shutil.which("ruff") is None and shutil.which("uv") is None, reason="no ruff")
def test_env03_lint_is_clean():
    """ENV-03: `just lint` passes (the `just test` half is this test run itself)."""
    for args in (["check", "."], ["format", "--check", "."]):
        done = subprocess.run(
            [sys.executable, "-m", "ruff", *args],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_env04_secrets_and_data_are_git_ignored():
    """ENV-04: `.env`, `.venv`, `.secrets` and the database never reach git."""
    paths = [".env", ".venv", ".secrets", "data/amazon_products.db"]
    done = subprocess.run(
        ["git", "check-ignore", *paths],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 128:
        pytest.skip("not a git checkout")
    assert done.stdout.split() == paths
