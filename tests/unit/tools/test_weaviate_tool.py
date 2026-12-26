"""WeaviateTool against a fake version 4 client, and the names a tool must leave to BaseTool."""

import inspect
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import praisonai_tools.tools as tools
from praisonai_tools import BaseTool, WeaviateTool
from praisonai_tools.tools.weaviate_tool import weaviate_search

ID = uuid.UUID(int=1)


@pytest.fixture
def weaviate(monkeypatch):
    """The module ``weaviate`` with the functions of version 4 that the tool uses."""
    client = MagicMock(spec=["collections", "close"])
    collection = client.collections.get.return_value
    found = SimpleNamespace(objects=[SimpleNamespace(properties={"title": "Ada", "seen": ID})])
    collection.query.near_text.return_value = found
    collection.query.near_vector.return_value = found
    collection.data.insert.return_value = ID
    title = SimpleNamespace(to_dict=lambda: {"name": "title", "dataType": ["text"]})
    client.collections.list_all.return_value = {
        "Document": SimpleNamespace(name="Document", description="Texts", properties=[title], references=[]),
    }
    module = MagicMock(spec=["connect_to_custom", "connect_to_weaviate_cloud"], client=client)
    module.connect_to_custom.return_value = module.connect_to_weaviate_cloud.return_value = client
    monkeypatch.setitem(sys.modules, "weaviate", module)
    for name in ("WEAVIATE_URL", "WEAVIATE_API_KEY", "WEAVIATE_GRPC_PORT"):
        monkeypatch.delenv(name, raising=False)
    return module


def test_the_model_is_offered_the_tool_with_its_actions():
    function = WeaviateTool().get_schema()["function"]
    assert function["name"] == "weaviate"
    properties = function["parameters"]["properties"]
    assert set(properties["action"]["enum"]) == {"search", "vector_search", "add", "get_schema"}
    assert {"class_name", "query", "vector", "data", "limit"} <= set(properties)


def test_search(weaviate):
    assert WeaviateTool().run(action="search", class_name="Document", query="ada", limit=3) == [
        {"title": "Ada", "seen": str(ID)}
    ]
    weaviate.client.collections.get.assert_called_once_with("Document")
    weaviate.client.collections.get.return_value.query.near_text.assert_called_once_with(query="ada", limit=3)


def test_vector_search(weaviate):
    result = WeaviateTool().run(action="vector_search", class_name="Document", vector=[0.1, 0.2])
    assert result[0]["title"] == "Ada"
    weaviate.client.collections.get.return_value.query.near_vector.assert_called_once_with(
        near_vector=[0.1, 0.2], limit=10
    )


def test_add(weaviate):
    result = WeaviateTool().run(action="add", class_name="Document", data={"title": "Ada"})
    assert result == {"success": True, "uuid": str(ID)}
    weaviate.client.collections.get.return_value.data.insert.assert_called_once_with(properties={"title": "Ada"})


def test_get_schema_action_describes_the_database(weaviate):
    assert WeaviateTool().run(action="get_schema") == {
        "classes": [
            {"class": "Document", "description": "Texts", "properties": [{"name": "title", "dataType": ["text"]}]}
        ]
    }


@pytest.mark.parametrize("url,host,port,secure", [
    ("http://localhost:8080", "localhost", 8080, False),
    ("https://db.example.com", "db.example.com", 443, True),
])
def test_connects_to_an_own_server(weaviate, url, host, port, secure):
    WeaviateTool(url=url, api_key="k").client
    weaviate.connect_to_custom.assert_called_once_with(
        http_host=host, http_port=port, http_secure=secure,
        grpc_host=host, grpc_port=50051, grpc_secure=secure, auth_credentials="k",
    )


def test_grpc_port_can_be_set(weaviate, monkeypatch):
    monkeypatch.setenv("WEAVIATE_GRPC_PORT", "50060")
    WeaviateTool().client
    assert weaviate.connect_to_custom.call_args.kwargs["grpc_port"] == 50060
    assert weaviate.connect_to_custom.call_args.kwargs["auth_credentials"] is None


def test_connects_to_weaviate_cloud(weaviate):
    WeaviateTool(url="https://abc.c0.europe-west3.gcp.weaviate.cloud", api_key="k").client
    weaviate.connect_to_weaviate_cloud.assert_called_once_with(
        cluster_url="https://abc.c0.europe-west3.gcp.weaviate.cloud", auth_credentials="k"
    )


def test_a_failure_is_an_error_result(weaviate):
    weaviate.connect_to_custom.side_effect = RuntimeError("no connection")
    assert WeaviateTool().run(action="search", class_name="D", query="a") == [{"error": "no connection"}]
    assert WeaviateTool().run(action="get_schema") == {"error": "no connection"}


def test_weaviate_search_closes_the_connection(weaviate):
    assert weaviate_search("Document", "ada")[0]["title"] == "Ada"
    weaviate.client.close.assert_called_once_with()


def test_no_tool_takes_a_name_that_belongs_to_the_base_class():
    may_override = {"run", "validate", "to_model_output"}
    reserved = {
        name for name, value in vars(BaseTool).items()
        if not name.startswith("_") and (inspect.isfunction(value) or isinstance(value, classmethod))
    } - may_override
    assert "get_schema" in reserved
    taken, checked = [], 0
    for name in tools._TOOL_MAP:
        try:
            cls = getattr(tools, name)
        except ImportError:  # an optional package is missing
            continue
        if inspect.isclass(cls) and issubclass(cls, BaseTool):
            checked += 1
            taken += [f"{name}.{method}" for method in reserved if getattr(cls, method).__qualname__ != getattr(BaseTool, method).__qualname__]
    assert checked > 100
    assert taken == []
