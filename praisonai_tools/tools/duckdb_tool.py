"""DuckDB Tool for PraisonAI Agents.

Execute SQL queries on DuckDB.

Usage:
    from praisonai_tools import DuckDBTool
    
    duckdb = DuckDBTool()
    results = duckdb.query("SELECT * FROM 'data.parquet'")
"""

import logging
import re
from typing import Any, Dict, List

from praisonai_tools.tools import _sql
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

_READS = (r"from|pivot|unpivot|summarize|pragma\s+(?:table_info|storage_info|metadata_info|database_list|database_size|"
          r"show_tables|show_tables_expanded|version|platform|user_agent|functions|collations)")


def _duckdb_pivot_keyword_outside_comments(sql: str) -> bool:
    """``PIVOT`` as SQL syntax, not only the word inside a ``--`` comment."""
    without_comments = re.sub(r"--[^\r\n]*", "", _sql._mask_quoted_literals(sql))
    return bool(re.search(r"(?is)\bpivot\b", without_comments))


def _duckdb_pivot_preparer_false_positive(sql: str, count: int) -> bool:
    """True when ``extract_statements`` over-counts one user ``PIVOT`` statement."""
    if count < 2 or not _duckdb_pivot_keyword_outside_comments(sql):
        return False
    if _sql.extra_statement_after_line_comments(sql):
        return False
    try:
        _sql.assert_single_user_statement(sql)
        return True
    except ValueError:
        pass
    if "--" not in sql:
        return False
    try:
        _sql.assert_single_user_statement(sql, strip_line_comments=True)
    except ValueError:
        return False
    return True


def _duckdb_preparser_statement_count(conn, sql: str) -> int:
    """``extract_statements`` count, with a PIVOT-specific false-positive adjustment."""
    count = len(conn.extract_statements(sql))
    if count <= 1:
        return count
    if _duckdb_pivot_preparer_false_positive(sql, count):
        return 1
    return count


class DuckDBTool(BaseTool):
    """Tool for DuckDB analytics."""
    
    name = "duckdb"
    description = "Execute SQL queries on DuckDB for analytics."
    approval_actions = {"query": "high", "execute": "high", "list_tables": None}
    
    def __init__(self, database: str = ":memory:"):
        self.database = database
        self._conn = None
        super().__init__()
    
    @property
    def conn(self):
        if self._conn is None:
            try:
                import duckdb
            except ImportError:
                raise ImportError("duckdb not installed. Install with: pip install duckdb")
            self._conn = duckdb.connect(self.database)
        return self._conn
    
    run = _sql.run
    
    def query(self, sql: str) -> List[Dict[str, Any]]:
        """Execute one SQL query in a read-only transaction."""
        if not sql:
            return [{"error": "sql is required"}]
        
        try:
            _sql.check_reads(sql, _READS)
            with _sql.lock(self.conn):
                if _duckdb_preparser_statement_count(self.conn, sql) > 1:
                    raise ValueError(_sql.ONE_STATEMENT)
                self.conn.execute("BEGIN TRANSACTION READ ONLY")
                try:
                    return self.conn.execute(sql).fetchdf().to_dict(orient="records")
                finally:
                    self.conn.rollback()
        except Exception as e:
            logger.error(f"DuckDB query error: {e}")
            hint = f". {_sql.USE_EXECUTE}" if "read-only" in str(e) else ""
            return [{"error": f"{e}{hint}"}]
    
    def execute(self, sql: str) -> Dict[str, Any]:
        """Execute SQL statement."""
        if not sql:
            return {"error": "sql is required"}
        
        try:
            with _sql.lock(self.conn):
                self.conn.execute(sql)
            return {"success": True}
        except Exception as e:
            logger.error(f"DuckDB execute error: {e}")
            return {"error": str(e)}
    
    def list_tables(self) -> List[Dict[str, Any]]:
        """List tables."""
        try:
            with _sql.lock(self.conn):
                result = self.conn.execute("SHOW TABLES").fetchall()
            return [{"table_name": r[0]} for r in result]
        except Exception as e:
            logger.error(f"DuckDB list_tables error: {e}")
            return [{"error": str(e)}]


def duckdb_query(sql: str) -> List[Dict[str, Any]]:
    """Query DuckDB."""
    return DuckDBTool().query(sql=sql)
