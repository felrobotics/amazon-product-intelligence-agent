"""Error codes shared by the tools and the database layer (spec 04 §4)."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS_CATEGORY = "AMBIGUOUS_CATEGORY"
    DB_UNAVAILABLE = "DB_UNAVAILABLE"
    CONFIG_MISSING = "CONFIG_MISSING"
    EXTERNAL_API_ERROR = "EXTERNAL_API_ERROR"  # currency, web search
    MCP_ERROR = "MCP_ERROR"
    SHEET_FORMAT = "SHEET_FORMAT"
    LATEX_ERROR = "LATEX_ERROR"
    INTERNAL = "INTERNAL"


class ToolError(Exception):
    def __init__(self, code: ErrorCode, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict[str, str]:
        out = {"code": str(self.code), "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        return out
