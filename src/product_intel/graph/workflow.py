"""Graph assembly (spec 08 §1, §6)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from product_intel.config import get_settings
from product_intel.graph.nodes import (
    NarrativeWriter,
    default_narrative_writer,
    make_agent_node,
    make_process_pairs_node,
    report_results,
)
from product_intel.graph.routing import route_after_agent, route_after_tools
from product_intel.graph.state import AgentState
from product_intel.tools import LLM_TOOLS

RECURSION_LIMIT = 30
RUN_NAME = "product-intel-agent"


def build_graph(
    *,
    model: BaseChatModel | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    narrative_writer: NarrativeWriter | None = None,
) -> CompiledStateGraph:
    """`model` is the agent model before binding tools (a fake in tests)."""
    if model is None:
        from product_intel.llm import get_chat_model

        model = get_chat_model()
    graph = StateGraph(AgentState)
    graph.add_node("agent", make_agent_node(model.bind_tools(LLM_TOOLS)))
    graph.add_node("tools", ToolNode(LLM_TOOLS, handle_tool_errors=True))
    graph.add_node(
        "process_pairs", make_process_pairs_node(narrative_writer or default_narrative_writer)
    )
    graph.add_node("report_results", report_results)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent, ["tools", END])
    graph.add_conditional_edges("tools", route_after_tools, ["process_pairs", "agent"])
    graph.add_edge("process_pairs", "report_results")
    graph.add_edge("report_results", END)
    return graph.compile(checkpointer=checkpointer)


def run_config(thread_id: str) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": RECURSION_LIMIT,
        "run_name": RUN_NAME,
        "metadata": {"thread_id": thread_id},
    }


@asynccontextmanager
async def sqlite_checkpointer() -> AsyncIterator[BaseCheckpointSaver]:
    """Conversation memory in data/checkpoints.db (D-13)."""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    settings = get_settings()
    path = settings.resolve(settings.checkpoint_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        yield saver
