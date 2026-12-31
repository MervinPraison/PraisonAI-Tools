"""DuckDB Tool for PraisonAI Agents.

Execute SQL queries on DuckDB.

Usage:
    from praisonai_tools import DuckDBTool
    
    duckdb = DuckDBTool()
    results = duckdb.query("SELECT * FROM 'data.parquet'")
"""

import logging
from typing import Any, Dict, List

from praisonai_tools.tools import _sql
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)

_READS = (r"from|pivot|unpivot|summarize|pragma\s+(?:table_info|storage_info|metadata_info|database_list|database_size|"
          r"show_tables|show_tables_expanded|version|platform|user_agent|functions|collations)")


def _is_one_statement(statements) -> bool:
    """Before 2.0, DuckDB splits one PIVOT into CREATE TYPE statements and a SELECT, which carry no text of their own."""
    def made_by_duckdb(statement) -> bool:
        try:
            return not statement.query
        except IndexError:  # its position lies outside the empty text
            return True

    if len(statements) < 2:
        return True
    kinds = sorted(str(statement.type).rpartition(".")[2] for statement in statements)
    return kinds == ["CREATE"] * (len(kinds) - 1) + ["SELECT"] and all(map(made_by_duckdb, statements))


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
                # DuckDB 1.5.4 to 1.5.6 give the SELECT of a PIVOT a text when a semicolon ends it
                if not _is_one_statement(self.conn.extract_statements(sql.rstrip("; \t\r\n"))):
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


@approval_action("high")
def duckdb_query(sql: str) -> List[Dict[str, Any]]:
    """Query DuckDB."""
    return DuckDBTool().query(sql=sql)
