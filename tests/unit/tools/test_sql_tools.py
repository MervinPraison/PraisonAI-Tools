"""The SQL tools with fake connections, and DuckDB and SQLite with real ones."""

import logging
import sys
import threading
from unittest.mock import MagicMock

import pytest

from praisonai_tools.tools.clickhouse_tool import ClickHouseTool, clickhouse_query
from praisonai_tools.tools import duckdb_tool
from praisonai_tools.tools.duckdb_tool import DuckDBTool, duckdb_query
from praisonai_tools.tools import _sql
from praisonai_tools.tools.mysql_tool import MySQLTool
from praisonai_tools.tools.pgvector_tool import PGVectorTool
from praisonai_tools.tools.postgres_tool import PostgresTool
from praisonai_tools.tools.redshift_tool import RedshiftTool, redshift_query
from praisonai_tools.tools.singlestore_tool import SingleStoreTool, singlestore_query
from praisonai_tools.tools.sqlite_tool import SQLiteTool

ROWS = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]


def _cursor_connection():
    connection = MagicMock(in_transaction=False, server_status=0)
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
    begin = [("BEGIN TRANSACTION READ ONLY",)] if tool.name == "duckdb" else []
    assert [call.args for call in execute.call_args_list] == (begin + [("SELECT 1",)]) * 3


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
        assert tool.query("SELECT x") == [{"error": "boom"}]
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


# --- query() reads ---

class Database:
    """A DB-API connection that notes what happens to it, in order."""

    closed, open = False, True

    def __init__(self):
        self.events, self.error = [], None
        self.description, self.rowcount = [("id",)], 1

    def __setattr__(self, name, value):
        if name == "readonly":
            self.events.append(f"readonly={value}")
        object.__setattr__(self, name, value)

    def cursor(self, dictionary=False):
        self.dictionary = dictionary
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def close(self):
        pass

    def is_connected(self):
        return True

    def begin(self):
        self.events.append("begin")

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")

    def execute(self, sql, values=None):
        self.events.append(sql)
        if self.error and "nope" in sql:
            raise self.error

    def fetchall(self):
        return [{"id": 1}] if self.dictionary else [(1,)]


# tool class, what comes before a query and what comes after it
READERS = [
    (PostgresTool, ["rollback", "readonly=True"], ["rollback", "readonly=None"]),
    (RedshiftTool, ["rollback", "readonly=True"], ["rollback", "readonly=None"]),
    (MySQLTool, ["rollback", "START TRANSACTION READ ONLY"], ["rollback"]),
    (SingleStoreTool, ["rollback", "begin"], ["rollback"]),
]


