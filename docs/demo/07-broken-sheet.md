# Scenario 7: Sheet with an unknown ID and an empty cell

Recorded 2026-12-09 with `openai:gpt-6.2-sol` on the full database (`scripts/run_demo.py`).

**Expected:** Those rows are reported as FAILED / SKIPPED; the other rows still produce PDFs.

**Result:** PASS: 1 SUCCESS (PDF made), 1 FAILED (unknown ID), 1 SKIPPED (empty cell)

Sheet rows (given locally instead of the Google Sheet):

```text
product_id_1, product_id_2
B09CGB6VRR, B08NP4CBBM
B0ZZZZZZZZ, B08GKWXRF4
B094CLC7WK, (empty)
```

## User

> Compare the products in the Google Sheet

## Tool calls

```text
get_product_comparison_pairs({})
```

## Progress

```text
[1/2] row 2 ✓ reports/generated/comparison_B09CGB6VRR_B08NP4CBBM.pdf
[2/2] row 3 ✗ Not in the catalog: B0ZZZZZZZZ.
```

## Answer (8.8 s)

Processed 3 rows from "Comparisons": 1 report generated, 1 failed, 1 skipped.

| Row | Product 1 | Product 2 | Status | Report / Reason |
| --- | --------- | --------- | ------ | --------------- |
| 2 | B09CGB6VRR | B08NP4CBBM | ✓ | reports/generated/comparison_B09CGB6VRR_B08NP4CBBM.pdf |
| 3 | B0ZZZZZZZZ | B08GKWXRF4 | ✗ | NOT_FOUND: Not in the catalog: B0ZZZZZZZZ. |
| 4 | B094CLC7WK | — | skipped | missing_id |
