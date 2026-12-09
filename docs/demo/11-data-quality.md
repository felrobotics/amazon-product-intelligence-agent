# Scenario 11: Data quality

Recorded 2026-12-09 with `openai:gpt-6.2-sol` on the full database (`scripts/run_demo.py`).

**Expected:** `check_data_quality("missing_price")`.

**Result:** PASS: check_data_quality(check_type='missing_price'); the answer gives the count

## User

> How many products have no price?

## Tool calls

```text
check_data_quality({"check_type": "missing_price", "limit": 1})
```

## Answer (3.5 s)

**32,772 products** have no price in the catalog snapshot—**2.3%** of the 1,426,336 products. This includes entries whose source price is missing or recorded as zero.
