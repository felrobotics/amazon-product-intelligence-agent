"""TC-01 / TC-02: every LLM tool documents its arguments and never raises on bad input."""

import json

import pytest
from langchain_core.messages import ToolMessage

from product_intel.tools import LLM_TOOLS

BAD_INPUT = {
    "search_products": {"min_price": 5},  # no query/ids/category/brand
    "compare_products": {"product_id_1": "nope", "product_id_2": "B0HEAD0001"},
    "convert_currency": {"amount": -1, "to_currency": "COP"},
    "web_search": {"query": "x"},
    "recommend_products": {"max_price": 50},
    "find_similar_products": {"product_id": "short"},
    "analyze_prices": {"group_by": "color"},
    "check_data_quality": {"check_type": "everything"},
    "generate_comparison_pdf": {"product_id_1": "B0HEAD0001", "product_id_2": "B0HEAD0002"},
    "get_product_comparison_pairs": {"currency": "pesos"},
}


@pytest.mark.parametrize("tool", LLM_TOOLS, ids=lambda t: t.name)
def test_every_argument_has_a_description(tool):
    props = tool.tool_call_schema.model_json_schema().get("properties", {})
    missing = [name for name, p in props.items() if not p.get("description")]
    assert not missing, f"{tool.name}: no description for {missing}"
    assert tool.description


@pytest.mark.parametrize("tool", LLM_TOOLS, ids=lambda t: t.name)
async def test_invalid_input_gives_invalid_input_envelope(tool):
    msg = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "args": BAD_INPUT[tool.name], "id": "c1"}
    )
    assert isinstance(msg, ToolMessage)
    body = json.loads(msg.content)
    assert body["ok"] is False and body["error"]["code"] == "INVALID_INPUT", body


def test_tool_order_matches_spec():
    assert [t.name for t in LLM_TOOLS] == [
        "search_products",
        "compare_products",
        "convert_currency",
        "web_search",
        "recommend_products",
        "find_similar_products",
        "analyze_prices",
        "check_data_quality",
        "generate_comparison_pdf",
        "get_product_comparison_pairs",
    ]
