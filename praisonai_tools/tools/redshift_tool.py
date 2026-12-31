"""Redshift Tool for PraisonAI Agents.

AWS Redshift operations.

Usage:
    from praisonai_tools import RedshiftTool
    
    rs = RedshiftTool()
    results = rs.query("SELECT * FROM users LIMIT 10")

Environment Variables:
    REDSHIFT_HOST: Redshift host
    REDSHIFT_PORT: Redshift port
    REDSHIFT_USER: Username
    REDSHIFT_PASSWORD: Password
    REDSHIFT_DATABASE: Database name
"""

import os
import logging
from typing import Any, Dict, List, Optional

from praisonai_tools.tools import _sql
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class RedshiftTool(_sql.CursorSQLTool):
    """Tool for Redshift operations."""
    
    name = "redshift"
    description = "AWS Redshift database operations."
    approval_actions = {"query": "high", "execute": "high", "list_tables": None}
    _label = "Redshift"
    _logger = logger
    
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
    ):
        self.host = host or os.getenv("REDSHIFT_HOST")
        self.port = port or int(os.getenv("REDSHIFT_PORT", "5439"))
        self.user = user or os.getenv("REDSHIFT_USER")
        self.password = password or os.getenv("REDSHIFT_PASSWORD")
        self.database = database or os.getenv("REDSHIFT_DATABASE")
        self._conn = None
        super().__init__()
    
    @property
    def conn(self):
        if self._conn is None or self._conn.closed:
            try:
                import psycopg2
            except ImportError:
                raise ImportError("psycopg2 not installed")
            self._conn = psycopg2.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
            )
        return self._conn
    
    run = _sql.run
    
    def list_tables(self) -> List[Dict[str, Any]]:
        """List tables."""
        sql = """
        SELECT table_schema, table_name 
        FROM information_schema.tables 
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
        """
        return self.query(sql)


@approval_action("high")
def redshift_query(sql: str) -> List[Dict[str, Any]]:
    """Query Redshift."""
    return RedshiftTool().query(sql=sql)
