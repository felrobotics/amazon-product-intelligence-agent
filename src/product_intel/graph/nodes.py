"""Graph nodes (spec 08 §3): the model turn and the deterministic spreadsheet batch."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.messages.utils import count_tokens_approximately, trim_messages
from langgraph.config import get_stream_writer

from product_intel import PROJECT_ROOT
from product_intel.config import get_settings
from product_intel.errors import ToolError
from product_intel.graph.routing import latest_pairs_message, pairs_artifact
from product_intel.graph.state import PairResult, PairStatus
from product_intel.prompts.system_prompt import system_prompt
from product_intel.reporting.latex import generate_comparison_report
from product_intel.reporting.models import ComparisonNarrative, ReportRequest
from product_intel.reporting.narrative import write_narrative
from product_intel.tools.product_comparison import (
    CompareInput,
    ProductComparison,
    compare_products,
)

log = logging.getLogger("product_intel.graph.nodes")

MAX_HISTORY_TOKENS = 24_000
NarrativeWriter = Callable[[ProductComparison], Awaitable[tuple[ComparisonNarrative, list[str]]]]


def make_agent_node(model: BaseChatModel):
    """`model` already has the tools bound."""

    async def agent(state: dict) -> dict:
        history = trim_messages(
            state["messages"],
            max_tokens=MAX_HISTORY_TOKENS,
            strategy="last",
            start_on="human",
            include_system=False,
            token_counter=count_tokens_approximately,
        )
        reply = await model.ainvoke([SystemMessage(system_prompt()), *history])
        return {"messages": [reply]}

    return agent


def _relative(path: Path | str) -> str:
    p = Path(path)
    try:
        return str(p.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(p)


async def _process_one(
    pair: dict[str, Any], currency: str | None, writer: NarrativeWriter, output_dir: Path
) -> PairResult:
    base = {
        "row_number": pair["row_number"],
        "product_id_1": pair["product_id_1"],
        "product_id_2": pair["product_id_2"],
    }
    try:
        comparison = await asyncio.to_thread(
            compare_products,
            CompareInput(
                product_id_1=pair["product_id_1"],
                product_id_2=pair["product_id_2"],
                currency=currency,
            ),
        )
        narrative, warnings = await writer(comparison)
        report = await asyncio.to_thread(
            generate_comparison_report,
            ReportRequest(
                comparison=comparison,
                narrative=narrative,
                generated_at=datetime.now().astimezone(),
                output_dir=output_dir,
            ),
        )
        return PairResult(
            **base,
            status=PairStatus.SUCCESS,
            pdf_path=_relative(report.pdf_path),
            recommended=narrative.recommended,
            warnings=warnings + report.warnings,
        )
    except ToolError as exc:
        return PairResult(
            **base, status=PairStatus.FAILED, error_code=str(exc.code), message=exc.message
        )
    except Exception as exc:  # one bad row never stops the batch
        log.exception("row %s failed", pair["row_number"])
        return PairResult(
            **base,
            status=PairStatus.FAILED,
            error_code="INTERNAL",
            message=f"{type(exc).__name__}: {exc}",
        )


def make_process_pairs_node(writer: NarrativeWriter):
    async def process_pairs(state: dict) -> dict:
        artifact = pairs_artifact(latest_pairs_message(state["messages"])) or {}
        result = artifact.get("pairs_result") or {}
        currency = artifact.get("currency")
        settings = get_settings()
        output_dir = settings.resolve(settings.reports_dir)
        emit = get_stream_writer()

        rows: list[PairResult] = [
            PairResult(
                row_number=bad["row_number"],
                product_id_1=(bad["raw_values"] + ["", ""])[0],
                product_id_2=(bad["raw_values"] + ["", ""])[1],
                status=PairStatus.SKIPPED,
                message=bad["reason"],
            )
            for bad in result.get("invalid_rows", [])
        ]
        pairs = sorted(result.get("pairs", []), key=lambda p: p["row_number"])
        for i, pair in enumerate(pairs, start=1):
            emit({"pair": pair["row_number"], "index": i, "total": len(pairs), "status": "started"})
            outcome = await _process_one(pair, currency, writer, output_dir)
            rows.append(outcome)
            emit(
                {
                    "pair": outcome.row_number,
                    "index": i,
                    "total": len(pairs),
                    "status": outcome.status.value,
                    "pdf_path": outcome.pdf_path,
                    "message": outcome.message,
                }
            )
        rows.sort(key=lambda r: r.row_number)
        return {"pair_results": [r.model_dump(mode="json") for r in rows]}

    return process_pairs


def _cell(text: str | None) -> str:
    return (text or "—").replace("|", "\\|").replace("\n", " ")


def summarise_results(results: list[PairResult], worksheet: str) -> str:
    done = sum(r.status == PairStatus.SUCCESS for r in results)
    failed = sum(r.status == PairStatus.FAILED for r in results)
    skipped = sum(r.status == PairStatus.SKIPPED for r in results)
    lines = [
        f'Processed {len(results)} rows from "{worksheet}": {done} report'
        f"{'s' if done != 1 else ''} generated, {failed} failed, {skipped} skipped.",
        "",
        "| Row | Product 1 | Product 2 | Status | Report / Reason |",
        "| --- | --------- | --------- | ------ | --------------- |",
    ]
    symbol = {PairStatus.SUCCESS: "✓", PairStatus.FAILED: "✗", PairStatus.SKIPPED: "skipped"}
    for r in results:
        if r.status == PairStatus.SUCCESS:
            detail = r.pdf_path
        elif r.status == PairStatus.FAILED:
            detail = f"{r.error_code}: {r.message}"
        else:
            detail = r.message
        lines.append(
            f"| {r.row_number} | {_cell(r.product_id_1)} | {_cell(r.product_id_2)} | "
            f"{symbol[r.status]} | {_cell(detail)} |"
        )
    warned = sorted({w for r in results for w in r.warnings})
    if warned:
        lines += ["", "Warnings: " + "; ".join(warned)]
    return "\n".join(lines)


def report_results(state: dict) -> dict:
    results = [PairResult.model_validate(r) for r in state.get("pair_results", [])]
    artifact = pairs_artifact(latest_pairs_message(state["messages"])) or {}
    worksheet = (artifact.get("pairs_result") or {}).get("worksheet", "the sheet")
    return {"messages": [AIMessage(summarise_results(results, worksheet))]}


async def default_narrative_writer(c: ProductComparison):
    return await write_narrative(c)
