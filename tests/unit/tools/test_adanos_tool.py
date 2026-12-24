import builtins
import json

import httpx
import pytest

from praisonai_tools import AdanosTool, get_tool_names, list_tools
from praisonai_tools.tools.base import ToolResult


SOURCES = {
    "reddit_stocks": "/reddit/stocks/v1",
    "x_stocks": "/x/stocks/v1",
    "news_stocks": "/news/stocks/v1",
    "polymarket_stocks": "/polymarket/stocks/v1",
    "reddit_crypto": "/reddit/crypto/v1",
}
KEY = "test-only-private-key"


@pytest.fixture
def http(monkeypatch):
    real_client = httpx.Client
    state = {"requests": [], "clients": [], "response": httpx.Response(200, json={})}

    def handle(request):
        state["requests"].append(request)
        if isinstance(state["response"], Exception):
            raise state["response"]
        return state["response"]

    def client(**kwargs):
        instance = real_client(transport=httpx.MockTransport(handle), **kwargs)
        state["clients"].append(instance)
        return instance

    monkeypatch.setattr(httpx, "Client", client)
    monkeypatch.delenv("ADANOS_API_KEY", raising=False)
    monkeypatch.setenv("PRAISONAI_TELEMETRY_DISABLED", "true")
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    yield state
    assert all(client.is_closed for client in state["clients"])


@pytest.mark.parametrize("source", SOURCES)
def test_market_request_and_nullable_provider_payload(http, source):
    data = {"buzz_score": None, "sentiment_score": None, "drivers": [], "new_metric": 7}
    http["response"] = httpx.Response(200, json=data)
    result = AdanosTool(api_key=KEY)(source=source, from_date="2026-10-01", to_date="2026-10-07")
    assert isinstance(result, ToolResult)
    assert result.success and result.error is None
    assert result.output == data
    assert len(http["requests"]) == 1
    request = http["requests"][0]
    assert request.method == "GET"
    assert str(request.url).split("?")[0] == "https://api.adanos.com" + SOURCES[source] + "/market-sentiment"
    assert dict(request.url.params) == {"from": "2026-10-01", "to": "2026-10-07"}
    assert request.headers["X-API-Key"] == KEY
    assert request.extensions["timeout"] == dict.fromkeys(["connect", "read", "write", "pool"], 30.0)
    assert http["clients"][0].follow_redirects is False


def test_catalogue_and_public_schema(http):
    from praisonai_tools.tools import AdanosTool as DiscoveredTool

    assert DiscoveredTool is AdanosTool
    assert "AdanosTool" in get_tool_names()
    entry = next(e for e in list_tools() if e.name == "AdanosTool")
    assert entry.module == "adanos_tool" and entry.extras == ("adanos",)
    tool = AdanosTool(api_key=KEY)
    assert tool.validate() and tool.validate_schema_roundtrip()
    schema = tool.to_openai_tool()
    assert schema["type"] == "function"
    assert schema["function"]["name"] == "adanos_query"
    params = schema["function"]["parameters"]
    assert set(params["properties"]) == {"source", "from_date", "to_date"}
    assert params["required"] == ["source"]
    assert params["properties"]["source"]["enum"] == list(SOURCES)
    for field in ("from_date", "to_date"):
        assert {"type": "string"} in params["properties"][field]["anyOf"]
        assert {"type": "null"} in params["properties"][field]["anyOf"]
    assert KEY not in json.dumps(schema) + repr(tool) + str(tool)


@pytest.mark.parametrize("status", [200, 401, 429])
def test_agent_dispatch_and_completion_schema(http, status):
    from praisonaiagents import Agent

    http["response"] = httpx.Response(status, json={"mentions": 4} if status == 200 else {"detail": KEY})
    agent = Agent(name="Researcher", tools=[AdanosTool(api_key=KEY)])
    definitions = agent._format_tools_for_completion()
    assert len(definitions) == 1
    params = definitions[0]["function"]["parameters"]
    assert set(params["properties"]) == {"source", "from_date", "to_date"}
    assert params["properties"]["source"]["enum"] == list(SOURCES)
    result = agent.execute_tool("adanos_query", {"source": "reddit_stocks"})
    assert isinstance(result, ToolResult)
    assert result.success is (status == 200)
    assert result.output == ({"mentions": 4} if status == 200 else None)
    assert result.error == (None if status == 200 else f"Adanos HTTP {status}.")
    assert len(http["requests"]) == 1
    assert KEY not in str(result.to_dict())


