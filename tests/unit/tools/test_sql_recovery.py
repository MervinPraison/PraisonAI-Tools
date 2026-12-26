"""The SQL tools end the transaction after each call. A small double follows the rules of the servers."""

import sqlite3
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor

import pytest

from praisonai_tools.tools.clickhouse_tool import ClickHouseTool
from praisonai_tools.tools.mysql_tool import MySQLTool
from praisonai_tools.tools.pgvector_tool import PGVectorTool
from praisonai_tools.tools.postgres_tool import PostgresTool
from praisonai_tools.tools.redshift_tool import RedshiftTool
from praisonai_tools.tools.singlestore_tool import SingleStoreTool
from praisonai_tools.tools.sqlite_tool import SQLiteTool
from praisonai_tools.tools.sqlite_vector_tool import SQLiteVectorTool


class Cursor:
    rowcount = 1

    def __init__(self, connection, dictionary=False):
        self.connection, self.dictionary = connection, dictionary

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.close()

    def close(self):
        pass

    def execute(self, sql, arguments=None):
        connection = self.connection
        if connection.lost:
            connection.closed, connection.open = 2, False  # the driver notices the loss only now
            raise RuntimeError("server closed the connection")
        if connection.aborted:
            raise RuntimeError("current transaction is aborted, commands ignored until end of transaction block")
        connection.in_transaction = True
        if "missing" in sql:
            connection.aborted = connection.server.postgres
            raise RuntimeError('relation "missing" does not exist')
        self.description = [("table_name",)]

    def fetchall(self):
        return [{"table_name": "docs"}] if self.dictionary else [("docs", "BASE TABLE", "YES", None)]


class Connection:
    def __init__(self, server):
        self.server = server
        self.lost = self.aborted = self.in_transaction = False
        self.closed, self.open = 0, True  # psycopg2 has the first, pymysql the second
        self.commits = 0

    @property
    def info(self):
        if not self.server.postgres:
            raise AttributeError("info")
        status = 3 if self.aborted else 2 if self.in_transaction else 0
        return types.SimpleNamespace(transaction_status=status)

    def begin(self):
        self.in_transaction = True

    def is_connected(self):
        return not self.lost

    def cursor(self, **options):
        return Cursor(self, **options)

    def commit(self):
        self.commits += 1
        self.in_transaction = False

    def rollback(self):
        if self.closed:
            raise RuntimeError("connection already closed")
        self.aborted = self.in_transaction = False

    def close(self):
        self.lost = True


class Server(types.ModuleType):
    """Stands in for the driver module and keeps the connections that were made."""

    def __init__(self, postgres):
        super().__init__("driver")
        self.postgres, self.connections = postgres, []

    def connect(self, *arguments, **options):
        self.connections.append(Connection(self))
        return self.connections[-1]


LOGIN = {"host": "h", "user": "u", "password": "p", "database": "d"}
CASES = {
    "postgres": (PostgresTool, "psycopg2", lambda tool, table: tool.query(f"SELECT * FROM {table}")),
    "redshift": (RedshiftTool, "psycopg2", lambda tool, table: tool.query(f"SELECT * FROM {table}")),
    "pgvector": (PGVectorTool, "psycopg2", lambda tool, table: tool.search(table, [1.0])),
    "mysql": (MySQLTool, "mysql.connector", lambda tool, table: tool.query(f"SELECT * FROM {table}")),
    "singlestore": (SingleStoreTool, "pymysql", lambda tool, table: tool.query(f"SELECT * FROM {table}")),
}


@pytest.fixture(params=CASES.values(), ids=CASES.keys())
def case(request, monkeypatch):
    tool_class, module, read = request.param
    server = Server(postgres=module == "psycopg2")
    if module == "mysql.connector":
        package = types.ModuleType("mysql")
        package.connector = server
        monkeypatch.setitem(sys.modules, "mysql", package)
    monkeypatch.setitem(sys.modules, module, server)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return tool_class(**LOGIN), server, read


def test_a_call_after_a_failed_read_works(case):
    tool, server, read = case
    assert "missing" in read(tool, "missing")[0]["error"]
    assert read(tool, "docs")[0]["table_name"] == "docs"
    assert len(server.connections) == 1


def test_a_read_leaves_no_transaction_open(case):
    tool, server, read = case
    read(tool, "docs")
    assert server.connections[0].in_transaction is False


def test_a_call_after_a_failed_write_works(case):
    tool, server, read = case
    if isinstance(tool, PGVectorTool):
        result = tool.insert("missing", [1.0])
    else:
        result = tool.execute("DELETE FROM missing")
    assert "missing" in result["error"]
    assert server.connections[0].commits == 0
    assert read(tool, "docs")[0]["table_name"] == "docs"


def test_a_write_is_committed(case):
    tool, server, _ = case
    if isinstance(tool, PGVectorTool):
        result = tool.insert("docs", [1.0])
    else:
        result = tool.execute("DELETE FROM docs")
    assert result["success"] is True
    assert server.connections[0].commits == 1


def test_a_lost_connection_is_replaced(case):
    tool, server, read = case
    read(tool, "docs")
    server.connections[0].lost = True
    first = read(tool, "docs")[0]  # some tools notice the loss only now
    assert "table_name" in first or first == {"error": "server closed the connection"}
    assert read(tool, "docs")[0]["table_name"] == "docs"
    assert len(server.connections) == 2


def test_a_write_on_a_lost_connection_is_an_error(case):
    tool, server, read = case
    read(tool, "docs")
    server.connections[0].lost = True
    if isinstance(tool, PGVectorTool):
        result = tool.insert("docs", [1.0])
    else:
        result = tool.execute("DELETE FROM docs")
    assert result.get("success") or result == {"error": "server closed the connection"}
    assert read(tool, "docs")[0]["table_name"] == "docs"


