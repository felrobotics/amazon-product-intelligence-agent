"""Spec 09 §6: docs/acceptance.md lists every acceptance criterion, and its evidence exists."""

import ast
import re

from product_intel import PROJECT_ROOT

MATRIX = PROJECT_ROOT / "docs" / "acceptance.md"
CRITERION = re.compile(r"\*\*((?:ENV|DB|GS|TC|CT|PDF|IT|AG)-\d+)\*\*")
TEST_REF = re.compile(r"`(tests/[\w/]+\.py)(?:::(\w+))?`")


def spec_ids() -> set[str]:
    specs = sorted((PROJECT_ROOT / "docs" / "specs").glob("0[1-8]-*.md"))
    return {m for p in specs for m in CRITERION.findall(p.read_text())}


def matrix_rows() -> dict[str, str]:
    rows = {}
    for line in MATRIX.read_text().splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) == 4 and re.fullmatch(r"[A-Z]+-\d+", cells[0]):
            rows[cells[0]] = line
    return rows


def test_every_spec_criterion_is_in_the_matrix():
    ids = spec_ids()
    assert len(ids) == 45  # 6 ENV + 6 DB + 5 GS + 4 TC + 6 CT + 6 PDF + 6 IT + 6 AG
    assert ids == set(matrix_rows())


def test_every_criterion_has_evidence():
    for cid, line in matrix_rows().items():
        kind = line.rstrip(" |").rsplit("|", 1)[1].strip()
        assert kind in {"offline", "latex", "live", "manual", "offline + manual"}, cid
        if kind != "manual":
            assert TEST_REF.search(line), f"{cid} names no test"


def test_every_named_test_exists():
    for path, name in TEST_REF.findall(MATRIX.read_text()):
        file = PROJECT_ROOT / path
        assert file.is_file(), path
        if name:
            tree = ast.parse(file.read_text())
            names = {
                n.name
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            assert name in names, f"{path}::{name}"
