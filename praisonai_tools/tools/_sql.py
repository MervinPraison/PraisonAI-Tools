"""Shared parts of the SQL database tools."""

import functools
import inspect
import logging
import re
import threading
import weakref
from contextlib import contextmanager, suppress
from typing import Any, Callable, Dict, List, Optional, Union

from praisonai_tools.tools.base import BaseTool

ONE_STATEMENT = ("query() runs one statement. Run several one by one, and leave out comments and "
                 "backslashes when a text holds a semicolon")
USE_EXECUTE = "Use execute() for statements that change data"
ONLY_READS = f"query() only reads. {USE_EXECUTE}"
_UNCLEAR = re.compile(r"--|/\*|#|`|\$")  # after one of these a quote may be no quote
OPEN = "A transaction is open on this connection. Commit it or roll it back, then call query()"
_READS = "select|with|show|desc|describe|values|table"  # and explain
_SKIP = r"(?:[\s(]|--[^\r\n]*\r?\n|/\*(?!M?!)(?:(?!\*/|/\*).)*\*/)*"  # spaces, brackets and comments
_LOCKS: "weakref.WeakKeyDictionary[Any, Any]" = weakref.WeakKeyDictionary()


def lock(conn: Any) -> Any:
    """The lock of a connection: one call at a time uses its transaction."""
    return _LOCKS.setdefault(conn, threading.RLock())


def one_at_a_time(method):
    """Run one call of the tool at a time: the calls share one connection."""
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with lock(self):
            return method(self, *args, **kwargs)
    # Without __wrapped__ an agent finds the tool, and its approval_actions, through the bound method.
    call.__signature__ = inspect.signature(method)
    del call.__wrapped__
    return call


def undo(conn: Any) -> None:
    """End the transaction of ``conn`` after an error. A lost connection has none."""
    if conn is not None:
        with lock(conn), suppress(Exception):
            conn.rollback()


def check_reads(sql: str, more: str = "") -> None:
    """Raise unless ``sql`` starts with a word that reads: one for all tools, or one of ``more`` (``"from|pivot"``)."""
    words = rf"(?:{_READS}{more and '|'}{more})\b"
    # EXPLAIN ANALYZE runs the statement, so the word after it counts too
    first = rf"{_SKIP}(?:(?:explain\b{_SKIP}(?:analy[sz]e\b{_SKIP})?)?{words}|explain\b(?!.*analy[sz]e))"
    if not re.match(first, sql, re.IGNORECASE | re.DOTALL):
        raise ValueError(ONLY_READS)


def _mask_quoted_literals(sql: str, *, mysql_backticks: bool = False) -> str:
    return re.sub(
        r"'[^']*'|\"[^\"]*\"" + ("|`[^`]*`" if mysql_backticks else ""),
        "''",
        sql,
    )


def extra_statement_after_line_comments(sql: str, *, mysql_backticks: bool = False) -> bool:
    """True when ``--`` removal would hide a second statement (e.g. newline ``DELETE``)."""
    stripped = re.sub(r"--[^\r\n]*", "", _mask_quoted_literals(sql, mysql_backticks=mysql_backticks))
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False
    write_start = re.compile(
        r"(?i)^(?:;|\s)*(?:delete|update|insert|create|drop|alter|truncate|merge|attach|detach|copy|call)\b",
    )
    return any(write_start.match(ln) for ln in lines[1:])


def assert_single_user_statement(
    sql: str,
    *,
    mysql_backticks: bool = False,
    strip_line_comments: bool = False,
) -> None:
    """Raise ``ONE_STATEMENT`` when ``sql`` looks like more than one user statement."""
    code = _mask_quoted_literals(sql, mysql_backticks=mysql_backticks)
    if "\\" in sql:
        code = sql
    elif strip_line_comments and "--" in code:
        code = re.sub(r"--[^\r\n]*", "", code)
    elif _UNCLEAR.search(code):
        code = sql
    _, _, rest = code.rstrip("; \t\r\n").partition(";")
    if ";" in rest or not re.fullmatch(rf"{_SKIP}(?:--[^\r\n]*)?", rest, re.DOTALL):
        raise ValueError(ONE_STATEMENT)


