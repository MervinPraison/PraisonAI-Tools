"""Redshift, SingleStore, DuckDB and ClickHouse tools with fake connections."""

import logging
import sys
from unittest.mock import MagicMock

import pytest

from praisonai_tools.tools.clickhouse_tool import ClickHouseTool, clickhouse_query
from praisonai_tools.tools.duckdb_tool import DuckDBTool, duckdb_query
from praisonai_tools.tools.redshift_tool import RedshiftTool, redshift_query
from praisonai_tools.tools.singlestore_tool import SingleStoreTool, singlestore_query

ROWS = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]


def _cursor_connection():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    connection.cursor.return_value.__exit__.return_value = False
    cursor.description = [("id",), ("name",)]
    cursor.fetchall.return_value = [(1, "a"), (2, "b")]
    cursor.rowcount = 2
    return connection, cursor.execute


def _duckdb_connection():
    connection = MagicMock()
    connection.execute.return_value.fetchdf.return_value.to_dict.return_value = ROWS
    connection.execute.return_value.fetchall.return_value = [("users",)]
    return connection, connection.execute


def _clickhouse_client():
    client = MagicMock()
    client.execute.return_value = ([(1, "a"), (2, "b")], [("id", "Int"), ("name", "String")])
    return client, client.execute


# tool class, label in the log, SDK module, its connect function, fake connection, answer of execute()
TOOLS = [
    (RedshiftTool, "Redshift", "psycopg2", "connect", _cursor_connection, {"success": True}),
    (SingleStoreTool, "SingleStore", "pymysql", "connect", _cursor_connection,
     {"success": True, "affected_rows": 2}),
    (DuckDBTool, "DuckDB", "duckdb", "connect", _duckdb_connection, {"success": True}),
    (ClickHouseTool, "ClickHouse", "clickhouse_driver", "Client", _clickhouse_client, {"success": True}),
]


@pytest.fixture(params=TOOLS, ids=lambda case: case[0].name)
def case(request, monkeypatch):
    tool_class, label, module, connect, fake, answer = request.param
    connection, execute = fake()
    sdk = MagicMock()
    getattr(sdk, connect).return_value = connection
    monkeypatch.setitem(sys.modules, module, sdk)
    return tool_class(), label, connection, execute, answer


def test_query(case):
    tool, _, _, execute, _ = case
    assert tool.query("SELECT 1") == ROWS
    assert tool.run(sql="SELECT 1") == ROWS
    assert tool.run(action="QUERY", sql="SELECT 1", ignored=1) == ROWS
    assert [call.args for call in execute.call_args_list] == [("SELECT 1",)] * 3


def test_execute(case):
    tool, _, connection, execute, answer = case
    assert tool.execute("DELETE FROM t") == answer
    assert tool.run(action="execute", sql="DELETE FROM t") == answer
    execute.assert_called_with("DELETE FROM t")
    committed = 2 if tool.name in ("redshift", "singlestore") else 0
    assert connection.commit.call_count == committed


def test_list_tables(case):
    tool, _, _, execute, _ = case
    expected = [{"table_name": "users"}] if tool.name == "duckdb" else ROWS
    assert tool.list_tables() == tool.run(action="list-tables") == expected
    sql = execute.call_args.args[0]
    assert ("information_schema.tables" in sql) if tool.name == "redshift" else sql == "SHOW TABLES"


def test_missing_sql_and_unknown_action(case):
    tool, _, _, execute, _ = case
    for sql in (None, ""):
        assert tool.run(sql=sql) == [{"error": "sql is required"}]
        assert tool.run(action="execute", sql=sql) == {"error": "sql is required"}
    assert tool.run(action="Drop-All") == {"error": "Unknown action: drop_all"}
    execute.assert_not_called()


def test_errors_are_returned_and_logged(case, caplog):
    tool, label, _, execute, _ = case
    execute.side_effect = RuntimeError("boom")
    with caplog.at_level(logging.ERROR):
        assert tool.query("x") == [{"error": "boom"}]
        assert tool.execute("x") == {"error": "boom"}
    assert [(r.name, r.getMessage()) for r in caplog.records] == [
        (type(tool).__module__, f"{label} query error: boom"),
        (type(tool).__module__, f"{label} execute error: boom"),
    ]


def test_schema(case):
    tool = case[0]
    assert type(tool).validate_class() and tool.validate()
    parameters = tool.get_schema()["function"]["parameters"]
    assert list(parameters["properties"]) == ["action", "sql"]
    assert parameters["required"] == []


@pytest.mark.parametrize("helper,module", [
    (redshift_query, "psycopg2"), (singlestore_query, "pymysql"),
    (duckdb_query, "duckdb"), (clickhouse_query, "clickhouse_driver"),
])
def test_missing_package(monkeypatch, helper, module):
    monkeypatch.setitem(sys.modules, module, None)
    assert "not installed" in helper("SELECT 1")[0]["error"]
