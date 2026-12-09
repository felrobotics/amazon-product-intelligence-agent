# Scenario 4: Web search

Recorded 2026-12-09 with `openai:gpt-6.2-sol` on the full database (`scripts/run_demo.py`).

**Expected:** `web_search`; the answer cites URLs.

**Result:** PASS: web_search; the answer cites URLs

Same conversation as scenario 2.

## User

> Look up the official specs of that Sony headphone

## Tool calls

```text
web_search({"query": "Sony WH-XB910N official full specifications Sony USA WHXB910N battery weight driver Bluetooth LDAC"})
web_search({"query": "site:sony.com WH-XB910N Sony specifications 40 mm battery 30 50 10 minutes 4.5 hours Bluetooth 5.2 multipoint"})
web_search({"query": "Sony WH-XB910N helpguide specifications bluetooth 5.2 SBC AAC LDAC 50 hours 3.5 hours Sony"})
```

## Answer (17.8 s)

## Sony WH-XB910N EXTRA BASS (B09CGB6VRR): official specs

| Spec | Sony’s specification |
|---|---|
| Design | Closed-back, over-ear headphones with 40 mm dynamic drivers |
| Noise control | Active noise cancellation, Ambient Sound mode, and Adaptive Sound Control |
| Battery life | Up to **30 hours with noise cancellation on** or **50 hours with it off** (music playback) |
| Charging | About 3.5 hours for a full charge via USB; a 10-minute quick charge gives up to 4.5 hours of playback with an optional AC adapter |
| Bluetooth | Version 5.2, up to 10 m range, and multipoint connectivity |
| Audio codecs | SBC, AAC, and LDAC |
| Wired listening | 3.5 mm stereo input; works with the headphones powered off |
| Frequency response | 7 Hz–25 kHz (JEITA); over Bluetooth, 20 Hz–20 kHz at 44.1 kHz sampling or 20 Hz–40 kHz with LDAC at 96 kHz / 990 kbps |
| Weight | Approx. 252 g (8.89 oz) |
| Controls | Touch controls |

Sources: [Sony USA specifications](https://www.sony.com/electronics/support/wireless-headphones-bluetooth-headphones/wh-xb910n/specifications), [Sony full specifications](https://www.sony.com/za/electronics/headband-headphones/wh-xb910n/specifications), and [Sony product features](https://www.sony.com/za/electronics/headband-headphones/wh-xb910n).
