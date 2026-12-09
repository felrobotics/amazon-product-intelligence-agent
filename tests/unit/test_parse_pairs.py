"""GS-02: every spreadsheet contract rule of spec 03 §3."""

import pytest

from product_intel.errors import ErrorCode, ToolError
from product_intel.integrations.google_sheets_mcp import parse_pairs

HEADER = ["product_id_1", "product_id_2"]


def parse(*rows):
    return parse_pairs([HEADER, *rows], spreadsheet_id="sid", worksheet="Comparisons")


def test_valid_sheet():
    r = parse(["B0ABC12345", "B0DEF67890"], ["B0GHI00001", "B0JKL00002"])
    assert [(p.row_number, p.product_id_1, p.product_id_2) for p in r.pairs] == [
        (2, "B0ABC12345", "B0DEF67890"),
        (3, "B0GHI00001", "B0JKL00002"),
    ]
    assert r.invalid_rows == []
    assert (r.spreadsheet_id, r.worksheet) == ("sid", "Comparisons")


@pytest.mark.parametrize(
    "values",
    [
        [],
        [[]],
        [["id1", "id2"], ["B0ABC12345", "B0DEF67890"]],
        [["product_id_1"]],
        [["product_id_2", "product_id_1"]],
    ],
)
def test_bad_header_raises_sheet_format_and_shows_what_was_found(values):
    with pytest.raises(ToolError) as exc:
        parse_pairs(values, spreadsheet_id="sid", worksheet="Comparisons")
    assert exc.value.code == ErrorCode.SHEET_FORMAT
    assert "row 1 is" in exc.value.message


def test_header_is_case_insensitive_and_trimmed():
    r = parse_pairs(
        [[" Product_ID_1 ", "PRODUCT_ID_2"], ["B0ABC12345", "B0DEF67890"]],
        spreadsheet_id="sid",
        worksheet="Comparisons",
    )
    assert len(r.pairs) == 1


def test_empty_rows_are_skipped_silently_but_keep_row_numbers():
    r = parse([], ["", "  "], ["B0ABC12345", "B0DEF67890"])
    assert r.invalid_rows == []
    assert r.pairs[0].row_number == 4


@pytest.mark.parametrize("row", [["B0ABC12345"], ["B0ABC12345", ""], ["", "B0ABC12345"]])
def test_missing_id(row):
    r = parse(row)
    assert r.pairs == []
    assert r.invalid_rows[0].reason == "missing_id"
    assert len(r.invalid_rows[0].raw_values) == 2


@pytest.mark.parametrize("row", [["B0ABC1234", "B0DEF67890"], ["B0ABC12345", "B0-DEF6789"]])
def test_invalid_id_format(row):
    assert parse(row).invalid_rows[0].reason == "invalid_id_format"


def test_same_product_after_normalising():
    r = parse(["b0abc12345", " B0ABC12345 "])
    assert r.invalid_rows[0].reason == "same_product"


def test_lowercase_ids_with_spaces_are_normalised():
    r = parse(["  b0abc12345 ", "b0def67890  "])
    assert (r.pairs[0].product_id_1, r.pairs[0].product_id_2) == ("B0ABC12345", "B0DEF67890")


def test_extra_columns_are_ignored():
    r = parse_pairs(
        [[*HEADER, "notes"], ["B0ABC12345", "B0DEF67890", "anything"]],
        spreadsheet_id="sid",
        worksheet="Comparisons",
    )
    assert len(r.pairs) == 1 and r.invalid_rows == []


def test_duplicate_pairs_are_kept_and_rows_are_independent():
    r = parse(
        ["B0ABC12345", "B0DEF67890"],
        ["bad", "B0DEF67890"],
        ["B0ABC12345", "B0DEF67890"],
    )
    assert [p.row_number for p in r.pairs] == [2, 4]
    assert [(i.row_number, i.reason) for i in r.invalid_rows] == [(3, "invalid_id_format")]


def test_non_string_cells_are_accepted():
    r = parse([None, "B0DEF67890"])
    assert r.invalid_rows[0].raw_values == ["", "B0DEF67890"]