@pytest.fixture(params=READERS, ids=lambda case: case[0].name)
def reader(request, monkeypatch):
    tool_class, before, after = request.param
    for name in ("psycopg2", "mysql", "mysql.connector"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    tool = tool_class()
    tool._conn = Database()
    return tool, tool._conn, before, after


def test_a_query_runs_in_a_transaction_that_only_reads(reader):
    tool, database, before, after = reader
    assert tool.query("SELECT id FROM t LIMIT 5") == [{"id": 1}]
    assert database.events == [*before, "SELECT id FROM t LIMIT 5", *after]
    database.events.clear()
    assert tool.execute("DELETE FROM t")["success"]
    assert database.events == ["DELETE FROM t", "commit"]


def test_the_transaction_ends_after_an_error(reader):
    tool, database, before, after = reader
    database.error = RuntimeError("boom")
    assert tool.query("SELECT nope LIMIT 5") == [{"error": "boom"}]
    assert database.events == [*before, "SELECT nope LIMIT 5", *after]


@pytest.mark.parametrize("sql", [
    "SELECT id FROM t LIMIT 5;", "SELECT id FROM t LIMIT 5 ; \n", "SELECT 'a;b' LIMIT 5", "SELECT 'it''s; so' LIMIT 5",
    'SELECT id AS "a;b" FROM t LIMIT 5', "SELECT id FROM t -- all of them\nLIMIT 5", "SELECT 'C:\\x' LIMIT 5",
    "SELECT id FROM t LIMIT 5; -- it's a report", "SELECT id FROM t LIMIT 5; /* a */ -- b\n -- c;", "SELECT '; -- ' LIMIT 5",
])
def test_one_statement_runs(reader, sql):
    assert reader[0].query(sql) == [{"id": 1}]
    assert sql in reader[1].events


@pytest.mark.parametrize("sql", [
    "SELECT 1 LIMIT 5; SELECT 2", "SELECT 1 LIMIT 1; DELETE FROM t; COMMIT", "SELECT 1; COMMIT; DELETE FROM t LIMIT 5", "SELECT ';' /* ' */; SELECT 2 LIMIT 5 -- '",
    "SELECT '\\'; SELECT 2 LIMIT 5; -- '", "SELECT E'\\''; SELECT 2 LIMIT 5; --'", "SELECT 1 -- '\n; SELECT 2 LIMIT 5 -- '",
    "SELECT $$ ' $$; SELECT 2 LIMIT 5 -- '", "SELECT $\u20ac$ ' $\u20ac$; SELECT 2 LIMIT 5; SELECT ' '", "SELECT 1 # '\n; SELECT 2 LIMIT 5 -- '",
    "SELECT 1 LIMIT 5; -- a\nSELECT 2", "SELECT 1 LIMIT 5; -- a\rSELECT 2", "SELECT '; -- ' LIMIT 5; SELECT 2 -- '",
    "SELECT 1 LIMIT 5; /*! DROP TABLE t */", "SELECT 1 LIMIT 5; /* /* */ SELECT 2 */",
])
def test_several_statements_do_not_run(reader, sql):
    assert reader[0].query(sql) == [{"error": _sql.ONE_STATEMENT}]
    assert reader[1].events == []


# --- the first word ---

@pytest.mark.parametrize("sql", [
    "SHOW TABLES", "(SELECT 1)", "/* a */ -- b\n WITH q AS (SELECT 1) SELECT * FROM q", "describe t", "TABLE t",
    "VALUES (1)", "explain SELECT 1", "EXPLAIN ANALYZE SELECT 1", "EXPLAIN FORMAT=JSON SELECT 1", "EXPLAIN DELETE FROM t",
])
def test_statements_that_read(case, sql):
    assert case[0].query(sql) == ROWS


@pytest.mark.parametrize("sql", [
    "COPY (SELECT 1) TO 'x'", "UNLOAD ('SELECT 1') TO 'x'", "EXPORT DATABASE 'x'", "ATTACH 'x' AS b", "SET threads=1",
    "CREATE TEMP TABLE b AS SELECT 1", "CALL p()", "EXPLAIN ANALYZE COPY t TO 'x'", "EXPLAIN (ANALYZE) COPY t TO 'x'",
    "explain /* a */ analyse copy t to 'x'", "PRAGMA threads=1", "PRAGMA version_x", "SELECTED", "",
    "/* SELECT */ DROP TABLE t /* */ SELECT 1", "/* /* */ SELECT */ COPY t TO 'x'", "/*! DROP TABLE t */ SELECT 1",
    "/*M! DROP TABLE t */ SELECT 1", "-- \r COPY t TO 'x' /*\n SELECT 1 */", "-- a\rSELECT\nDROP TABLE t",
])
def test_other_statements_need_execute(case, sql):
    tool, _, _, execute, _ = case
    assert tool.query(sql or " ") == [{"error": _sql.ONLY_READS}]
    execute.assert_not_called()


def test_a_statement_without_rows_is_no_success():
    tool = SingleStoreTool()
    tool._conn = database = Database()
    database.description = None
    assert tool.query("WITH q AS (SELECT 1) DELETE FROM t") == [{"error": _sql.ONLY_READS}]


# --- one connection, several users ---

def test_open_work_on_the_connection_is_kept(reader):
    tool, database, _, _ = reader
    if tool.name == "mysql":
        database.in_transaction = True
    elif tool.name == "singlestore":
        database.server_status = 3
    else:
        database.info = MagicMock(transaction_status=2)
    assert tool.query("SELECT id FROM t LIMIT 5") == [{"error": _sql.OPEN}]
    assert database.events == []


@pytest.mark.parametrize("tool_class,method,arguments", [
    (RedshiftTool, "execute", ("nope",)), (PGVectorTool, "insert", ("nope", [1])),
])
@pytest.mark.parametrize("status,ends", [(3, True), (2, False)])
def test_a_failed_transaction_ends(tool_class, method, arguments, status, ends):
    tool = tool_class()
    tool._conn = database = Database()
    database.error, database.info = RuntimeError("boom"), MagicMock(transaction_status=status)
    assert getattr(tool, method)(*arguments) == {"error": "boom"}
    assert database.events[1:] == ["rollback"] * ends


@pytest.mark.parametrize("action", ["query", "execute"])
def test_a_call_waits_for_the_one_before_it(reader, action):
    tool, database, before, after = reader
    inside, go_on, execute = threading.Event(), threading.Event(), database.execute

    def slow(sql, values=None):
        execute(sql, values)
        if "slow" in sql:
            inside.set()
            go_on.wait(5)

    database.execute = slow
    database.is_connected = lambda: database.events.append("ping") or True
    ping = ["ping"] if tool.name == "mysql" else []
    first = threading.Thread(target=tool.query, args=("SELECT slow LIMIT 5",))
    second = threading.Thread(target=getattr(tool, action), args=("SELECT fast LIMIT 5",))
    first.start()
    assert inside.wait(5)
    second.start()
    second.join(0.1)
    assert database.events == [*ping, *before, "SELECT slow LIMIT 5"]
    go_on.set()
    first.join(5)
    second.join(5)
    end = [*before, "SELECT fast LIMIT 5", *after] if action == "query" else ["SELECT fast LIMIT 5", "commit"]
    assert database.events == [*ping, *before, "SELECT slow LIMIT 5", *after, *ping, *end]


@pytest.mark.parametrize("call", [
    lambda tool: tool.query("SELECT 1"), lambda tool: tool.execute("x"), lambda tool: tool.list_tables(),
], ids=["query", "execute", "list_tables"])
def test_duckdb_calls_wait(call):
    tool = DuckDBTool()
    tool._conn, execute = _duckdb_connection()
    second = threading.Thread(target=call, args=(tool,))
    with _sql.lock(tool._conn):
        second.start()
        second.join(0.1)
        execute.assert_not_called()
    second.join(5)
    execute.assert_called()


def test_an_error_about_reading_names_execute(reader):
    reader[1].error = RuntimeError("cannot run nope in a read-only transaction\n")
    assert reader[0].query("SELECT nope LIMIT 5") == [
        {"error": f"cannot run nope in a read-only transaction. {_sql.USE_EXECUTE}"}]


def test_the_limit_is_part_of_the_statement():
    for tool in (PostgresTool(), MySQLTool()):
        tool._conn = Database()
        tool._get_connection = lambda tool=tool: tool._conn
        assert tool.run(sql="SELECT id FROM t; ", limit=7) == [{"id": 1}]
        assert "SELECT id FROM t LIMIT 7" in tool._conn.events
        assert tool.run(sql="SELECT id FROM t", limit="1; SELECT 2") == [{"error": _sql.ONE_STATEMENT}]


def test_mysql_names_and_files():
    for tool in (MySQLTool(), SingleStoreTool()):
        tool._conn = Database()
        tool._get_connection = lambda tool=tool: tool._conn
        assert tool.query("SELECT `a;b`, 'into' FROM t LIMIT 5") == [{"id": 1}]
        assert tool.query("SELECT pinto, t.pinto FROM t LIMIT 5") == [{"id": 1}]
        for sql in ("SELECT 1 LIMIT 5 INTO OUTFILE 'x'", "SELECT 1 /*! into DUMPFILE 'x' */ LIMIT 5",
                    "SELECT 1 LIMIT 1 /*!50000INTO OUTFILE 'x' */", "SELECT 1.0INTO OUTFILE 'x' LIMIT 1",
                    "SELECT \\NINTO OUTFILE 'x' LIMIT 1", "SELECT 1.e5INTO OUTFILE 'x' LIMIT 1"):
            assert "Use execute()" in tool.query(sql)[0]["error"]
    tool = MySQLTool()
    tool._conn = Database()
    tool._get_connection = lambda: tool._conn
    for table in ("users", "shop.users", "`my table`", "`say``hi`"):
        assert tool.describe_table(table)["table"] == table
        assert f"DESCRIBE {table}" in tool._conn.events
    assert "Not a table" in tool.describe_table("users; SELECT 1")["error"]


def test_pgvector_names():
    tool = PGVectorTool()
    tool._conn = database = Database()
    for table in ("documents", "app.documents", '"My Table"', '"say""hi"'):
        assert tool.search(table, [1, 2]) == [{"id": 1}]
        assert database.events[:2] == ["rollback", "readonly=True"] and f"FROM {table} ORDER" in database.events[2]
        database.events.clear()
        assert tool.insert(table, [1], {"title": "a"}, column="vec") == {"success": True}
        assert database.events == [f"INSERT INTO {table} (title, vec) VALUES (%s, %s)", "commit"]
        database.events.clear()
    for answer in (tool.search("a, b", [1])[0], tool.search("a", [1], column="b, c")[0], tool.insert("a b", [1]),
                   tool.insert("a", [1], {"b) c": 1}), tool.search('"a";"b"', [1])[0], tool.search('"a""', [1])[0], tool.search('"a"b"', [1])[0]):
        assert "Not a table or column name" in answer["error"]
    for name in ("a; DELETE FROM b; --", 'a"; DELETE FROM b; --', "a (id) VALUES (1); DELETE FROM b; COMMIT; --"):
        for answer in (tool.search(name, [1])[0], tool.search("a", [1], column=name)[0], tool.insert(name, [1]),
                       tool.insert("a", [1], column=name), tool.insert("a", [1], {name: 1})):
            assert "Not a table or column name" in answer["error"]
    assert database.events == []


def test_clickhouse_reads_only():
    class Refused(Exception):
        code = 164

    tool = ClickHouseTool()
    tool._client = client = MagicMock()
    client.execute.return_value = ([(1,)], [("id", "Int")])
    assert tool.query("SELECT 1") == [{"id": 1}]
    assert client.execute.call_args.kwargs == {"with_column_types": True, "settings": {"readonly": 2}}
    for own_setting, answer in ((1, [{"id": 1}]), (0, [{"error": "refused"}])):
        client.execute.side_effect = [Refused("refused"), [(own_setting,)], ([(1,)], [("id", "Int")])]
        assert tool.query("SELECT 1") == answer


def test_sqlite_query_runs_one_select():
    tool = SQLiteTool()
    tool.execute("CREATE TABLE t (id int)")
    tool.execute("INSERT INTO t VALUES (1)")
    for sql in ("SELECT 1; DELETE FROM t", "DELETE FROM t", "WITH q AS (SELECT 1) DELETE FROM t"):
        assert "error" in tool.query(sql)[0]
    assert tool.query("SELECT id FROM t") == [{"id": 1}]


def test_duckdb_query_reads():
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    tool = DuckDBTool()
    assert tool.execute("CREATE TABLE t AS SELECT 1 AS id, 'a;b' AS note") == {"success": True}
    assert tool.query("SELECT 1; COMMIT; DELETE FROM t") == [{"error": _sql.ONE_STATEMENT}]
    assert "Use execute()" in tool.query("DELETE FROM t")[0]["error"]
    for sql in ("SELECT id FROM t WHERE note = 'a;b' -- x;", "FROM t SELECT id;", "WITH q AS (FROM t) SELECT id FROM q"):
        assert tool.query(sql) == [{"id": 1}]
    for sql in (
        "SHOW TABLES",
        "DESCRIBE t",
        "SUMMARIZE t",
        "PRAGMA table_info('t')",
        "PRAGMA version",
        "PIVOT t ON note",
        "PIVOT t ON note;",
        "PIVOT t ON note ; \n",
        "PIVOT t ON note -- pivot; not a second statement",
        "SELECT * FROM (PIVOT t ON note) AS p",
        "WITH p AS (PIVOT t ON note) SELECT * FROM p",
        "UNPIVOT t ON id",
        "EXPLAIN ANALYZE FROM t",
    ):
        assert "error" not in tool.query(sql)[0]
    assert tool.query("SHOW TABLES")[0]["name"] == "t"
    assert "error" in tool.query("PIVOT t ON note -- ';\nDELETE FROM t")[0]
    assert "error" in tool.query("SELECT 1 -- pivot '\n; DELETE FROM t")[0]
    assert len(tool.query("SELECT * FROM t")) == 1
    assert tool.query("SELECT nope FROM t")[0]["error"] and tool.execute("INSERT INTO t VALUES (2, 'c')") == {"success": True}
    assert len(tool.query("SELECT * FROM t")) == 2


def test_duckdb_parser_error_is_not_one_statement():
    pytest.importorskip("duckdb")
    err = DuckDBTool().query("SELECT 1 +")[0]["error"]
    assert _sql.ONE_STATEMENT not in err


def test_duckdb_multivalue_pivot_column():
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    tool = DuckDBTool()
    tool.execute("CREATE TABLE pv AS SELECT 1 AS id, 'a' AS c1, 'b' AS c2")
    assert "error" not in tool.query("PIVOT pv ON c1, c2")[0]


@pytest.mark.parametrize("sql", [
    "PIVOT t ON note; DELETE FROM t", "DELETE FROM t; PIVOT t ON note", "PIVOT t ON note; PIVOT t ON id",
    "PIVOT t ON note; DELETE FROM t;", "PIVOT t ON note; PIVOT t ON id;", "PIVOT t ON note; COMMIT",
    "SELECT 1; CREATE TABLE u AS PIVOT t ON note", "CREATE TYPE m AS ENUM ('a'); PIVOT t ON note",
])
def test_duckdb_pivot_with_a_second_statement_does_not_run(sql):
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    tool = DuckDBTool()
    tool.execute("CREATE TABLE t AS SELECT 1 AS id, 'a' AS note")
    assert not duckdb_tool._is_one_statement(tool.conn.extract_statements(sql))
    assert "error" in tool.query(sql)[0]
    assert tool.query("FROM t") == [{"id": 1, "note": "a"}]
