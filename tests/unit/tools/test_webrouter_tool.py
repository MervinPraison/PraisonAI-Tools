"""Offline search contracts for the optional WebRouter integration."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from praisonai_tools import WebRouterTool, list_tools, webrouter_search


@pytest.fixture
def backend(monkeypatch):
    client = MagicMock()
    module = SimpleNamespace(WebRouter=MagicMock())
    module.WebRouter.return_value.__enter__.return_value = client
    monkeypatch.setitem(sys.modules, "web_router", module)
    return module.WebRouter, client


def test_search_maps_results_and_closes_client(backend):
    constructor, client = backend
    client.search.return_value.results = [
        SimpleNamespace(title="Example", url="https://example.com", content="An excerpt")
    ]
    assert webrouter_search("python", max_results=50) == {
        "query": "python",
        "results": [{"title": "Example", "url": "https://example.com", "content": "An excerpt"}],
    }
    constructor.assert_called_once_with(use_environment=False, provider_config={})
    constructor.return_value.__exit__.assert_called_once()
    client.search.assert_called_once_with("python", provider="auto", max_results=20)
    entry = next(entry for entry in list_tools() if entry.name == "WebRouterTool")
    assert entry.extras == ("webrouter",)


@pytest.mark.parametrize("arguments", [{"query": ""}, {"query": "x", "max_results": "many"}])
def test_invalid_inputs_do_not_build_client(backend, arguments):
    constructor, _ = backend
    assert "error" in WebRouterTool().run(**arguments)
    constructor.assert_not_called()


def test_missing_dependency_has_extra_hint(monkeypatch):
    monkeypatch.setitem(sys.modules, "web_router", None)
    assert "praisonai-tools[webrouter]" in WebRouterTool().run("python")["error"]


def test_backend_failure_closes_client_and_keeps_keys_out_of_errors(backend, caplog):
    constructor, client = backend
    key = "synthetic-key"
    client.search.side_effect = RuntimeError(key)
    tool = WebRouterTool(provider="exa", provider_config={"exa": {"api_key": key}})
    assert key not in json.dumps(tool.run("python")) + caplog.text
    constructor.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("explicit", [False, True])
def test_released_library_isolates_credentials(monkeypatch, tmp_path, explicit):
    pytest.importorskip("web_router")
    import httpx

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("EXA_API_KEY", "synthetic-ambient-exa")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [
            {"url": "https://example.com", "title": "Example", "text": "An excerpt"}
        ]})

    config = {"transport": httpx.MockTransport(respond)}
    if explicit:
        config["api_key"] = "synthetic-explicit-exa"
    result = WebRouterTool(provider="exa", provider_config={"exa": config}).run("python")
    if explicit:
        assert "error" not in result, result
        assert len(requests) == 1
        assert requests[0].headers["x-api-key"] == "synthetic-explicit-exa"
    else:
        assert "error" in result
        assert requests == []
