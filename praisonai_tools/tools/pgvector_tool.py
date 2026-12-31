"""PGVector Tool for PraisonAI Agents.

Vector operations using PostgreSQL with pgvector.

Usage:
    from praisonai_tools import PGVectorTool
    
    pgv = PGVectorTool()
    results = pgv.search(table="documents", vector=[...])

Environment Variables:
    PGVECTOR_HOST: PostgreSQL host
    PGVECTOR_PORT: PostgreSQL port
    PGVECTOR_USER: Username
    PGVECTOR_PASSWORD: Password
    PGVECTOR_DATABASE: Database name
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools import _sql
from praisonai_tools.tools._actions import given, approval_action
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class PGVectorTool(BaseTool):
    """Tool for PGVector operations."""
    
    name = "pgvector"
    description = "Vector operations using PostgreSQL with pgvector."
    approval_actions = {"insert": "medium", "search": "high"}
    
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
    ):
        self.host = host or os.getenv("PGVECTOR_HOST", "localhost")
        self.port = port or int(os.getenv("PGVECTOR_PORT", "5432"))
        self.user = user or os.getenv("PGVECTOR_USER")
        self.password = password or os.getenv("PGVECTOR_PASSWORD")
        self.database = database or os.getenv("PGVECTOR_DATABASE")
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
    
    def run(
        self,
        action: Literal["search", "insert"] = "search",
        table: Optional[str] = None,
        vector: Optional[List[float]] = None,
        limit: Optional[int] = None,
        column: Optional[str] = None,
        data: Optional[Dict] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one PGVector action.

        Args:
            action: What to do.
            table: Table name
            vector: Embedding to look for (search) or to store (insert)
            limit: Most rows to return (search, default 10)
            column: Column that holds the vectors (default embedding)
            data: Values of the other columns (insert)
        """
        action = action.lower().replace("-", "_")
        
        if action == "search":
            return self.search(table=table, vector=vector, **given(limit=limit, column=column), **kwargs)
        elif action == "insert":
            return self.insert(table=table, vector=vector, **given(data=data, column=column), **kwargs)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def search(self, table: str, vector: List[float], limit: int = 10, column: str = "embedding") -> List[Dict[str, Any]]:
        """Search by vector similarity."""
        if not table or not vector:
            return [{"error": "table and vector are required"}]
        
        try:
            table, column = _sql.identifier(table), _sql.identifier(column)
            with _sql.read_only(self.conn), self.conn.cursor() as cursor:
                vector_str = "[" + ",".join(map(str, vector)) + "]"
                sql = f"SELECT *, {column} <-> %s::vector AS distance FROM {table} ORDER BY distance LIMIT %s"
                cursor.execute(sql, (vector_str, limit))
                columns = [desc[0] for desc in cursor.description]
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"PGVector search error: {e}")
            return [{"error": str(e)}]
    
    def insert(self, table: str, vector: List[float], data: Dict = None, column: str = "embedding") -> Dict[str, Any]:
        """Insert vector."""
        if not table or not vector:
            return {"error": "table and vector are required"}
        
        try:
            table, column = _sql.identifier(table), _sql.identifier(column)
            cols = [_sql.identifier(key) for key in data or ()] + [column]
            with _sql.change(self.conn), self.conn.cursor() as cursor:
                vector_str = "[" + ",".join(map(str, vector)) + "]"
                if data:
                    vals = list(data.values()) + [vector_str]
                    placeholders = ", ".join(["%s"] * len(vals))
                    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
                else:
                    sql = f"INSERT INTO {table} ({column}) VALUES (%s::vector)"
                    vals = [vector_str]
                cursor.execute(sql, vals)
                self.conn.commit()
                return {"success": True}
        except Exception as e:
            logger.error(f"PGVector insert error: {e}")
            return {"error": str(e)}


@approval_action("high")
def pgvector_search(table: str, vector: List[float], limit: int = 10) -> List[Dict[str, Any]]:
    """Search PGVector."""
    return PGVectorTool().search(table=table, vector=vector, limit=limit)
