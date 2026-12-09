"""Turn a typed service function into a LangChain tool that never raises (spec 04 §1, §3, §7)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from product_intel.errors import ToolError
from product_intel.tools.envelope import error_envelope, ok_envelope, validation_error_handler

log = logging.getLogger("product_intel.tools")

MAX_TITLE_CHARS = 200  # tool output only; never in the database or the PDF


def shorten_titles(data: Any) -> Any:
    """Cut every "title" string to MAX_TITLE_CHARS, recursively."""
    if isinstance(data, dict):
        out = {}
        for key, value in data.items():
            if key == "title" and isinstance(value, str) and len(value) > MAX_TITLE_CHARS:
                value = value[: MAX_TITLE_CHARS - 1] + "…"
            out[key] = shorten_titles(value)
        return out
    if isinstance(data, list):
        return [shorten_titles(v) for v in data]
    return data


def _short_args(params: BaseModel) -> str:
    parts = []
    for key, value in params.model_dump(exclude_none=True, exclude_defaults=True).items():
        text = repr(value)
        parts.append(f"{key}={text[:40] + '…' if len(text) > 40 else text}")
    return " ".join(parts)


def build_tool(
    name: str,
    description: str,
    args_schema: type[BaseModel],
    service: Callable[[Any], BaseModel],
    *,
    notes: Callable[[Any, Any], list[str]] | None = None,
) -> StructuredTool:
    """`service(params) -> output model`; `notes(params, output) -> caveats for the LLM`."""

    def run(**kwargs: Any) -> str:
        started = time.perf_counter()
        params = None
        try:
            params = args_schema.model_validate(kwargs)
            output = service(params)
            data = shorten_titles(output.model_dump(mode="json", exclude_none=True))
            result = ok_envelope(data, notes(params, output) if notes else None)
            status = "ok"
        except Exception as exc:  # the tool never raises
            result = error_envelope(exc)
            status = str(exc.code) if isinstance(exc, ToolError) else type(exc).__name__
        log.info(
            "%s %s %s %.0fms",
            name,
            _short_args(params) if params else "",
            status,
            (time.perf_counter() - started) * 1000,
        )
        return result

    return StructuredTool.from_function(
        func=run,
        name=name,
        description=description,
        args_schema=args_schema,
        handle_validation_error=validation_error_handler,
    )
