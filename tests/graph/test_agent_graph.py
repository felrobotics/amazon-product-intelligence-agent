"""Spec 08 acceptance tests AG-01 to AG-06, with scripted fake models (no network, no LaTeX)."""

import os
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from product_intel.config import Settings
from product_intel.db import connect
from product_intel.errors import ErrorCode, ToolError
from product_intel.graph import nodes
from product_intel.graph.workflow import build_graph, run_config
from product_intel.integrations.google_sheets_mcp import StaticPairSource
from product_intel.reporting.models import ReportResult
from product_intel.reporting.narrative import FALLBACK_WARNING, fallback_narrative, write_narrative
from product_intel.tools import comparison_pairs, product_comparison, product_search

SNAPSHOT = Path(__file__).parents[1] / "fixtures" / "snapshots" / "agent_graph.mmd"


class ScriptedModel(BaseChatModel):
    """Returns preset AIMessages in order; bind_tools returns itself (spec 09 §3)."""

    responses: list[AIMessage]
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        reply = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def call(name: str, args: dict[str, Any], call_id: str = "call-1") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.fixture
def fixture_tools(fixture_db, tmp_path, monkeypatch):
    """Tools and nodes read the fixture DB and write into tmp_path."""
    for module in (product_search, product_comparison):
        monkeypatch.setattr(module, "connect", lambda: connect(fixture_db))
    monkeypatch.setattr(
        nodes, "get_settings", lambda: Settings(_env_file=None, reports_dir=tmp_path)
    )
    return tmp_path


@pytest.fixture
def fake_latex(monkeypatch):
    """generate_comparison_report without LaTeX: records the narrative it got."""
    seen = []

    def fake(req):
        c = req.comparison
        seen.append(req.narrative)
        path = req.output_dir / f"comparison_{c.product_1.product_id}_{c.product_2.product_id}.pdf"
        return ReportResult(
            pdf_path=path,
            product_id_1=c.product_1.product_id,
            product_id_2=c.product_2.product_id,
            images_included=(False, False),
        )

    monkeypatch.setattr(nodes, "generate_comparison_report", fake)
    return seen


async def rules_writer(c):
    return fallback_narrative(c), []


async def run(graph, text, thread="t1"):
    nodes_seen = []
    async for update in graph.astream(
        {"messages": [HumanMessage(text)]}, run_config(thread), stream_mode="updates"
    ):
        nodes_seen += list(update)
    return nodes_seen, (await graph.aget_state(run_config(thread))).values


# --- AG-01 ---


def test_ag01_graph_compiles_and_matches_the_diagram():
    graph = build_graph(model=ScriptedModel(responses=[AIMessage("x")]))
    mermaid = graph.get_graph().draw_mermaid()
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not SNAPSHOT.exists():
        SNAPSHOT.write_text(mermaid)
    assert mermaid == SNAPSHOT.read_text()
    edges = {(e.source, e.target) for e in graph.get_graph().edges}
    assert edges == {
        ("__start__", "agent"),
        ("agent", "tools"),
        ("agent", "__end__"),
        ("tools", "agent"),
        ("tools", "process_pairs"),
        ("process_pairs", "report_results"),
        ("report_results", "__end__"),
    }


# --- AG-02 ---


async def test_ag02_react_loop_agent_tools_agent_end(fixture_tools):
    model = ScriptedModel(
        responses=[
            call("search_products", {"query": "noise canceling headphones"}),
            AIMessage("The Sony (B0HEAD0001) and Bose (B0HEAD0002) match."),
        ]
    )
    graph = build_graph(model=model, checkpointer=InMemorySaver())
    seen, values = await run(graph, "Find noise canceling headphones")
    assert seen == ["agent", "tools", "agent"]
    tool_msg = next(m for m in values["messages"] if isinstance(m, ToolMessage))
    assert '"ok": true' in tool_msg.content and "B0HEAD0001" in tool_msg.content
    assert values["messages"][-1].content.startswith("The Sony")
    assert model.calls == 2


# --- AG-03 ---


SHEET = [
    ["product_id_1", "product_id_2"],
    ["B0HEAD0001", "B0HEAD0002"],  # valid
    ["B0SPKR0001", "B0NOTHERE1"],  # valid format, unknown ID -> FAILED
    ["B0KEYB0001", ""],  # invalid -> SKIPPED
    ["b0head0003", "B0HEAD0006"],  # valid (lowercase normalised)
]


