"""Comparison pairs from Google Sheets through Google's hosted Sheets MCP server (spec 03 §5)."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, Protocol

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

from product_intel.config import Settings, get_settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.integrations.google_oauth import get_access_token
from product_intel.models import (
    PRODUCT_ID_RE,
    ComparisonPair,
    ComparisonPairsResult,
    InvalidRow,
)

log = logging.getLogger("product_intel.integrations.google_sheets_mcp")

SERVER_NAME = "google_sheets"
EXPECTED_HEADER = ["product_id_1", "product_id_2"]
SPREADSHEET_KEYS = ("spreadsheetId", "spreadsheet_id", "spreadsheetID", "spreadsheet")
RANGE_KEYS = ("range", "ranges", "a1Range", "a1_range", "range_name")


# --- Parsing (pure) ---------------------------------------------------------------------------


def _cell(row: list[Any], i: int) -> str:
    return str(row[i]).strip() if i < len(row) and row[i] is not None else ""


def parse_pairs(
    values: list[list[Any]], *, spreadsheet_id: str, worksheet: str
) -> ComparisonPairsResult:
    """Apply the spreadsheet contract (spec 03 §2–§3) to raw sheet values from A1:B."""
    header = [_cell(values[0], i).lower() for i in range(2)] if values else []
    if header != EXPECTED_HEADER:
        found = [_cell(values[0], i) for i in range(len(values[0]))] if values else []
        raise ToolError(
            ErrorCode.SHEET_FORMAT,
            f"Worksheet '{worksheet}' must start with the header "
            f"{EXPECTED_HEADER}, but row 1 is {found or 'empty'}.",
            hint="Put product_id_1 in A1 and product_id_2 in B1.",
        )

    pairs: list[ComparisonPair] = []
    invalid: list[InvalidRow] = []
    for index, row in enumerate(values[1:], start=2):
        raw = [_cell(row, 0), _cell(row, 1)]
        if not any(raw):
            continue
        id1, id2 = (v.upper() for v in raw)
        reason = None
        if not id1 or not id2:
            reason = "missing_id"
        elif not (PRODUCT_ID_RE.match(id1) and PRODUCT_ID_RE.match(id2)):
            reason = "invalid_id_format"
        elif id1 == id2:
            reason = "same_product"
        if reason:
            invalid.append(InvalidRow(row_number=index, raw_values=raw, reason=reason))
        else:
            pairs.append(ComparisonPair(row_number=index, product_id_1=id1, product_id_2=id2))
    return ComparisonPairsResult(
        spreadsheet_id=spreadsheet_id, worksheet=worksheet, pairs=pairs, invalid_rows=invalid
    )


# --- MCP plumbing -----------------------------------------------------------------------------


def build_mcp_client(settings: Settings | None = None, *, interactive: bool = True):
    """A fresh client per call keeps the bearer token current."""
    settings = settings or get_settings()
    token = get_access_token(interactive=interactive)
    return MultiServerMCPClient(
        {
            SERVER_NAME: {
                "transport": "streamable_http",
                "url": settings.google_sheets_mcp_url,
                "headers": {"Authorization": f"Bearer {token}"},
            }
        },
        handle_tool_errors=False,  # raise, so failures become MCP_ERROR instead of text
    )


def resolve_read_tool(tools: list[BaseTool], configured: str | None = None) -> BaseTool:
    """The configured tool, or the first whose name has 'values' and 'get', then 'read'."""
    by_name = {t.name: t for t in tools}
    if configured:
        if configured in by_name:
            return by_name[configured]
        raise ToolError(
            ErrorCode.MCP_ERROR,
            f"GOOGLE_SHEETS_MCP_READ_TOOL={configured!r} is not a tool of the Sheets MCP server.",
            hint=f"Available tools: {', '.join(sorted(by_name)) or 'none'}.",
        )
    for verb in ("get", "read"):
        for t in tools:
            name = t.name.lower()
            if "values" in name and verb in name:
                return t
    raise ToolError(
        ErrorCode.MCP_ERROR,
        "No tool that reads cell values was found on the Sheets MCP server.",
        hint=f"Set GOOGLE_SHEETS_MCP_READ_TOOL to one of: {', '.join(sorted(by_name)) or 'none'}.",
    )


def schema_properties(tool: BaseTool) -> dict[str, Any]:
    schema = tool.args_schema
    if isinstance(schema, dict):
        return schema.get("properties", {}) or {}
    if schema is not None and hasattr(schema, "model_json_schema"):
        return schema.model_json_schema().get("properties", {}) or {}
    return {}


def build_read_args(tool: BaseTool, spreadsheet_id: str, range_: str) -> dict[str, Any]:
    props = schema_properties(tool)
    sid_key = next((k for k in SPREADSHEET_KEYS if k in props), None)
    range_key = next((k for k in RANGE_KEYS if k in props), None)
    if sid_key is None or range_key is None:
        raise ToolError(
            ErrorCode.MCP_ERROR,
            f"Cannot tell how to call MCP tool {tool.name!r}: its arguments are "
            f"{sorted(props) or 'unknown'}.",
            hint="Record the tool schema in spec 03 Appendix A and adapt build_read_args.",
        )
    wants_list = props[range_key].get("type") == "array" or range_key == "ranges"
    return {sid_key: spreadsheet_id, range_key: [range_] if wants_list else range_}


def _find_values(obj: Any) -> list[list[Any]] | None:
    """Find the cell grid in a Sheets-API-like response, however it is wrapped."""
    if isinstance(obj, list):
        if all(isinstance(r, list) for r in obj):
            return obj
        for item in obj:
            found = _find_values(item)
            if found is not None:
                return found
        return None
    if isinstance(obj, dict):
        if isinstance(obj.get("values"), list):
            return _find_values(obj["values"]) or []
        if "range" in obj and "values" not in obj:
            return []  # a ValueRange for an empty range has no "values" key
        for key in ("valueRanges", "value_ranges", "result", "data", "structuredContent"):
            if key in obj:
                found = _find_values(obj[key])
                if found is not None:
                    return found
        return None
    if isinstance(obj, str):
        try:
            return _find_values(json.loads(obj))
        except json.JSONDecodeError:
            return None
    return None


def normalise_values(content: Any, artifact: Any = None) -> list[list[str]]:
    """Turn an MCP tool result (structured content, JSON text blocks or a string) into rows."""
    candidates: list[Any] = []
    structured = getattr(artifact, "structured_content", None)
    if structured is None and isinstance(artifact, dict):
        structured = artifact.get("structured_content")
    if structured is not None:
        candidates.append(structured)
    if isinstance(content, list):
        candidates.extend(
            block.get("text") if isinstance(block, dict) and "text" in block else block
            for block in content
        )
    else:
        candidates.append(content)

    for candidate in candidates:
        values = _find_values(candidate)
        if values is not None:
            return [["" if c is None else str(c) for c in row] for row in values]
    snippet = str(content)[:300]
    raise ToolError(
        ErrorCode.MCP_ERROR,
        "The Sheets MCP server answered in an unexpected format.",
        hint=f"Response started with: {snippet}",
    )


async def call_read_values(tool: BaseTool, spreadsheet_id: str, range_: str) -> list[list[str]]:
    """The only place that knows the server's argument and response shapes."""
    args = build_read_args(tool, spreadsheet_id, range_)
    message = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "args": args, "id": f"read-{uuid.uuid4().hex}"}
    )
    if isinstance(message, ToolMessage):
        if message.status == "error":
            raise ToolError(ErrorCode.MCP_ERROR, f"Sheets MCP tool failed: {message.content}")
        return normalise_values(message.content, message.artifact)
    return normalise_values(message)


