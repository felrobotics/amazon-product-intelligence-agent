"""The get_product_comparison_pairs tool (spec 03 §5.3, GS-05)."""

import json

import pytest
from langchain_core.messages import ToolMessage

from product_intel.config import Settings
from product_intel.integrations import google_sheets_mcp as gsm
from product_intel.integrations.google_sheets_mcp import StaticPairSource
from product_intel.tools import comparison_pairs as cp

VALUES = [
    ["product_id_1", "product_id_2"],
    ["B0ABC12345", "B0DEF67890"],
    ["B0GHI00001", "B0JKL00002"],
    ["B0MNO00003", ""],
]


def call(args):
    return {"type": "tool_call", "name": cp.TOOL_NAME, "args": args, "id": "call-1"}


@pytest.fixture
def static_source(monkeypatch):
    monkeypatch.setattr(cp, "get_pair_source", lambda: StaticPairSource(VALUES))


async def test_content_for_llm_and_artifact_for_graph(static_source):
    msg = await cp.get_product_comparison_pairs.ainvoke(call({"currency": "cop"}))
    assert isinstance(msg, ToolMessage)
    assert msg.content == (
        "Loaded 2 valid pairs (1 invalid row: row 4 missing_id). "
        "Reports will be generated automatically."
    )
    assert msg.artifact["currency"] == "COP"
    pairs = msg.artifact["pairs_result"]["pairs"]
    assert [p["product_id_1"] for p in pairs] == ["B0ABC12345", "B0GHI00001"]


async def test_no_currency(static_source):
    msg = await cp.get_product_comparison_pairs.ainvoke(call({}))
    assert msg.artifact["currency"] is None


async def test_unset_spreadsheet_id_returns_config_missing(monkeypatch):
    """GS-05: no exception, an error envelope, no artifact."""
    monkeypatch.delenv("GOOGLE_SHEETS_SPREADSHEET_ID", raising=False)  # `just` exports .env
    monkeypatch.setattr(gsm, "get_settings", lambda: Settings(_env_file=None))
    msg = await cp.get_product_comparison_pairs.ainvoke(call({}))
    body = json.loads(msg.content)
    assert body["ok"] is False and body["error"]["code"] == "CONFIG_MISSING"
    assert "GOOGLE_SHEETS_SPREADSHEET_ID" in body["error"]["hint"]
    assert msg.artifact is None


async def test_bad_header_returns_sheet_format(monkeypatch):
    monkeypatch.setattr(cp, "get_pair_source", lambda: StaticPairSource([["a", "b"]]))
    msg = await cp.get_product_comparison_pairs.ainvoke(call({}))
    assert json.loads(msg.content)["error"]["code"] == "SHEET_FORMAT"


async def test_invalid_currency_returns_invalid_input(static_source):
    msg = await cp.get_product_comparison_pairs.ainvoke(call({"currency": "pesos"}))
    body = json.loads(msg.content)
    assert body["error"]["code"] == "INVALID_INPUT" and "currency" in body["error"]["message"]


async def test_unexpected_error_is_internal_and_hides_details(monkeypatch):
    class Broken:
        async def get_pairs(self):
            raise RuntimeError("secret stack detail")

    monkeypatch.setattr(cp, "get_pair_source", lambda: Broken())
    msg = await cp.get_product_comparison_pairs.ainvoke(call({}))
    assert json.loads(msg.content)["error"]["code"] == "INTERNAL"
    assert "secret" not in msg.content


def test_summary_when_nothing_to_compare():
    result = gsm.parse_pairs([VALUES[0]], spreadsheet_id="s", worksheet="w")
    assert cp.summarise(result) == "Loaded 0 valid pairs. There is nothing to compare."


def test_schema_fields_have_descriptions():
    props = cp.get_product_comparison_pairs.tool_call_schema.model_json_schema()["properties"]
    assert all(p.get("description") for p in props.values())
