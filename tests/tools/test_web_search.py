"""CT-06: web_search with the Tavily client faked."""

import json

import pytest

from product_intel.config import Settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.tools import web_search as ws


class FakeClient:
    def __init__(self, results=None, error=None):
        self.results, self.error, self.calls = results or [], error, []

    def search(self, query, max_results):
        self.calls.append((query, max_results))
        if self.error:
            raise self.error
        return self.results


RAW = [
    {
        "title": "Sony WH-XB910N review",
        "url": "https://example.com/a",
        "content": "x" * 900,
        "score": 0.91,
    },
    {
        "title": "",
        "url": "https://example.com/b",
        "content": "  multi\n\nline   text ",
        "score": None,
    },
    {"title": "no url", "url": "", "content": "dropped"},
]


def run(client, **kw):
    return ws.web_search(ws.WebSearchInput(query="sony wh-xb910n specs", **kw), client=client)


def test_result_mapping_and_snippet_cut():
    client = FakeClient(RAW)
    r = run(client, max_results=3)
    assert client.calls == [("sony wh-xb910n specs", 3)]
    assert [x.url for x in r.results] == ["https://example.com/a", "https://example.com/b"]
    first, second = r.results
    assert len(first.snippet) == ws.MAX_SNIPPET_CHARS and first.snippet.endswith("…")
    assert first.score == 0.91
    assert second.title == "https://example.com/b"  # empty title falls back to the URL
    assert second.snippet == "multi line text"


def test_provider_failure_is_external_api_error():
    with pytest.raises(ToolError) as exc:
        run(FakeClient(error=ValueError("Error 432: plan limit")))
    assert exc.value.code == ErrorCode.EXTERNAL_API_ERROR and "432" in exc.value.message


def test_missing_key_is_config_missing(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(ws, "get_settings", lambda: Settings(_env_file=None))
    out = json.loads(ws.web_search_tool.invoke({"query": "sony headphones"}))
    assert out["error"]["code"] == "CONFIG_MISSING" and "TAVILY_API_KEY" in out["error"]["hint"]


def test_tool_adds_untrusted_content_note(monkeypatch):
    monkeypatch.setattr(ws, "get_search_client", lambda: FakeClient(RAW))
    out = json.loads(ws.web_search_tool.invoke({"query": "sony headphones", "max_results": 1}))
    assert out["ok"] is True and len(out["data"]["results"]) == 1
    assert ws.UNTRUSTED_NOTE in out["notes"]


@pytest.mark.parametrize(
    "kw", [{"query": "ab"}, {"query": "x" * 301}, {"query": "abc", "max_results": 11}]
)
def test_input_limits(kw):
    with pytest.raises(ValueError):
        ws.WebSearchInput(**kw)
