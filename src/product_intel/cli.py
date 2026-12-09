"""Agent CLI (spec 01 §7): interactive chat, one question, or the spreadsheet batch."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from product_intel.graph.state import PairResult, PairStatus
from product_intel.graph.workflow import build_graph, run_config, sqlite_checkpointer

DIM, BOLD, GREEN, RED, RESET = "\033[2m", "\033[1m", "\033[32m", "\033[31m", "\033[0m"
TOO_MANY_STEPS = "The agent took too many steps; try a more specific request."


def _style(text: str, *codes: str) -> str:
    return "".join(codes) + text + RESET if sys.stdout.isatty() else text


def _short_args(args: dict[str, Any]) -> str:
    parts = []
    for key, value in args.items():
        text = repr(value)
        parts.append(f"{key}={text if len(text) <= 40 else text[:37] + '...'}")
    return ", ".join(parts)


def _show_update(update: dict[str, Any]) -> list[AIMessage]:
    """Print tool calls and tool errors; return the final answers to print."""
    answers = []
    for node, change in update.items():
        for message in (change or {}).get("messages", []):
            if isinstance(message, AIMessage) and message.tool_calls:
                for call in message.tool_calls:
                    print(_style(f"  → {call['name']}({_short_args(call['args'])})", DIM))
            elif isinstance(message, ToolMessage) and '"ok": false' in str(message.content)[:20]:
                print(_style(f"  ✗ {message.name} returned an error", DIM))
            elif isinstance(message, AIMessage) and node in ("agent", "report_results"):
                answers.append(message)
    return answers


def _show_progress(event: dict[str, Any]) -> None:
    status = event.get("status")
    if status == "started":
        return
    prefix = f"  [{event['index']}/{event['total']}] row {event['pair']}"
    if status == PairStatus.SUCCESS:
        print(_style(f"{prefix} ✓ {event.get('pdf_path')}", GREEN))
    else:
        print(_style(f"{prefix} ✗ {event.get('message')}", RED))


async def _turn(graph, text: str, thread_id: str) -> dict[str, Any]:
    """Send one user message; stream tool calls and progress; print the answer."""
    try:
        async for mode, chunk in graph.astream(
            {"messages": [HumanMessage(text)]},
            run_config(thread_id),
            stream_mode=["updates", "custom"],
        ):
            if mode == "custom":
                _show_progress(chunk)
            else:
                for answer in _show_update(chunk):
                    print("\n" + answer.text + "\n")
    except GraphRecursionError:
        print(TOO_MANY_STEPS)
    state = await graph.aget_state(run_config(thread_id))
    return state.values


async def _chat(thread_id: str | None) -> int:
    thread_id = thread_id or uuid.uuid4().hex[:12]
    async with sqlite_checkpointer() as saver:
        graph = build_graph(checkpointer=saver)
        print(_style("Amazon Product Intelligence Agent", BOLD))
        print(
            _style(
                f"Session {thread_id} (resume with --thread {thread_id}). Type exit to quit.", DIM
            )
        )
        while True:
            try:
                text = (await asyncio.to_thread(input, "\nyou> ")).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if text.lower() in {"exit", "quit"}:
                return 0
            if text:
                await _turn(graph, text, thread_id)


async def _ask(question: str, thread_id: str | None) -> int:
    async with sqlite_checkpointer() as saver:
        graph = build_graph(checkpointer=saver)
        await _turn(graph, question, thread_id or uuid.uuid4().hex[:12])
    return 0


async def _sheet(currency: str | None) -> int:
    message = "Compare the product pairs in the Google Sheet"
    if currency:
        message += f" in {currency.upper()}"
    async with sqlite_checkpointer() as saver:
        graph = build_graph(checkpointer=saver)
        values = await _turn(graph, message, uuid.uuid4().hex[:12])
    results = [PairResult.model_validate(r) for r in values.get("pair_results", [])]
    pairs = [r for r in results if r.status != PairStatus.SKIPPED]
    if not results or (pairs and all(r.status == PairStatus.FAILED for r in pairs)):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="product-intel", description="Amazon Product Intelligence Agent"
    )
    parser.add_argument("--thread", help="resume an earlier conversation by its session id")
    parser.add_argument("-v", "--verbose", action="store_true", help="log tool calls and timings")
    sub = parser.add_subparsers(dest="command")
    ask = sub.add_parser("ask", help="ask one question and exit")
    ask.add_argument("question")
    sheet = sub.add_parser("sheet", help="compare every product pair in the Google Sheet")
    sheet.add_argument("--currency", help="also show prices in this currency, e.g. COP")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        if args.command == "ask":
            return asyncio.run(_ask(args.question, args.thread))
        if args.command == "sheet":
            return asyncio.run(_sheet(args.currency))
        return asyncio.run(_chat(args.thread))
    except KeyboardInterrupt:
        return 130
