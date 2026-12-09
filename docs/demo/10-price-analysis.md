# Scenario 10: Price analysis by brand

Recorded 2026-12-09 with `openai:gpt-6.2-sol` on the full database (`scripts/run_demo.py`).

**Expected:** `analyze_prices(query=…, group_by="brand", statistics=["median",…])`.

**Result:** PASS: analyze_prices({'query': 'headphones', 'group_by': 'brand', 'statistics': ['count', 'median'], 'top_n': 15, 'min_group_size': 10})

## User

> What's the median price of headphones by brand?

## Tool calls

```text
analyze_prices({"query": "headphones", "group_by": "brand", "statistics": ["count", "median"], "top_n": 15, "min_group_size": 10})
```

## Answer (7.3 s)

Among listings with “headphones” in the title, the median price was **$146.00 for Sony**, **$67.47 for JBL**, and **$19.99 for JVC** in the 2023 Amazon catalog snapshot.

| Brand | Median price (USD) | Priced listings |
|---|---:|---:|
| Sony | $146.00 | 124 |
| KZ | $37.99 | 71 |
| Avantree | $59.99 | 70 |
| JBL | $67.47 | 66 |
| JVC | $19.99 | 62 |
| eKids | $29.99 | 58 |
| Philips | $44.44 | 41 |
| UrbanX | $18.58 | 37 |
| Audio-Technica | $99.00 | 35 |

These are the identifiable brands among the 15 largest catalog groups. The catalog infers brands from the first word of each title, so I omitted groups like “Open,” “Bone,” and “Wired.” Listings without prices were excluded.
