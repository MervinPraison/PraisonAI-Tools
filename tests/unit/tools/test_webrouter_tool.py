"""Offline tests for the optional WebRouter tool."""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools.tools.webrouter_tool import (
    WebRouterTool, webrouter_extract, webrouter_search,
)


@pytest.fixture
def backend():
    module = MagicMock()
    router = module.WebRouter.return_value.__enter__.return_value
    with patch.dict(sys.modules, {"web_router": module}):
        yield module, router


def test_search_maps_results_and_closes_client(backend):
    module, router = backend
    router.search.return_value.results = [
        SimpleNamespace(title="Python", url="https://python.org", content="Docs")
    ]
    result = WebRouterTool(provider="you-mcp").run(query="python", max_results=3)
    assert result == {"query": "python", "results": [
        {"title": "Python", "url": "https://python.org", "content": "Docs"}
    ]}
    router.search.assert_called_once_with("python", provider="you-mcp", max_results=3)
    module.WebRouter.return_value.__exit__.assert_called_once()


def test_extract_maps_documents_and_closes_client(backend):
    module, router = backend
    router.extract.return_value.documents = [
        SimpleNamespace(url="https://example.com", content="Example")
    ]
    result = WebRouterTool(extract_provider="jina").run(
        action="extract", url="https://example.com")
    assert result == {"documents": [{"url": "https://example.com", "content": "Example"}]}
    router.extract.assert_called_once_with("https://example.com", provider="jina")
    module.WebRouter.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize("action,kwargs,message", [
    ("search", {}, "query is required"),
    ("extract", {}, "url is required"),
    ("unknown", {}, "Unknown action: unknown"),
])
def test_invalid_input_does_not_build_client(backend, action, kwargs, message):
    module, _ = backend
    assert WebRouterTool().run(action=action, **kwargs) == {"error": message}
    module.WebRouter.assert_not_called()


@pytest.mark.parametrize("method,arg", [("search", "python"), ("extract", "https://example.com")])
def test_optional_dependency_missing(method, arg):
    with patch.dict(sys.modules, {"web_router": None}):
        result = getattr(WebRouterTool(), method)(arg)
    assert "Python 3.11 or later" in result["error"]
    assert "pip install 'webrouter==0.17.0'" in result["error"]


@pytest.mark.parametrize("method,arg", [("search", "python"), ("extract", "https://example.com")])
def test_backend_failure_closes_client(backend, method, arg):
    module, router = backend
    getattr(router, method).side_effect = RuntimeError("unavailable")
    assert getattr(WebRouterTool(), method)(arg) == {
        "error": f"WebRouter {method} failed; check provider configuration"
    }
    module.WebRouter.return_value.__exit__.assert_called_once()


def test_empty_results(backend):
    _, router = backend
    router.search.return_value.results = []
    router.extract.return_value.documents = []
    assert webrouter_search("python") == {"query": "python", "results": []}
    assert webrouter_extract("https://example.com") == {"documents": []}


def test_package_discovery_and_helpers(backend):
    from praisonai_tools import WebRouterTool as discovered
    from praisonai_tools import get_tool_names, webrouter_search as search
    from praisonai_tools import webrouter_extract as extract

    assert discovered is WebRouterTool
    assert search is webrouter_search
    assert extract is webrouter_extract
    assert "WebRouterTool" in get_tool_names()
    _, router = backend
    router.search.return_value.results = []
    router.extract.return_value.documents = []
    search("python", max_results=2)
    extract("https://example.com")
    router.search.assert_called_once_with("python", provider="auto", max_results=2)
    router.extract.assert_called_once_with("https://example.com", provider="auto")


@pytest.mark.parametrize("method,arg", [("search", "python"), ("extract", "https://example.com")])
@pytest.mark.parametrize("explicit", [False, True])
def test_released_library_isolates_credentials(monkeypatch, tmp_path, method, arg, explicit):
    if sys.version_info < (3, 11):
        pytest.skip("WebRouter requires Python 3.11")
    pytest.importorskip("web_router", minversion="0.17")
    import httpx

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("EXA_API_KEY", "synthetic-ambient-exa")
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"results": [
            {"url": "https://example.com", "title": "Example", "text": "Page content"}
        ]})

    config = {"transport": httpx.MockTransport(respond)}
    if explicit:
        config["api_key"] = "synthetic-explicit-exa"
    tool = WebRouterTool(provider="exa", extract_provider="exa", provider_config={"exa": config})
    result = getattr(tool, method)(arg)
    if explicit:
        assert "error" not in result, result
        assert len(requests) == 1
        assert requests[0].headers["x-api-key"] == "synthetic-explicit-exa"
    else:
        assert "error" in result
        assert requests == []


