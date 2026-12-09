"""`get_product_comparison_pairs`: the agent's only view of the Google Sheet (spec 03 §5.3)."""

from __future__ import annotations

import logging
import time
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from product_intel.errors import ToolError
from product_intel.integrations.google_sheets_mcp import McpSheetPairSource, PairSource
from product_intel.models import ComparisonPairsResult, CurrencyCode
from product_intel.tools.envelope import error_envelope, validation_error_handler

log = logging.getLogger("product_intel.tools.comparison_pairs")

TOOL_NAME = "get_product_comparison_pairs"
DESCRIPTION = (
    "Reads the configured Google Sheet of product ID pairs and starts the batch comparison: "
    "one PDF report per row is generated automatically. Use when the user asks to compare the "
    "products in the spreadsheet / Google Sheet. Call it alone, not together with other tools."
)


class GetComparisonPairsInput(BaseModel):
    currency: CurrencyCode | None = Field(
        None, description="Optional ISO 4217 code to show prices in, e.g. 'COP'."
    )


def get_pair_source() -> PairSource:
    """Where pairs come from. Tests and offline demos replace this function."""
    return McpSheetPairSource()


def summarise(result: ComparisonPairsResult) -> str:
    n = len(result.pairs)
    text = f"Loaded {n} valid pair{'s' if n != 1 else ''}"
    if result.invalid_rows:
        k = len(result.invalid_rows)
        details = ", ".join(f"row {r.row_number} {r.reason}" for r in result.invalid_rows[:10])
        more = f", +{k - 10} more" if k > 10 else ""
        text += f" ({k} invalid row{'s' if k != 1 else ''}: {details}{more})"
    if n:
        return text + ". Reports will be generated automatically."
    return text + ". There is nothing to compare."


@tool(
    TOOL_NAME,
    description=DESCRIPTION,
    args_schema=GetComparisonPairsInput,
    response_format="content_and_artifact",
)
async def get_product_comparison_pairs(
    currency: str | None = None,
) -> tuple[str, dict[str, Any] | None]:
    started = time.perf_counter()
    try:
        result = await get_pair_source().get_pairs()
    except Exception as exc:  # the tool never raises (spec 04 §1)
        code = exc.code if isinstance(exc, ToolError) else "INTERNAL"
        log.info(
            "%s currency=%s error=%s %.0fms",
            TOOL_NAME,
            currency,
            code,
            (time.perf_counter() - started) * 1000,
        )
        return error_envelope(exc), None
    log.info(
        "%s currency=%s ok pairs=%d invalid=%d %.0fms",
        TOOL_NAME,
        currency,
        len(result.pairs),
        len(result.invalid_rows),
        (time.perf_counter() - started) * 1000,
    )
    return summarise(result), {"pairs_result": result.model_dump(), "currency": currency}


get_product_comparison_pairs.handle_validation_error = validation_error_handler
