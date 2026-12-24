"""Unit tests for scrapegraph_tool; scrapegraphai itself is faked."""

import sys
from types import ModuleType
from unittest.mock import MagicMock

from praisonai_tools.tools.scrapegraph_tool import scrapegraph_scrape


def test_model_and_page_size_given_to_scrapegraph(monkeypatch):
    chat, graph = MagicMock(), MagicMock()
    graph.return_value.run.return_value = {"content": "ok"}
    for name, attr, value in (
        ("langchain_openai", "ChatOpenAI", chat),
        ("scrapegraphai", None, None),
        ("scrapegraphai.graphs", "SmartScraperGraph", graph),
    ):
        module = ModuleType(name)
        if attr:
            setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, name, module)

    result = scrapegraph_scrape("https://example.com", "Extract prices")

    assert result == {"url": "https://example.com", "result": {"content": "ok"}}
    chat.assert_called_once_with(model="gpt-6-luna", reasoning_effort="none")
    # An unknown model without model_tokens is cut into 8192-token chunks.
    assert graph.call_args.kwargs["config"] == {
        "llm": {"model_instance": chat.return_value, "model_tokens": 128000}
    }
