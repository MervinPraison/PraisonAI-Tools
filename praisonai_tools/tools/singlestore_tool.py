"""SingleStore Tool for PraisonAI Agents.

SingleStore database operations.

Usage:
    from praisonai_tools import SingleStoreTool
    
    ss = SingleStoreTool()
    results = ss.query("SELECT * FROM users LIMIT 10")

Environment Variables:
    SINGLESTORE_HOST: SingleStore host
    SINGLESTORE_PORT: SingleStore port
    SINGLESTORE_USER: Username
    SINGLESTORE_PASSWORD: Password
    SINGLESTORE_DATABASE: Database name
"""

import os
import logging
from typing import Any, Dict, List, Optional

from praisonai_tools.tools import _sql
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class SingleStoreTool(_sql.CursorSQLTool):
    """Tool for SingleStore operations."""
    
    name = "singlestore"
    description = "SingleStore database operations."
    approval_actions = {"query": "high", "execute": "high", "list_tables": None}
    _label = "SingleStore"
    _logger = logger
    
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
    ):
        self.host = host or os.getenv("SINGLESTORE_HOST", "localhost")
        self.port = port or int(os.getenv("SINGLESTORE_PORT", "3306"))
        self.user = user or os.getenv("SINGLESTORE_USER")
        self.password = password or os.getenv("SINGLESTORE_PASSWORD")
        self.database = database or os.getenv("SINGLESTORE_DATABASE")
        self._conn = None
        super().__init__()
    
    @property
    def conn(self):
        if self._conn is None or not self._conn.open:
            try:
                import pymysql
            except ImportError:
                raise ImportError("pymysql not installed. Install with: pip install pymysql")
            self._conn = pymysql.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
            )
        return self._conn
    
    run = _sql.run
    
    def _reading(self, sql: str) -> Any:
        # SingleStore has no read-only transactions
        return _sql.read_only(self.conn, sql, begin=self.conn.begin)
    
    def _executed(self, cursor) -> Dict[str, Any]:
        return {"success": True, "affected_rows": cursor.rowcount}
    
    def list_tables(self) -> List[Dict[str, Any]]:
        """List tables."""
        return self.query("SHOW TABLES")


@approval_action("high")
def singlestore_query(sql: str) -> List[Dict[str, Any]]:
    """Query SingleStore."""
    return SingleStoreTool().query(sql=sql)