def _status(conn: Any) -> Any:
    """The transaction of a psycopg2 connection: 2 is open, 3 has failed."""
    return getattr(getattr(conn, "info", None), "transaction_status", None)


@contextmanager
def change(conn: Any):
    """Run the block alone on ``conn``. A transaction that failed ends, so that the next call works."""
    with lock(conn):
        try:
            yield
        except Exception:
            if _status(conn) in (3, None):  # None: a MySQL connection
                undo(conn)
            raise


@contextmanager
def read_only(conn: Any, sql: str = "", begin: Optional[Callable[[], Any]] = None):
    """Run the block in a read-only transaction that ends with it, after a check that ``sql`` is one statement.

    ``begin`` starts the transaction of a MySQL connection. Without it, ``conn`` is a psycopg2 connection.
    """
    if sql:
        check_reads(sql)
    assert_single_user_statement(sql, mysql_backticks=bool(begin))
    code = re.sub(r"'[^']*'|\"[^\"]*\"" + ("|`[^`]*`" if begin else ""), "''", sql)
    if "\\" in sql or _UNCLEAR.search(code):
        code = sql
    if begin and re.search(r"(?:(?<![^\W\d])|\\N)into\b", code, re.IGNORECASE):  # also 1INTO and \NINTO, not pinto
        raise ValueError("query() only reads. Use execute() for SELECT ... INTO, and leave out comments with that word")
    with lock(conn):
        # mysql.connector has in_transaction, pymysql has server_status
        if _status(conn) == 2 or begin and (
                getattr(conn, "in_transaction", False) or getattr(conn, "server_status", 0) & 1):
            raise ValueError(OPEN)
        conn.rollback()
        try:
            if begin:
                begin()
            else:
                conn.readonly = True
            yield
        except Exception as e:
            if re.search("read.only", str(e), re.IGNORECASE):
                raise ValueError(f"{str(e).strip()}. {USE_EXECUTE}") from e
            raise
        finally:
            with suppress(Exception):  # a lost connection must not hide the error of the block
                conn.rollback()
                if not begin:
                    conn.readonly = None


def identifier(name: str, quote: str = '"') -> str:
    """``name`` when it is the name of a table or column, such as ``users``, ``app.users`` or ``"My Table"``."""
    part = rf"(?:[\w$]+|{quote}(?:[^{quote}\\;]|{quote}{quote})+{quote})"
    if not re.fullmatch(rf"{part}(?:\.{part})*", name):
        raise ValueError(f"Not a table or column name: {name[:80]}")
    return name


# No docstring: BaseTool would read it into the tool schema.
# Each tool binds this itself, because BaseTool.validate_class() looks for run() on the class.
def run(
    self,
    action: str = "query",
    sql: Optional[str] = None,
    **kwargs
) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
    action = action.lower().replace("-", "_")
    
    if action == "query":
        return self.query(sql=sql)
    elif action == "execute":
        return self.execute(sql=sql)
    elif action == "list_tables":
        return self.list_tables()
    else:
        return {"error": f"Unknown action: {action}"}


class CursorSQLTool(BaseTool):
    """Base for tools whose ``conn`` is a DB-API connection with cursors."""
    
    _label: str
    _logger: logging.Logger
    
    def query(self, sql: str) -> List[Dict[str, Any]]:
        """Execute one SQL query that reads."""
        if not sql:
            return [{"error": "sql is required"}]
        
        try:
            with self._reading(sql), self.conn.cursor() as cursor:
                cursor.execute(sql)
                if not cursor.description:
                    raise ValueError(ONLY_READS)
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as e:
            self._logger.error(f"{self._label} query error: {e}")
            return [{"error": str(e)}]
    
    def execute(self, sql: str) -> Dict[str, Any]:
        """Execute SQL statement."""
        if not sql:
            return {"error": "sql is required"}
        
        try:
            with change(self.conn), self.conn.cursor() as cursor:
                cursor.execute(sql)
                self.conn.commit()
                return self._executed(cursor)
        except Exception as e:
            self._logger.error(f"{self._label} execute error: {e}")
            return {"error": str(e)}
    
    def _reading(self, sql: str) -> Any:
        return read_only(self.conn, sql)
    
    def _executed(self, cursor) -> Dict[str, Any]:
        return {"success": True}