def test_a_method_given_to_an_agent_keeps_its_approval_level(case):
    from praisonaiagents.approval.utils import action_approval_risk
    tool, _, _ = case
    for name, level in tool.approval_actions.items():
        assert action_approval_risk(getattr(tool, name), {}) == level, name


def test_a_read_does_not_undo_a_write_of_another_thread(case):
    """The calls share one connection, so the rollback of one must not reach into another."""
    tool, server, read = case
    read(tool, "docs")
    connection = server.connections[0]
    order = []
    commit, rollback = connection.commit, connection.rollback

    def slow_commit():
        order.append("commit starts")
        time.sleep(0.05)
        order.append("commit ends")
        commit()

    connection.commit = slow_commit
    connection.rollback = lambda: (order.append("rollback"), rollback())
    write = (lambda: tool.insert("docs", [1.0])) if isinstance(tool, PGVectorTool) else (lambda: tool.execute("DELETE FROM docs"))
    threads = [threading.Thread(target=write), threading.Thread(target=lambda: read(tool, "docs"))]
    for thread in threads:
        thread.start()
        time.sleep(0.01)
    for thread in threads:
        thread.join()
    assert order.index("commit ends") == order.index("commit starts") + 1


def test_no_connection_is_an_error(case, monkeypatch):
    tool, server, read = case

    def refuse(*arguments, **options):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(server, "connect", refuse)
    assert read(tool, "docs") == [{"error": "connection refused"}]


def test_tables_of_postgres_and_mysql(case):
    """The other two reads end their transaction as well."""
    tool, server, _ = case
    if not isinstance(tool, (PostgresTool, MySQLTool)):
        pytest.skip("has no describe_table")
    assert tool.list_tables()[0]["table_name"] == "docs"
    assert server.connections[0].in_transaction is False
    assert tool.describe_table("docs")["table"] == "docs"
    assert server.connections[0].in_transaction is False


def test_a_postgres_tool_that_could_not_be_made_is_cleaned_up_quietly(monkeypatch):
    monkeypatch.setenv("POSTGRES_PORT", "not a number")
    with pytest.raises(ValueError):
        PostgresTool()
    PostgresTool.__new__(PostgresTool).close()  # what __del__ calls: no AttributeError


def test_a_failed_write_in_sqlite_does_not_lock_the_file(tmp_path):
    path = str(tmp_path / "a.db")
    tool = SQLiteTool(path)
    tool.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)")
    assert tool.execute("INSERT INTO a VALUES (1)") == {"success": True, "rows_affected": 1}
    assert "UNIQUE" in tool.execute("INSERT INTO a VALUES (1)")["error"]

    other = sqlite3.connect(path, timeout=0.1)
    with other:
        other.execute("INSERT INTO a VALUES (2)")
    other.close()
    assert tool.query("SELECT x FROM a") == [{"x": 1}, {"x": 2}]


def test_a_failed_write_keeps_a_sqlite_database_in_memory():
    tool = SQLiteTool(":memory:")
    tool.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)")
    tool.execute("INSERT INTO a VALUES (1)")
    assert "UNIQUE" in tool.execute("INSERT INTO a VALUES (1)")["error"]
    assert tool.query("SELECT x FROM a") == [{"x": 1}]


def test_returning_in_sqlite_saves_the_rows():
    tool = SQLiteTool(":memory:")
    tool.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)")
    assert tool.execute("INSERT INTO a VALUES (1), (2) RETURNING x")["success"] is True
    assert tool.query("SELECT x FROM a") == [{"x": 1}, {"x": 2}]


def test_sqlite_from_several_threads():
    """An agent runs tools in worker threads."""
    tool = SQLiteTool(":memory:")
    tool.execute("CREATE TABLE a (x INTEGER)")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda x: tool.execute(f"INSERT INTO a VALUES ({x})"), range(100)))
    assert results == [{"success": True, "rows_affected": 1}] * 100
    assert tool.query("SELECT COUNT(*) AS n FROM a") == [{"n": 100}]


def test_a_failed_add_of_vectors_does_not_lock_the_file(tmp_path):
    path = str(tmp_path / "a.db")
    tool = SQLiteVectorTool(path)
    assert tool.add("docs", ["a"], [[1.0]], ["1"])["success"] is True
    assert "error" in tool.add("docs", ["b", "c"], [[1.0]], ["2", "3"])

    other = sqlite3.connect(path, timeout=0.1)
    with other:
        other.execute("INSERT INTO collections (name) VALUES ('other')")
    assert other.execute("SELECT id FROM vectors").fetchall() == [("1",)]
    other.close()


def test_vectors_after_a_first_call_on_a_locked_file(tmp_path, monkeypatch):
    tool = SQLiteVectorTool(str(tmp_path / "a.db"))

    def locked():
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as patch:
        patch.setattr(tool, "_init_schema", locked)
        assert "locked" in tool.create_collection("docs")["error"]
    assert tool.create_collection("docs")["success"] is True


def test_clickhouse_calls_from_several_threads_run_one_after_the_other():
    """A second call on the same connection would get the rows of the first."""
    tool, running, most = ClickHouseTool(), [], []

    def execute(sql, **options):
        running.append(sql)
        most.append(len(running))
        time.sleep(0.005)
        running.pop()
        raise RuntimeError("no server")

    tool._client = types.SimpleNamespace(execute=execute)
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(tool.query, ["SELECT 1"] * 8)) == [[{"error": "no server"}]] * 8
    assert max(most) == 1
