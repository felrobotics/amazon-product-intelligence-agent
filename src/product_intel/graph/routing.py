"""Conditional edges (spec 08 §5)."""

from __future__ import annotations

from typing import Any, Literal

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langgraph.graph import END

from product_intel.tools.comparison_pairs import TOOL_NAME as PAIRS_TOOL


def messages_after_last_ai(messages: list[AnyMessage]) -> list[AnyMessage]:
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], AIMessage):
            return messages[i + 1 :]
    return list(messages)


def latest_pairs_message(messages: list[AnyMessage]) -> ToolMessage | None:
    """The newest get_product_comparison_pairs result since the last model turn."""
    for m in reversed(messages_after_last_ai(messages)):
        if isinstance(m, ToolMessage) and m.name == PAIRS_TOOL:
            return m
    return None


def pairs_artifact(message: ToolMessage | None) -> dict[str, Any] | None:
    """The artifact when the sheet was read and has at least one row; None otherwise."""
    if message is None or message.status == "error" or not isinstance(message.artifact, dict):
        return None
    result = message.artifact.get("pairs_result") or {}
    if result.get("pairs") or result.get("invalid_rows"):
        return message.artifact
    return None


def route_after_agent(state: dict) -> Literal["tools", "__end__"]:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


def route_after_tools(state: dict) -> Literal["process_pairs", "agent"]:
    # Errors (e.g. CONFIG_MISSING) carry no artifact, so the agent explains them.
    if pairs_artifact(latest_pairs_message(state["messages"])) is not None:
        return "process_pairs"
    return "agent"
