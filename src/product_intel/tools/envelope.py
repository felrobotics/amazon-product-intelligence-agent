"""The JSON result envelope the LLM sees (spec 04 §3 and §4)."""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, ValidationError

from product_intel.errors import ErrorCode, ToolError

log = logging.getLogger("product_intel.tools")


def ok_envelope(data: BaseModel | dict[str, Any], notes: list[str] | None = None) -> str:
    payload = (
        data.model_dump(mode="json", exclude_none=True) if isinstance(data, BaseModel) else data
    )
    out: dict[str, Any] = {"ok": True, "data": payload}
    if notes:
        out["notes"] = notes
    return json.dumps(out, ensure_ascii=False)


def error_envelope(exc: BaseException) -> str:
    """ToolError -> its code; ValidationError -> INVALID_INPUT; anything else -> INTERNAL."""
    if isinstance(exc, ToolError):
        error = exc.to_dict()
    elif isinstance(exc, ValidationError):
        fields = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()
        )
        error = {"code": str(ErrorCode.INVALID_INPUT), "message": f"Invalid input. {fields}"}
    else:
        log.error("internal tool error", exc_info=exc)  # traceback in the log, not to the LLM
        error = {"code": str(ErrorCode.INTERNAL), "message": "Internal error in the tool."}
    return json.dumps({"ok": False, "error": error}, ensure_ascii=False)


def validation_error_handler(exc: ValidationError) -> str:
    """For BaseTool.handle_validation_error: bad LLM arguments become INVALID_INPUT."""
    return error_envelope(exc)
