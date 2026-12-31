"""MySQL Tool for PraisonAI Agents.

Execute queries and interact with MySQL databases.

Usage:
    from praisonai_tools import MySQLTool
    
    mysql = MySQLTool(host="localhost", database="mydb", user="root", password="pass")
    results = mysql.query("SELECT * FROM users LIMIT 10")

Environment Variables:
    MYSQL_HOST: Database host
    MYSQL_PORT: Database port (default: 3306)
    MYSQL_DATABASE: Database name
    MYSQL_USER: Username
    MYSQL_PASSWORD: Password
"""

import os
import logging
from contextlib import closing
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools import _sql
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class MySQLTool(BaseTool):
    """Tool for interacting with MySQL databases."""
    
    name = "mysql"
    description = "Execute SQL queries on MySQL databases."
    approval_actions = {
        "execute": "high", "query": "high", "describe_table": "high",
        "list_tables": None, "close": None,
    }
    
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        database: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ):
        self.host = host or os.getenv("MYSQL_HOST", "localhost")
        self.port = port or int(os.getenv("MYSQL_PORT", "3306"))
        self.database = database or os.getenv("MYSQL_DATABASE")
        self.user = user or os.getenv("MYSQL_USER")
        self.password = password or os.getenv("MYSQL_PASSWORD")
        self._conn = None
        super().__init__()
    
    def _get_connection(self):
        """Get database connection."""
        try:
            import mysql.connector
        except ImportError:
            raise ImportError("mysql-connector-python not installed. Install with: pip install mysql-connector-python")
        
        if self._conn is None or not self._conn.is_connected():
            if not all([self.host, self.database, self.user]):
                raise ValueError("Database connection parameters required")
            self._conn = mysql.connector.connect(
                host=self.host,
                port=self.port,
                database=self.database,
                user=self.user,
                password=self.password,
            )
        return self._conn
    
    def run(
        self,
        action: Literal["query", "list_tables", "describe_table", "execute"] = "query",
        sql: Optional[str] = None,
        table: Optional[str] = None,
        limit: int = 100,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one MySQL action.

        Args:
            action: What to do. query reads rows, execute runs any other statement.
            sql: SQL statement (query, execute)
            table: Table name (describe_table)
            limit: Most rows to return (query)
        """
        action = action.lower().replace("-", "_")
        
        if action == "query":
            return self.query(sql=sql, limit=limit)
        elif action == "list_tables":
            return self.list_tables()
        elif action == "describe_table":
            return self.describe_table(table=table)
        elif action == "execute":
            return self.execute(sql=sql)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def query(self, sql: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Execute one SELECT query in a read-only transaction."""
        if not sql:
            return [{"error": "SQL query is required"}]
        
        sql_upper = sql.strip().upper()
        if not sql_upper.startswith("SELECT"):
            return [{"error": "Only SELECT queries allowed. Use execute() for other statements."}]
        
        try:
            if "LIMIT" not in sql_upper:
                sql = sql.rstrip("; \t\r\n") + f" LIMIT {limit}"
            
            return self._read(sql)
        except Exception as e:
            logger.error(f"MySQL query error: {e}")
            return [{"error": str(e)}]
    
    def _read(self, sql: str) -> List[Dict[str, Any]]:
        with _sql.lock(self), closing(self._get_connection().cursor(dictionary=True)) as cursor:
            with _sql.read_only(self._conn, sql, begin=lambda: cursor.execute("START TRANSACTION READ ONLY")):
                cursor.execute(sql)
                return cursor.fetchall()
    
    def execute(self, sql: str) -> Dict[str, Any]:
        """Execute SQL statement."""
        if not sql:
            return {"error": "SQL statement is required"}
        
        try:
            with _sql.lock(self), closing(self._get_connection().cursor()) as cursor:
                cursor.execute(sql)
                rowcount = cursor.rowcount
                self._conn.commit()
            return {"success": True, "rows_affected": rowcount}
        except Exception as e:
            logger.error(f"MySQL execute error: {e}")
            with _sql.lock(self):
                _sql.undo(self._conn)
            return {"error": str(e)}
    
    def list_tables(self) -> List[Dict[str, Any]]:
        """List all tables."""
        try:
            rows = self._read("SHOW TABLES")
            
            tables = []
            for row in rows:
                table_name = list(row.values())[0]
                tables.append({"table_name": table_name})
            return tables
        except Exception as e:
            logger.error(f"MySQL list_tables error: {e}")
            return [{"error": str(e)}]
    
    def describe_table(self, table: str) -> Dict[str, Any]:
        """Get table schema."""
        if not table:
            return {"error": "table name is required"}
        
        try:
            rows = self._read(f"DESCRIBE {_sql.identifier(table, '`')}")
            
            if not rows:
                return {"error": f"Table '{table}' not found"}
            
            columns = []
            for row in rows:
                columns.append({
                    "name": row.get("Field"),
                    "type": row.get("Type"),
                    "nullable": row.get("Null") == "YES",
                    "key": row.get("Key"),
                    "default": row.get("Default"),
                })
            
            return {"table": table, "columns": columns}
        except Exception as e:
            logger.error(f"MySQL describe_table error: {e}")
            return {"error": str(e)}
    
    def close(self):
        with _sql.lock(self):
            if self._conn and self._conn.is_connected():
                self._conn.close()
                self._conn = None


@approval_action("high")
def query_mysql(sql: str, limit: int = 100) -> List[Dict[str, Any]]:
    """Execute MySQL query."""
    return MySQLTool().query(sql=sql, limit=limit)
