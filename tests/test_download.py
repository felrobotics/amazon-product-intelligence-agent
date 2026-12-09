"""ENV-06: just download behaviour, with the Kaggle CLI faked."""

import subprocess
from pathlib import Path

import pytest

from product_intel.ingestion.download import (
    EXIT_FAILED,
    EXIT_NO_CREDENTIALS,
    EXIT_OK,
    EXPECTED_FILES,
    KAGGLE_DATASET,
    build_command,
    download_dataset,
    find_credentials,
)


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    return tmp_path / "raw"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


def fake_kaggle(*, returncode: int = 0, write: tuple[str, ...] = EXPECTED_FILES, calls=None):
    """A stand-in for subprocess.run that 'downloads' files into the -p directory."""

    def run(cmd, env, check):
        if calls is not None:
            calls.append((cmd, env))
        target = Path(cmd[cmd.index("-p") + 1])
        for name in write:
            (target / name).write_text("col\n1\n")
        (target / "dataset.zip").write_bytes(b"zip")
        return subprocess.CompletedProcess(cmd, returncode)

    return run


def test_credentials_priority(home: Path):
    assert (
        find_credentials({"KAGGLE_API_TOKEN": "t", "KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"}, home)
        == "KAGGLE_API_TOKEN"
    )
    assert (
        find_credentials({"KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"}, home)
        == "KAGGLE_USERNAME/KAGGLE_KEY"
    )
    assert find_credentials({"KAGGLE_USERNAME": "u"}, home) is None
    (home / ".kaggle").mkdir()
    (home / ".kaggle" / "kaggle.json").write_text("{}")
    assert find_credentials({}, home) == "~/.kaggle/kaggle.json"


def test_command_targets_dataset_and_dir(raw_dir: Path):
    cmd = build_command(raw_dir)
    assert cmd[:4] == ["uvx", "--with", "six", "kaggle"]
    assert KAGGLE_DATASET in cmd
    assert cmd[cmd.index("-p") + 1] == str(raw_dir)
    assert "--unzip" in cmd


def test_downloads_and_cleans_up_zip(raw_dir: Path, home: Path):
    calls = []
    code = download_dataset(
        raw_dir,
        env={"KAGGLE_API_TOKEN": "t"},
        home=home,
        runner=fake_kaggle(calls=calls),
        out=lambda *_: None,
    )
    assert code == EXIT_OK
    assert len(calls) == 1
    assert calls[0][1]["KAGGLE_API_TOKEN"] == "t"  # token reaches the CLI
    assert all((raw_dir / f).is_file() for f in EXPECTED_FILES)
    assert not list(raw_dir.glob("*.zip"))


def test_skips_when_present_unless_forced(raw_dir: Path, home: Path):
    raw_dir.mkdir()
    for f in EXPECTED_FILES:
        (raw_dir / f).write_text("x")
    calls = []
    env = {"KAGGLE_API_TOKEN": "t"}
    assert (
        download_dataset(
            raw_dir, env=env, home=home, runner=fake_kaggle(calls=calls), out=lambda *_: None
        )
        == EXIT_OK
    )
    assert calls == []
    assert (
        download_dataset(
            raw_dir,
            force=True,
            env=env,
            home=home,
            runner=fake_kaggle(calls=calls),
            out=lambda *_: None,
        )
        == EXIT_OK
    )
    assert len(calls) == 1


def test_no_credentials_does_not_call_kaggle(raw_dir: Path, home: Path):
    calls, lines = [], []
    code = download_dataset(
        raw_dir, env={}, home=home, runner=fake_kaggle(calls=calls), out=lines.append
    )
    assert code == EXIT_NO_CREDENTIALS
    assert calls == []
    assert "KAGGLE_API_TOKEN" in lines[0]


def test_kaggle_failure_returns_1(raw_dir: Path, home: Path):
    code = download_dataset(
        raw_dir,
        env={"KAGGLE_API_TOKEN": "t"},
        home=home,
        runner=fake_kaggle(returncode=1, write=()),
        out=lambda *_: None,
    )
    assert code == EXIT_FAILED


def test_missing_file_after_download_returns_1(raw_dir: Path, home: Path):
    code = download_dataset(
        raw_dir,
        env={"KAGGLE_API_TOKEN": "t"},
        home=home,
        runner=fake_kaggle(write=("amazon_products.csv",)),
        out=lambda *_: None,
    )
    assert code == EXIT_FAILED
