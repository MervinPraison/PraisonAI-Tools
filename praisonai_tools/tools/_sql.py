"""Shared parts of the SQL database tools."""

import logging
from typing import Any, Dict, List, Optional, Union

from praisonai_tools.tools.base import BaseTool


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
        """Execute SQL query."""
        if not sql:
            return [{"error": "sql is required"}]
        
        try:
            with self.conn.cursor() as cursor:
                cursor.execute(sql)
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
            with self.conn.cursor() as cursor:
                cursor.execute(sql)
                self.conn.commit()
                return self._executed(cursor)
        except Exception as e:
            self._logger.error(f"{self._label} execute error: {e}")
            return {"error": str(e)}
    
    def _executed(self, cursor) -> Dict[str, Any]:
        return {"success": True}
