# Scenario 9: Cheaper alternatives

Recorded 2026-12-09 with `openai:gpt-6.2-sol` on the full database (`scripts/run_demo.py`).

**Expected:** `find_similar_products(cheaper_only=True)`.

**Result:** PASS: find_similar_products(product_id='B09CGB6VRR', cheaper_only=True)

## User

> Find cheaper alternatives to B09CGB6VRR

## Tool calls

```text
find_similar_products({"product_id": "B09CGB6VRR", "cheaper_only": true, "limit": 10})
search_products({"query": "soundcore q30", "category": "Headphones & Earbuds", "max_price": 120, "limit": 4})
```

## Answer (11.9 s)

The closest cheaper match is the **Sony WH-XB910N (Renewed)** at **$149.95**—the same Extra Bass model for **$98.05 less** than the [$248.00 reference listing (B09CGB6VRR)](https://www.amazon.com/dp/B09CGB6VRR).

| Alternative | Catalog price | Savings | Rating | Why pick it |
|---|---:|---:|---:|---|
| [Sony WH-XB910N Renewed (B09TQZ7GZ1)](https://www.amazon.com/dp/B09TQZ7GZ1) | $149.95 | $98.05 | 4.4/5 (260 reviews) | Same model, if you’re comfortable buying renewed |
| [Sony WH-XB910NB.CE7 Onyx Black (B09FKG4PP3)](https://www.amazon.com/dp/B09FKG4PP3) | $162.80 | $85.20 | 4.5/5 (2,874 reviews) | Same model family; listing isn’t labeled Renewed |
| [Sony WH-CH710N (B086LLYK4S)](https://www.amazon.com/dp/B086LLYK4S) | $143.80 | $104.20 | 4.4/5 (6,418 reviews) | Wireless over-ear noise cancellation without the Extra Bass branding |
| [Soundcore Life Q30 Renewed (B08NP4CBBM)](https://www.amazon.com/dp/B08NP4CBBM) | $65.99 | $182.01 | 4.5/5 (1,390 reviews) | Lowest-priced option here with active noise cancellation and app EQ |

If you want to keep Sony’s **Extra Bass**, stick with one of the first two. If **price** matters most, go with the Life Q30. Prices are from the catalog snapshot, so check the live listing before buying.