# --- Errors -----------------------------------------------------------------------------------


def _leaf_exceptions(exc: BaseException) -> list[BaseException]:
    """Unwrap the ExceptionGroups that anyio task groups raise."""
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for sub in exc.exceptions for leaf in _leaf_exceptions(sub)]
    return [exc]


def _project_number(settings: Settings) -> str | None:
    """The GCP project number is the prefix of the OAuth client ID ("<number>-xxx.apps...")."""
    try:
        path = settings.resolve(settings.google_oauth_client_secrets_path)
        data = json.loads(path.read_text())
        client_id = next(iter(data.values()))["client_id"]
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return None
    number = client_id.split("-", 1)[0]
    return number if number.isdigit() else None


def describe_mcp_failure(exc: BaseException, settings: Settings) -> ToolError:
    """Turn a transport/HTTP failure into an MCP_ERROR with a useful hint."""
    leaves = _leaf_exceptions(exc)
    status = next(
        (e.response.status_code for e in leaves if isinstance(e, httpx.HTTPStatusError)), None
    )
    first = leaves[0]
    if status == 401:
        return ToolError(
            ErrorCode.MCP_ERROR,
            "The Sheets MCP server rejected the Google sign-in (HTTP 401).",
            hint=(
                f"Delete {settings.google_oauth_token_path} and run `just mcp-tools` "
                "to sign in again."
            ),
        )
    if status == 403:
        project = _project_number(settings)
        enable = (
            "https://console.developers.google.com/apis/api/sheetsmcp.googleapis.com/overview"
            + (f"?project={project}" if project else "")
        )
        return ToolError(
            ErrorCode.MCP_ERROR,
            "The Sheets MCP server refused access (HTTP 403).",
            hint=(
                "Usually the Sheets MCP API is not enabled in your Google Cloud project: "
                f"enable it at {enable} and retry after a minute. "
                "Otherwise check that your Google account can open the sheet."
            ),
        )
    detail = f"HTTP {status}" if status else f"{type(first).__name__}: {first}"
    return ToolError(
        ErrorCode.MCP_ERROR,
        f"Could not reach the Google Sheet through MCP ({detail}).",
        hint="Check the network, the Google sign-in (`just mcp-tools`) and the sheet ID.",
    )