async def test_ag03_batch_runs_every_row_with_one_agent_call(
    fixture_tools, fake_latex, monkeypatch
):
    monkeypatch.setattr(comparison_pairs, "get_pair_source", lambda: StaticPairSource(SHEET))
    model = ScriptedModel(responses=[call("get_product_comparison_pairs", {})])
    graph = build_graph(model=model, checkpointer=InMemorySaver(), narrative_writer=rules_writer)
    seen, values = await run(graph, "Compare the products in the Google Sheet")

    assert seen == ["agent", "tools", "process_pairs", "report_results"]
    assert model.calls == 1  # no tool-selection LLM calls during the batch (D-10)
    status = {r["row_number"]: r["status"] for r in values["pair_results"]}
    assert status == {2: "success", 3: "failed", 4: "skipped", 5: "success"}
    failed = next(r for r in values["pair_results"] if r["row_number"] == 3)
    assert failed["error_code"] == "NOT_FOUND" and "B0NOTHERE1" in failed["message"]
    summary = values["messages"][-1].content
    assert summary.startswith(
        'Processed 4 rows from "Comparisons": 2 reports generated, 1 failed, 1 skipped.'
    )
    assert "| 4 | B0KEYB0001 | — | skipped | missing_id |" in summary
    assert len(fake_latex) == 2


# --- AG-04 ---


class BrokenStructured:
    async def ainvoke(self, messages):
        raise TimeoutError("provider down")


class BrokenModel:
    calls = 0

    def with_structured_output(self, schema):
        BrokenModel.calls += 1
        return BrokenStructured()


async def test_ag04_narrative_failure_uses_fallback_and_still_makes_the_pdf(
    fixture_tools, fake_latex, monkeypatch
):
    monkeypatch.setattr(comparison_pairs, "get_pair_source", lambda: StaticPairSource(SHEET[:2]))

    async def writer(c):
        return await write_narrative(c, model=BrokenModel())

    model = ScriptedModel(responses=[call("get_product_comparison_pairs", {})])
    graph = build_graph(model=model, checkpointer=InMemorySaver(), narrative_writer=writer)
    _, values = await run(graph, "Compare the sheet")
    (row,) = values["pair_results"]
    assert row["status"] == "success"
    assert FALLBACK_WARNING in row["warnings"]
    assert fake_latex[0].summary.startswith("This report compares")  # the rule-based text
    assert FALLBACK_WARNING in values["messages"][-1].content


async def test_write_narrative_retries_once_then_succeeds(fixture_db):
    with closing(connect(fixture_db)) as conn:
        c = product_comparison.compare_products(
            product_comparison.CompareInput(product_id_1="B0HEAD0001", product_id_2="B0HEAD0002"),
            conn=conn,
        )
    good = fallback_narrative(c).model_copy(update={"summary": "From the LLM."})

    class Flaky:
        attempts = 0

        def with_structured_output(self, schema):
            return self

        async def ainvoke(self, messages):
            Flaky.attempts += 1
            if Flaky.attempts == 1:
                raise ValueError("bad JSON")
            return good

    narrative, warnings = await write_narrative(c, model=Flaky())
    assert narrative.summary == "From the LLM." and warnings == [] and Flaky.attempts == 2


# --- AG-05 ---


async def test_ag05_conversation_persists_per_thread():
    model = ScriptedModel(responses=[AIMessage("first answer"), AIMessage("second answer")])
    graph = build_graph(model=model, checkpointer=InMemorySaver())
    await run(graph, "hello", thread="keep")
    _, values = await run(graph, "and again", thread="keep")
    assert [m.content for m in values["messages"]] == [
        "hello",
        "first answer",
        "and again",
        "second answer",
    ]
    _, other = await run(graph, "new thread", thread="other")
    assert [m.content for m in other["messages"]][0] == "new thread"


# --- AG-06 ---


async def test_ag06_config_missing_goes_back_to_the_agent(monkeypatch):
    def missing():
        raise ToolError(
            ErrorCode.CONFIG_MISSING,
            "No Google Sheet is configured.",
            hint="Set GOOGLE_SHEETS_SPREADSHEET_ID in .env.",
        )

    monkeypatch.setattr(comparison_pairs, "get_pair_source", missing)
    model = ScriptedModel(
        responses=[
            call("get_product_comparison_pairs", {}),
            AIMessage("No Google Sheet is configured: set GOOGLE_SHEETS_SPREADSHEET_ID."),
        ]
    )
    graph = build_graph(model=model, checkpointer=InMemorySaver())
    seen, values = await run(graph, "Compare the sheet")
    assert seen == ["agent", "tools", "agent"]
    tool_msg = next(m for m in values["messages"] if isinstance(m, ToolMessage))
    assert "CONFIG_MISSING" in tool_msg.content
    assert "pair_results" not in values or not values["pair_results"]
    assert "GOOGLE_SHEETS_SPREADSHEET_ID" in values["messages"][-1].content
