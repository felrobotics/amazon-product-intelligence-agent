"""Run the demo scenarios of spec 09 §5 and record them in docs/demo/.

They use the full database, the real chat model, and the real external services, so each
full run costs a few cents and needs the keys from .env and the Google OAuth token.

Usage:
    just demo                 # every scenario
    just demo --only 8 9      # some of them (3 and 4 also run 2, and 6 also runs 5)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from product_intel import PROJECT_ROOT
from product_intel.config import get_settings
from product_intel.graph.state import PairStatus
from product_intel.graph.workflow import build_graph, run_config
from product_intel.integrations.google_sheets_mcp import StaticPairSource
from product_intel.tools import comparison_pairs

DEMO_DIR = PROJECT_ROOT / "docs" / "demo"
SONY, SOUNDCORE = "B09CGB6VRR", "B08NP4CBBM"  # Sony WH-XB910N, Soundcore Life Q30

# Scenario 7: sheet rows given locally, so the real sheet does not need broken rows.
BROKEN_SHEET = [
    ["product_id_1", "product_id_2"],
    [SONY, SOUNDCORE],
    ["B0ZZZZZZZZ", "B08GKWXRF4"],  # well-formed ID that is not in the catalog
    ["B094CLC7WK", ""],  # empty cell
]


@dataclass
class Turn:
    """What happened in one user message."""

    text: str
    calls: list[dict[str, Any]] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)
    progress: list[str] = field(default_factory=list)
    answer: str = ""
    seconds: float = 0.0
    pair_results: list[dict[str, Any]] = field(default_factory=list)

    def called(self, name: str) -> list[dict[str, Any]]:
        return [c["args"] for c in self.calls if c["name"] == name]


Check = Callable[[Turn, dict[str, Any]], tuple[bool, str]]


@dataclass
class Scenario:
    number: int
    slug: str
    title: str
    expected: str
    text: str | None  # None: not a chat turn (scenario 6 opens a PDF)
    check: Check
    thread: str | None = None  # scenarios with the same thread share the conversation
    needs: int | None = None  # scenario that must run first
    sheet: list[list[str]] | None = None  # local sheet rows instead of the Google Sheet


def _ok(condition: bool, good: str, bad: str) -> tuple[bool, str]:
    return (True, good) if condition else (False, bad)


def _within_budget(args: dict[str, Any], budget: float) -> bool:
    """ "Under $100" may come out as 100 or 99.99: both are a correct reading."""
    return budget - 1 <= (args.get("max_price") or 0) <= budget


def check_search(t: Turn, _: dict) -> tuple[bool, str]:
    hits = [
        a
        for a in t.called("search_products")
        if _within_budget(a, 100) and (a.get("min_rating") or 0) >= 4.5
    ]
    return _ok(
        bool(hits) and "B0" in t.answer,
        f"search_products({_json(hits[0]) if hits else ''}); the answer lists product IDs",
        f"no search_products call with max_price=100 and min_rating>=4.5: {t.calls}",
    )


def check_compare(t: Turn, _: dict) -> tuple[bool, str]:
    pairs = [{a.get("product_id_1"), a.get("product_id_2")} for a in t.called("compare_products")]
    text = t.answer.lower()
    return _ok(
        {SONY, SOUNDCORE} in pairs and "value" in text and "score" in text,
        "compare_products on both IDs; the answer names a winner and quotes value scores",
        f"compare_products calls {pairs}; value scores quoted: {'score' in text}",
    )


def check_convert(t: Turn, _: dict) -> tuple[bool, str]:
    cop = [a for a in t.called("convert_currency") if a.get("to_currency", "").upper() == "COP"]
    return _ok(
        bool(cop) and "COP" in t.answer,
        f"convert_currency({cop[0] if cop else ''}) from the earlier turn's product",
        f"no convert_currency to COP: {t.calls}",
    )


def check_web(t: Turn, _: dict) -> tuple[bool, str]:
    return _ok(
        bool(t.called("web_search")) and "http" in t.answer,
        "web_search; the answer cites URLs",
        f"web_search calls: {len(t.called('web_search'))}; URLs in answer: {'http' in t.answer}",
    )


def _statuses(t: Turn) -> Counter:
    return Counter(r["status"] for r in t.pair_results)


def check_sheet(t: Turn, ctx: dict) -> tuple[bool, str]:
    args = t.called("get_product_comparison_pairs")
    pdfs = [r["pdf_path"] for r in t.pair_results if r["status"] == PairStatus.SUCCESS]
    ctx["pdfs"] = pdfs
    good = (
        any(a.get("currency", "").upper() == "COP" for a in args)
        and pdfs
        and all(Path(p).is_file() for p in pdfs)
        and _statuses(t)[PairStatus.FAILED] == 0
    )
    return _ok(
        bool(good),
        f"get_product_comparison_pairs(currency='COP') then the batch: {len(pdfs)} PDF(s)",
        f"calls {args}; results {dict(_statuses(t))}",
    )


def check_pdf(_: Turn, ctx: dict) -> tuple[bool, str]:
    pdfs = ctx.get("pdfs") or []
    if not pdfs:
        return False, "scenario 5 produced no PDF"
    pdf = Path(pdfs[0])
    info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, check=True).stdout
    pages = int(next(line.split()[-1] for line in info.splitlines() if line.startswith("Pages")))
    text = subprocess.run(["pdftotext", pdf, "-"], capture_output=True, text=True).stdout
    sections = ["Summary", "Comparison", "Recommendation"]
    missing = [s for s in sections if s.lower() not in text.lower()]
    image = DEMO_DIR / "images" / "scenario-06-page-1.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    render = ["pdftoppm", "-r", "80", "-png", "-f", "1", "-l", "1", "-singlefile"]
    subprocess.run([*render, pdf, image.with_suffix("")], check=True)
    ctx["image"] = image
    return _ok(
        1 <= pages <= 2 and "COP" in text and not missing,
        f"{pdf.name}: {pages} page(s), COP prices shown, sections {', '.join(sections)} present",
        f"{pdf.name}: {pages} pages; COP shown: {'COP' in text}; missing sections: {missing}",
    )


def check_broken_sheet(t: Turn, _: dict) -> tuple[bool, str]:
    s = _statuses(t)
    want = {PairStatus.SUCCESS: 1, PairStatus.FAILED: 1, PairStatus.SKIPPED: 1}
    return _ok(
        all(s[k] == v for k, v in want.items()),
        "1 SUCCESS (PDF made), 1 FAILED (unknown ID), 1 SKIPPED (empty cell)",
        f"statuses {dict(s)}",
    )


def check_recommend(t: Turn, _: dict) -> tuple[bool, str]:
    args = t.called("recommend_products")
    budget = [a for a in args if _within_budget(a, 800)]
    return _ok(
        bool(budget) and "score" in t.answer.lower(),
        f"recommend_products({budget[0] if budget else ''}); the answer explains the scoring",
        f"recommend_products calls {args}",
    )


def check_similar(t: Turn, _: dict) -> tuple[bool, str]:
    hits = [
        a
        for a in t.called("find_similar_products")
        if a.get("product_id") == SONY and a.get("cheaper_only")
    ]
    return _ok(
        bool(hits),
        f"find_similar_products(product_id={SONY!r}, cheaper_only=True)",
        f"calls {t.calls}",
    )


def check_prices(t: Turn, _: dict) -> tuple[bool, str]:
    hits = [
        a
        for a in t.called("analyze_prices")
        if a.get("group_by") == "brand" and "median" in (a.get("statistics") or ["median"])
    ]
    return _ok(
        bool(hits),
        f"analyze_prices({hits[0] if hits else ''})",
        f"calls {t.calls}",
    )


def check_quality(t: Turn, _: dict) -> tuple[bool, str]:
    hits = [a for a in t.called("check_data_quality") if a.get("check_type") == "missing_price"]
    return _ok(
        bool(hits) and any(ch.isdigit() for ch in t.answer),
        "check_data_quality(check_type='missing_price'); the answer gives the count",
        f"calls {t.calls}",
    )


SCENARIOS = [
    Scenario(1, "search", "Search with filters",
             "`search_products` with query, max_price and min_rating; a table of results with IDs.",
             "Find wireless headphones under $100 with at least 4.5 stars", check_search),
    Scenario(2, "compare", "Compare two products",
             "`compare_products`; the answer names the overall winner and quotes the value scores.",
             f"Compare {SONY} and {SOUNDCORE}. Which is better value?", check_compare,
             thread="conversation"),
    Scenario(3, "memory-currency", "Conversation memory and currency",
             "Uses the conversation memory to find the product; "
             "`convert_currency` to COP, 0 decimals.",
             "How much is that first one in Colombian pesos?", check_convert,
             thread="conversation", needs=2),
    Scenario(4, "web-search", "Web search",
             "`web_search`; the answer cites URLs.",
             "Look up the official specs of that Sony headphone", check_web,
             thread="conversation", needs=2),
    Scenario(5, "sheet-batch", "Google Sheet batch in COP",
             "`get_product_comparison_pairs(currency=\"COP\")` → batch; "
             "one PDF per valid row; summary table.",
             "Compare the products in the Google Sheet in COP", check_sheet),
    Scenario(6, "open-pdf", "Open a PDF from scenario 5",
             "The layout follows spec 06 §4; the COP prices are shown.",
             None, check_pdf, needs=5),
    Scenario(7, "broken-sheet", "Sheet with an unknown ID and an empty cell",
             "Those rows are reported as FAILED / SKIPPED; the other rows still produce PDFs.",
             "Compare the products in the Google Sheet", check_broken_sheet, sheet=BROKEN_SHEET),
    Scenario(8, "recommend", "Recommendations under a budget",
             "`recommend_products`; the answer explains the scoring.",
             "Recommend 5 laptops under $800", check_recommend),
    Scenario(9, "cheaper-alternatives", "Cheaper alternatives",
             "`find_similar_products(cheaper_only=True)`.",
             f"Find cheaper alternatives to {SONY}", check_similar),
    Scenario(10, "price-analysis", "Price analysis by brand",
             "`analyze_prices(query=…, group_by=\"brand\", statistics=[\"median\",…])`.",
             "What's the median price of headphones by brand?", check_prices),
    Scenario(11, "data-quality", "Data quality",
             "`check_data_quality(\"missing_price\")`.",
             "How many products have no price?", check_quality),
]  # fmt: skip


async def run_turn(graph, text: str, thread_id: str) -> Turn:
    turn = Turn(text)
    start = time.perf_counter()
    async for mode, chunk in graph.astream(
        {"messages": [HumanMessage(text)]},
        run_config(thread_id),
        stream_mode=["updates", "custom"],
    ):
        if mode == "custom":
            if chunk.get("status") != "started":
                mark = "✓" if chunk["status"] == PairStatus.SUCCESS else "✗"
                detail = chunk.get("pdf_path") or chunk.get("message") or chunk["status"]
                turn.progress.append(
                    f"[{chunk['index']}/{chunk['total']}] row {chunk['pair']} {mark} {detail}"
                )
            continue
        for node, change in chunk.items():
            for msg in (change or {}).get("messages", []):
                if isinstance(msg, AIMessage) and msg.tool_calls:
                    turn.calls += [{"name": c["name"], "args": c["args"]} for c in msg.tool_calls]
                elif isinstance(msg, ToolMessage) and '"ok": false' in str(msg.content)[:20]:
                    turn.tool_errors.append(f"{msg.name}: {str(msg.content)[:300]}")
                elif isinstance(msg, AIMessage) and node in ("agent", "report_results"):
                    turn.answer = msg.text
    turn.seconds = time.perf_counter() - start
    state = await graph.aget_state(run_config(thread_id))
    turn.pair_results = state.values.get("pair_results", []) if "sheet" in text.lower() else []
    return turn


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _relative(text: str) -> str:
    return text.replace(str(PROJECT_ROOT) + "/", "")


def write_record(s: Scenario, turn: Turn | None, passed: bool, detail: str, ctx: dict) -> Path:
    model = get_settings().llm_model
    lines = [
        f"# Scenario {s.number}: {s.title}",
        "",
        f"Recorded {date.today().isoformat()} with `{model}` on the full database "
        "(`scripts/run_demo.py`).",
        "",
        f"**Expected:** {s.expected}",
        "",
        f"**Result:** {'PASS' if passed else 'FAIL'}: {_relative(detail)}",
        "",
    ]
    if s.thread and s.needs:
        lines += [f"Same conversation as scenario {s.needs}.", ""]
    if s.sheet:
        lines += ["Sheet rows (given locally instead of the Google Sheet):", "", "```text"]
        lines += [", ".join(c or "(empty)" for c in row) for row in s.sheet] + ["```", ""]
    if turn is None:
        image = ctx.get("image")
        if image:
            lines += [f"![First page]({image.relative_to(DEMO_DIR)})", ""]
    else:
        lines += ["## User", "", f"> {turn.text}", "", "## Tool calls", ""]
        if turn.calls:
            lines += ["```text"]
            lines += [f"{c['name']}({_json(c['args'])})" for c in turn.calls]
            lines += ["```", ""]
        else:
            lines += ["None.", ""]
        if turn.tool_errors:
            lines += ["Tool errors:", "", "```text", *turn.tool_errors, "```", ""]
        if turn.progress:
            lines += ["## Progress", "", "```text", *map(_relative, turn.progress), "```", ""]
        lines += [f"## Answer ({turn.seconds:.1f} s)", "", _relative(turn.answer.strip()), ""]
    path = DEMO_DIR / f"{s.number:02d}-{s.slug}.md"
    path.write_text("\n".join(lines))
    return path


def write_index(results: dict[int, tuple[bool, str, float]]) -> None:
    lines = [
        "# Demo scenarios",
        "",
        "The scenarios of spec 09 §5, run against the full database with the real model by "
        "`just demo`. Each file holds the user input, the tool calls, and the answer.",
        "",
        "| # | Scenario | Result | Time |",
        "| - | -------- | ------ | ---- |",
    ]
    for s in SCENARIOS:
        path = DEMO_DIR / f"{s.number:02d}-{s.slug}.md"
        if s.number in results:
            passed, _, seconds = results[s.number]
            result = "PASS" if passed else "FAIL"
            time_s = f"{seconds:.1f} s" if seconds else "—"
        elif path.is_file():  # recorded by an earlier, partial run
            text = path.read_text()
            result = "PASS" if "**Result:** PASS" in text else "FAIL"
            took = re.search(r"^## Answer \(([\d.]+ s)\)", text, re.M)
            time_s = took.group(1) if took else "—"
        else:
            result, time_s = "not run", "—"
        lines.append(f"| {s.number} | [{s.title}]({path.name}) | {result} | {time_s} |")
    (DEMO_DIR / "README.md").write_text("\n".join(lines) + "\n")


async def main(only: set[int]) -> int:
    wanted = {s.number for s in SCENARIOS} if not only else set(only)
    for s in SCENARIOS:  # add the scenarios that the wanted ones depend on
        if s.number in wanted and s.needs:
            wanted.add(s.needs)
    DEMO_DIR.mkdir(parents=True, exist_ok=True)

    graph = build_graph(checkpointer=InMemorySaver())
    real_source = comparison_pairs.get_pair_source
    ctx: dict[str, Any] = {}
    results: dict[int, tuple[bool, str, float]] = {}
    for s in SCENARIOS:
        if s.number not in wanted:
            continue
        print(f"\n[{s.number}] {s.title}")
        turn = None
        if s.text is not None:
            comparison_pairs.get_pair_source = (
                (lambda rows=s.sheet: StaticPairSource(rows)) if s.sheet else real_source
            )
            print(f"  you> {s.text}")
            turn = await run_turn(graph, s.text, s.thread or f"demo-{s.number}")
            for call in turn.calls:
                print(f"  → {call['name']}({json.dumps(call['args'], ensure_ascii=False)[:120]})")
        try:
            passed, detail = s.check(turn, ctx)
        except Exception as exc:  # noqa: BLE001 - a broken check is a failed scenario
            passed, detail = False, f"check raised {exc!r}"
        results[s.number] = (passed, detail, turn.seconds if turn else 0.0)
        path = write_record(s, turn, passed, detail, ctx)
        print(f"  {'PASS' if passed else 'FAIL'}: {_relative(detail)}  ({path.name})")
    comparison_pairs.get_pair_source = real_source

    write_index(results)
    failed = [n for n, (ok, _, _) in results.items() if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} scenarios passed. See docs/demo/.")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", type=int, nargs="+", default=[], help="scenario numbers")
    args = parser.parse_args()
    if shutil.which("pdftotext") is None:
        print("Scenario 6 needs poppler-utils (pdfinfo, pdftotext, pdftoppm).")
    sys.exit(asyncio.run(main(set(args.only))))
