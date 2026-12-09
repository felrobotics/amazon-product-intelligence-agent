"""MCP plumbing with fake MCP tools: tool choice, arguments, response shapes, errors."""

import json

import httpx
import pytest
from langchain_core.tools import StructuredTool, ToolException

from product_intel.config import Settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.integrations import google_sheets_mcp as gsm

VALUES = [["product_id_1", "product_id_2"], ["B0ABC12345", "B0DEF67890"]]


def fake_tool(name="get_values", props=None, result=None, calls=None, error=None):
    props = (
        props
        if props is not None
        else {"spreadsheetId": {"type": "string"}, "range": {"type": "string"}}
    )

    async def run(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        if error:
            raise error
        return result if result is not None else ([{"type": "text", "text": "{}"}], None)

    return StructuredTool.from_function(
        coroutine=run,
        name=name,
        description="fake",
        args_schema={"type": "object", "properties": props},
        response_format="content_and_artifact",
    )


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["list_sheets", "read_values", "get_values"], "get_values"),  # 'get' beats 'read'
        (["list_sheets", "sheets_values_read"], "sheets_values_read"),
        (["spreadsheets.values.get", "x"], "spreadsheets.values.get"),
    ],
)
def test_resolve_read_tool_by_name(names, expected):
    tools = [fake_tool(n) for n in names]
    assert gsm.resolve_read_tool(tools).name == expected


def test_resolve_read_tool_prefers_configured_name():
    tools = [fake_tool("get_values"), fake_tool("custom_reader")]
    assert gsm.resolve_read_tool(tools, "custom_reader").name == "custom_reader"
    with pytest.raises(ToolError) as exc:
        gsm.resolve_read_tool(tools, "nope")
    assert exc.value.code == ErrorCode.MCP_ERROR and "custom_reader" in exc.value.hint


def test_resolve_read_tool_lists_names_when_nothing_matches():
    with pytest.raises(ToolError) as exc:
        gsm.resolve_read_tool([fake_tool("list_sheets"), fake_tool("create_sheet")])
    assert exc.value.code == ErrorCode.MCP_ERROR
    assert "create_sheet, list_sheets" in exc.value.hint


@pytest.mark.parametrize(
    ("props", "expected"),
    [
        (
            {"spreadsheetId": {"type": "string"}, "range": {"type": "string"}},
            {"spreadsheetId": "S", "range": "'C'!A1:B"},
        ),
        (
            {"spreadsheet_id": {"type": "string"}, "ranges": {"type": "array"}},
            {"spreadsheet_id": "S", "ranges": ["'C'!A1:B"]},
        ),
        (
            {"spreadsheetId": {"type": "string"}, "a1Range": {"type": "string"}},
            {"spreadsheetId": "S", "a1Range": "'C'!A1:B"},
        ),
    ],
)
def test_build_read_args(props, expected):
    assert gsm.build_read_args(fake_tool(props=props), "S", "'C'!A1:B") == expected


def test_build_read_args_unknown_schema():
    with pytest.raises(ToolError) as exc:
        gsm.build_read_args(fake_tool(props={"id": {"type": "string"}}), "S", "R")
    assert exc.value.code == ErrorCode.MCP_ERROR and "['id']" in exc.value.message


@pytest.mark.parametrize(
    ("content", "artifact"),
    [
        ([{"type": "text", "text": json.dumps({"values": VALUES})}], None),
        (
            [
                {
                    "type": "text",
                    "text": json.dumps({"range": "x", "majorDimension": "ROWS", "values": VALUES}),
                }
            ],
            None,
        ),
        ([{"type": "text", "text": json.dumps({"valueRanges": [{"values": VALUES}]})}], None),
        (json.dumps(VALUES), None),
        ([{"type": "text", "text": "Read 2 rows"}], {"structured_content": {"values": VALUES}}),
        ([{"type": "text", "text": json.dumps({"result": {"values": VALUES}})}], None),
    ],
)
def test_normalise_values_accepts_common_shapes(content, artifact):
    assert gsm.normalise_values(content, artifact) == VALUES


def test_normalise_values_empty_sheet_and_numbers():
    assert gsm.normalise_values(json.dumps({"values": []})) == []
    # The Sheets API leaves out "values" when the range is empty.
    assert gsm.normalise_values("ok", {"structured_content": {"range": "'C'!A1:B1000"}}) == []
    assert gsm.normalise_values(json.dumps({"values": [[1, None]]})) == [["1", ""]]


def test_normalise_values_rejects_unknown_text():
    with pytest.raises(ToolError) as exc:
        gsm.normalise_values([{"type": "text", "text": "hello there"}])
    assert exc.value.code == ErrorCode.MCP_ERROR and "hello there" in exc.value.hint