def test_helpers_construct_isolated_routers(backend):
    module, router = backend
    router.search.return_value.results = []
    router.extract.return_value.documents = []
    webrouter_search("python")
    webrouter_extract("https://example.com")
    assert module.WebRouter.call_args_list == [
        ((), {"use_environment": False, "provider_config": {}}),
        ((), {"use_environment": False, "provider_config": {}}),
    ]


@pytest.mark.parametrize("method,arg", [("search", "python"), ("extract", "https://example.com")])
def test_credentials_stay_out_of_model_schema_and_errors(backend, caplog, method, arg):
    import json

    _, router = backend
    key = "synthetic-private-key"
    tool = WebRouterTool(provider_config={"exa": {"api_key": key}})
    schema = json.dumps(tool.get_schema())
    assert "provider_config" not in schema
    assert "api_key" not in schema
    assert key not in schema + repr(tool)
    getattr(router, method).side_effect = RuntimeError(f"backend echoed {key}")
    result = getattr(tool, method)(arg)
    assert "error" in result
    assert key not in json.dumps(result) + caplog.text


@pytest.mark.parametrize("method,arg", [("search", "python"), ("extract", "https://example.com")])
def test_auto_excludes_environment_only_keyed_members(monkeypatch, tmp_path, method, arg):
    if sys.version_info < (3, 11):
        pytest.skip("WebRouter requires Python 3.11")
    library = pytest.importorskip("web_router", minversion="0.17")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("EXA_API_KEY", "synthetic-ambient-exa")
    real_router = library.WebRouter
    members = []

    def inspect_router(**kwargs):
        router = real_router(**kwargs)
        try:
            chain = router.get_provider("auto") if method == "search" else router.get_extract_provider("auto")
            members.extend(chain.members)
        finally:
            router.close()
        raise RuntimeError("inspection complete; no network")

    monkeypatch.setattr(library, "WebRouter", inspect_router)
    result = getattr(WebRouterTool(), method)(arg)
    assert "error" in result
    assert members
    assert "exa" not in members


@pytest.mark.parametrize("url", ["file:///tmp/page", "ftp://example.com", "https:///page", "https://[invalid"])
def test_extract_rejects_non_http_or_malformed_urls(backend, url):
    module, _ = backend
    assert WebRouterTool().extract(url) == {
        "error": "url must be an HTTP or HTTPS URL with a hostname"
    }
    module.WebRouter.assert_not_called()


@pytest.mark.parametrize("url", [
    "http://localhost:8000/admin", "http://api.localhost/", "http://127.0.0.1/",
    "http://127.1/", "http://0x7f000001/", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/", "http://192.168.1.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://[64:ff9b::a9fe:a9fe]/", "http://[::127.0.0.1]/", "http://[::a00:5]/", "http://[2002:c0a8:101::]/",
    "http://0.0.0.0/",
])
def test_extract_rejects_local_and_private_hosts(backend, url):
    module, _ = backend
    assert WebRouterTool().extract(url) == {
        "error": "url must not point to localhost or a private, loopback or link-local address"
    }
    module.WebRouter.assert_not_called()


@pytest.mark.parametrize("url", ["https://example.com/page", "https://8.8.8.8/", "https://deadbeef.example/"])
def test_extract_allows_public_hosts(backend, url):
    module, router = backend
    router.extract.return_value.documents = []
    assert WebRouterTool().extract(url) == {"documents": []}
    router.extract.assert_called_once_with(url, provider="auto")


@pytest.mark.parametrize("requested,sent", [(0, 1), (-3, 1), (5, 5), (20, 20), (500, 20), ("7", 7)])
def test_search_clamps_max_results(backend, requested, sent):
    _, router = backend
    router.search.return_value.results = []
    WebRouterTool().search("python", max_results=requested)
    router.search.assert_called_once_with("python", provider="auto", max_results=sent)


def test_backend_failure_logs_exception_type_only(backend, caplog):
    _, router = backend
    router.search.side_effect = TimeoutError("secret detail")
    with caplog.at_level("ERROR"):
        WebRouterTool().search("python")
    assert "TimeoutError" in caplog.text
    assert "secret detail" not in caplog.text


@pytest.mark.parametrize("value", [None, "many", [3]])
def test_search_rejects_non_integer_max_results(backend, value):
    module, _ = backend
    assert WebRouterTool().search("python", max_results=value) == {
        "error": "max_results must be an integer"
    }
    module.WebRouter.assert_not_called()