# --- Pair sources -----------------------------------------------------------------------------


class PairSource(Protocol):
    async def get_pairs(self) -> ComparisonPairsResult: ...


class StaticPairSource:
    """Fed raw sheet values; for tests and offline demos."""

    def __init__(
        self,
        values: list[list[Any]],
        *,
        spreadsheet_id: str = "static",
        worksheet: str = "Comparisons",
    ) -> None:
        self.values = values
        self.spreadsheet_id = spreadsheet_id
        self.worksheet = worksheet

    async def get_pairs(self) -> ComparisonPairsResult:
        return parse_pairs(
            self.values, spreadsheet_id=self.spreadsheet_id, worksheet=self.worksheet
        )


class McpSheetPairSource:
    """Reads `'{worksheet}'!A1:B` from the configured spreadsheet through the MCP server."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.google_sheets_spreadsheet_id:
            raise ToolError(
                ErrorCode.CONFIG_MISSING,
                "No Google Sheet is configured.",
                hint="Set GOOGLE_SHEETS_SPREADSHEET_ID in .env to the ID in the sheet's URL.",
            )
        self.spreadsheet_id = self.settings.google_sheets_spreadsheet_id
        self.worksheet = self.settings.google_sheets_worksheet

    @property
    def range(self) -> str:
        return f"'{self.worksheet.replace(chr(39), chr(39) * 2)}'!A1:B"

    async def get_pairs(self) -> ComparisonPairsResult:
        try:
            # The OAuth flow may block on a browser consent: keep it off the event loop.
            client = await asyncio.to_thread(build_mcp_client, self.settings)
            tools = await client.get_tools(server_name=SERVER_NAME)
            tool = resolve_read_tool(tools, self.settings.google_sheets_mcp_read_tool)
            try:
                values = await call_read_values(tool, self.spreadsheet_id, self.range)
            except ToolException as exc:
                if "unable to parse range" in str(exc).lower():
                    raise await self._worksheet_not_found(tools) from exc
                raise
        except ToolError:
            raise
        except Exception as exc:
            log.debug("Sheets MCP call failed", exc_info=exc)
            raise describe_mcp_failure(exc, self.settings) from exc
        return parse_pairs(values, spreadsheet_id=self.spreadsheet_id, worksheet=self.worksheet)

    async def _worksheet_not_found(self, tools: list[BaseTool]) -> ToolError:
        tabs = await list_worksheets(tools, self.spreadsheet_id)
        found = f" The spreadsheet has: {', '.join(repr(t) for t in tabs)}." if tabs else ""
        return ToolError(
            ErrorCode.SHEET_FORMAT,
            f"The spreadsheet has no worksheet (tab) named {self.worksheet!r}.{found}",
            hint=(
                f"Rename the tab to {self.worksheet!r}, or set GOOGLE_SHEETS_WORKSHEET in .env "
                "to the tab's name."
            ),
        )


async def list_worksheets(tools: list[BaseTool], spreadsheet_id: str) -> list[str]:
    """Tab names, through the server's get_spreadsheet tool. Best effort: [] on any failure."""
    tool = next((t for t in tools if t.name == "get_spreadsheet"), None)
    if tool is None:
        return []
    try:
        message = await tool.ainvoke(
            {
                "type": "tool_call",
                "name": tool.name,
                "args": {"spreadsheetId": spreadsheet_id},
                "id": f"tabs-{uuid.uuid4().hex}",
            }
        )
        data = getattr(getattr(message, "artifact", None), "structured_content", None)
        if data is None and isinstance(getattr(message, "artifact", None), dict):
            data = message.artifact.get("structured_content")
        if isinstance(data, dict) and "sheets" not in data:
            data = data.get("content", data)  # the server wraps the Spreadsheet in "content"
        return [s["properties"]["title"] for s in data["sheets"]]
    except Exception:  # only used to improve an error message
        log.debug("could not list worksheets", exc_info=True)
        return []