async def test_call_read_values_end_to_end_with_fake_tool():
    calls = []
    tool = fake_tool(
        result=([{"type": "text", "text": json.dumps({"values": VALUES})}], None), calls=calls
    )
    assert await gsm.call_read_values(tool, "S", "'Comparisons'!A1:B") == VALUES
    assert calls == [{"spreadsheetId": "S", "range": "'Comparisons'!A1:B"}]


async def test_mcp_source_wraps_failures_as_mcp_error(monkeypatch):
    class FakeClient:
        async def get_tools(self, server_name=None):
            return [fake_tool(error=ToolException("403 PERMISSION_DENIED"))]

    monkeypatch.setattr(gsm, "build_mcp_client", lambda settings: FakeClient())
    source = gsm.McpSheetPairSource(Settings(_env_file=None, google_sheets_spreadsheet_id="S"))
    with pytest.raises(ToolError) as exc:
        await source.get_pairs()
    assert exc.value.code == ErrorCode.MCP_ERROR
    assert "PERMISSION_DENIED" in exc.value.message


async def test_mcp_source_reads_and_parses(monkeypatch):
    calls = []

    class FakeClient:
        async def get_tools(self, server_name=None):
            assert server_name == gsm.SERVER_NAME
            return [fake_tool(result=(json.dumps({"values": VALUES}), None), calls=calls)]

    monkeypatch.setattr(gsm, "build_mcp_client", lambda settings: FakeClient())
    settings = Settings(
        _env_file=None, google_sheets_spreadsheet_id="S", google_sheets_worksheet="My 'Pairs'"
    )
    result = await gsm.McpSheetPairSource(settings).get_pairs()
    assert [p.product_id_1 for p in result.pairs] == ["B0ABC12345"]
    assert calls[0]["range"] == "'My ''Pairs'''!A1:B"  # quotes in sheet names are doubled


def test_mcp_source_needs_spreadsheet_id():
    with pytest.raises(ToolError) as exc:
        gsm.McpSheetPairSource(Settings(_env_file=None, google_sheets_spreadsheet_id=None))
    assert exc.value.code == ErrorCode.CONFIG_MISSING


async def test_static_source():
    result = await gsm.StaticPairSource(VALUES).get_pairs()
    assert len(result.pairs) == 1


def _http_error(status: int) -> BaseExceptionGroup:
    request = httpx.Request("POST", "https://sheetsmcp.googleapis.com/mcp/v1")
    response = httpx.Response(status, request=request)
    err = httpx.HTTPStatusError(f"{status}", request=request, response=response)
    return BaseExceptionGroup("unhandled errors in a TaskGroup", [err])


def test_403_hint_points_to_enabling_the_api_in_the_right_project(tmp_path):
    secrets = tmp_path / "client.json"
    secrets.write_text(
        json.dumps({"installed": {"client_id": "12345-abc.apps.googleusercontent.com"}})
    )
    settings = Settings(_env_file=None, google_oauth_client_secrets_path=secrets)
    err = gsm.describe_mcp_failure(_http_error(403), settings)
    assert err.code == ErrorCode.MCP_ERROR and "403" in err.message
    assert "sheetsmcp.googleapis.com/overview?project=12345" in err.hint


def test_401_hint_says_sign_in_again():
    err = gsm.describe_mcp_failure(_http_error(401), Settings(_env_file=None))
    assert "sign in again" in err.hint


def test_other_failures_name_the_cause():
    err = gsm.describe_mcp_failure(ConnectionError("dns failed"), Settings(_env_file=None))
    assert "ConnectionError: dns failed" in err.message


async def test_missing_worksheet_names_the_tabs_that_exist(monkeypatch):
    spreadsheet = {
        "content": {"properties": {"title": "x"}, "sheets": [{"properties": {"title": "Sheet1"}}]}
    }
    read = fake_tool(error=ToolException("Unable to parse range: 'Comparisons'!A1:B"))
    info = fake_tool(
        name="get_spreadsheet",
        props={"spreadsheetId": {"type": "string"}},
        result=("ok", {"structured_content": spreadsheet}),
    )

    class FakeClient:
        async def get_tools(self, server_name=None):
            return [read, info]

    monkeypatch.setattr(gsm, "build_mcp_client", lambda settings: FakeClient())
    source = gsm.McpSheetPairSource(Settings(_env_file=None, google_sheets_spreadsheet_id="S"))
    with pytest.raises(ToolError) as exc:
        await source.get_pairs()
    assert exc.value.code == ErrorCode.SHEET_FORMAT
    assert "'Comparisons'" in exc.value.message and "'Sheet1'" in exc.value.message
    assert "GOOGLE_SHEETS_WORKSHEET" in exc.value.hint
