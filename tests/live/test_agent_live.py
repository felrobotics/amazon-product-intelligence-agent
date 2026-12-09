"""The real chat model driving the graph. Opt-in: `just test-live` (costs a few cents)."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from product_intel.graph.workflow import build_graph, run_config

pytestmark = pytest.mark.network


async def test_real_model_picks_a_catalog_tool_and_answers_with_asins():
    graph = build_graph(checkpointer=InMemorySaver())
    values = await graph.ainvoke(
        {"messages": [HumanMessage("Cheapest Sony headphones with at least 4.5 stars? One line.")]},
        run_config("live-1"),
    )
    calls = [
        c["name"] for m in values["messages"] if isinstance(m, AIMessage) for c in m.tool_calls
    ]
    assert {"search_products", "recommend_products"} & set(calls), calls
    answer = values["messages"][-1].text
    assert "B0" in answer or "$" in answer, answer