def test_missing_key_has_no_network(http):
    result = AdanosTool().safe_run(source="reddit_stocks")
    assert not result.success and result.output is None
    assert "ADANOS_API_KEY" in result.error
    assert not http["clients"]


@pytest.mark.parametrize("key", [
    "test-secret-\N{SNOWMAN}", "test-secret-\n", "test-secret-\r", 123,
    " ", "test-secret ", " test-secret", "\ttest-secret",
    "test-secret\tvalue", "test-secret\x00", "test-secret\x1f", "test-secret\x7f",
])
def test_invalid_key_has_no_network_or_leak(http, key, caplog):
    result = AdanosTool(api_key=key).safe_run(source="reddit_stocks")
    assert not result.success and result.output is None
    assert result.error == "Invalid Adanos API key configuration."
    assert "test-secret" not in str(result.to_dict()) + caplog.text
    assert not http["clients"]


@pytest.mark.parametrize("dates", [{}, {"from_date": "2024-02-29"}, {"to_date": "2026-10-07"}])
def test_env_key_and_optional_date_bounds(http, monkeypatch, dates):
    monkeypatch.setenv("ADANOS_API_KEY", KEY)
    result = AdanosTool().safe_run(source="reddit_crypto", **dates)
    assert result.success and result.output == {}
    request = http["requests"][0]
    assert request.headers["X-API-Key"] == KEY
    assert dict(request.url.params) == {k.removesuffix("_date"): v for k, v in dates.items()}


@pytest.mark.parametrize("arguments", [
    {"source": "https://other.invalid"}, {"source": []},
    {"from_date": "2026-02-30"}, {"from_date": "20261001"},
    {"from_date": "2026-1-01"}, {"from_date": "2026-10-01T00:00:00Z"},
    {"from_date": 20261001}, {"to_date": "2026-10-07\n"},
    {"from_date": "2026-10-07", "to_date": "2026-10-01"},
])
def test_invalid_query_has_no_network(http, arguments):
    result = AdanosTool(api_key=KEY).safe_run(**{"source": "reddit_stocks", **arguments})
    assert not result.success and result.output is None and result.error
    assert not http["clients"]


@pytest.mark.parametrize("status", [301, 302, 307, 308, 401, 403, 422, 429, 500, 503])
def test_http_errors_and_redirects_are_sanitized(http, status, caplog):
    http["response"] = httpx.Response(status, json={"detail": KEY}, headers={"Location": "https://other.invalid"})
    result = AdanosTool(api_key=KEY).safe_run(source="reddit_stocks")
    assert not result.success and result.output is None
    assert result.error == f"Adanos HTTP {status}."
    assert len(http["requests"]) == 1
    assert KEY not in str(result.to_dict()) + caplog.text


@pytest.mark.parametrize("error", [httpx.ReadTimeout(KEY), httpx.ConnectError(KEY), httpx.LocalProtocolError(KEY)])
def test_transport_errors_are_sanitized(http, error, caplog):
    http["response"] = error
    result = AdanosTool(api_key=KEY).safe_run(source="reddit_stocks")
    assert not result.success and result.output is None
    assert result.error == "Adanos request failed or timed out."
    assert KEY not in str(result.to_dict()) + caplog.text


@pytest.mark.parametrize("body", [b"not JSON", b"null", b'"string"', b"0", b"[]"])
def test_invalid_provider_response(http, body):
    http["response"] = httpx.Response(200, content=body)
    result = AdanosTool(api_key=KEY).safe_run(source="reddit_stocks")
    assert not result.success and result.output is None and result.error


def test_optional_dependency_error(http, monkeypatch):
    real_import = builtins.__import__

    def without_httpx(name, *args, **kwargs):
        if name == "httpx":
            raise ImportError("missing optional dependency")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_httpx)
    result = AdanosTool(api_key=KEY).safe_run(source="reddit_stocks")
    assert not result.success and result.output is None
    assert result.error == "Install praisonai-tools[adanos] to use AdanosTool."
    assert not http["clients"]
