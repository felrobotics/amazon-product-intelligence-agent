"""fts_query never lets raw FTS5 syntax through (spec 02 §7)."""

import sqlite3

import pytest

from product_intel.db import fts_query


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("wireless headphones", '"wireless" "headphones"'),
        ('  "noise" OR cancel* ', '"noise" "OR" "cancel"'),
        ("title:sony NEAR(bose)", '"title" "sony" "NEAR" "bose"'),
        ("café-crème", '"café" "crème"'),
        ("Sony WH-1000XM5", '"Sony" "WH" "1000XM5"'),
        ("!!! ***", ""),
    ],
)
def test_fts_query(text, expected):
    assert fts_query(text) == expected


@pytest.mark.parametrize("text", ['"', "a AND", "(x", "-y", "^z", "col:*", "a + b", "NOT"])
def test_fts_query_is_always_valid_fts5(text):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    conn.execute("INSERT INTO t VALUES ('a and x not y')")
    query = fts_query(text)
    if query:
        conn.execute("SELECT * FROM t WHERE t MATCH ?", (query,)).fetchall()
