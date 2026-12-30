"""CSV Tool for PraisonAI Agents.

CSV file operations.

Usage:
    from praisonai_tools import CSVTool
    
    csv = CSVTool()
    data = csv.read("data.csv")
"""

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

# $FILE on its own, or a reader with options such as read_csv($FILE, delim='|'). Parentheses and
# semicolons are read inside '...' only, and only where nothing else can start or end a quoted text.
# Comments and quoted text are matched first, without a group, so that $FILE inside them is left alone.
_FILE_SOURCE = re.compile(
    r"""--[^\n]*|/\*(?s:.*?)\*/|\b[eE]'(?:\\(?s:.)|''|[^'\\])*'|'[^']*'|"[^"]*"|\$(\w*)\$(?s:.*?)\$\1\$"""
    r"""|(?P<source>\b(?P<reader>(?i:read|sniff)_\w+)\s*\(\s*(?:\$FILE|\[\s*\$FILE\s*\])\s*(?:,(?:[^();]*|(?:'[^'\\]*'|[^();'"$\\/-])*))?\)"""
    r"|\$FILE\b)")


class CSVTool(BaseTool):
    """Tool for CSV file operations."""
    
    name = "csv"
    description = "Read and write CSV files."
    approval_actions = {"write": "high", "read": None, "query": None}
    
    def run(
        self,
        action: Literal["read", "write", "query"] = "read",
        file_path: Optional[str] = None,
        limit: Optional[int] = None,
        data: Optional[List[Dict]] = None,
        sql: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one CSV action.

        Args:
            action: What to do.
            file_path: Path of the CSV file
            limit: Most rows to return (read, default 100)
            data: Rows as objects with the same keys (write)
            sql: DuckDB SQL with $FILE for the file, for example SELECT * FROM $FILE LIMIT 5 (query)
        """
        action = action.lower().replace("-", "_")
        
        if action == "read":
            return self.read(file_path=file_path, **given(limit=limit), **kwargs)
        elif action == "write":
            return self.write(file_path=file_path, data=data)
        elif action == "query":
            return self.query(file_path=file_path, sql=sql)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def read(self, file_path: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Read CSV file."""
        if not file_path:
            return [{"error": "file_path is required"}]
        
        try:
            import csv
            with open(file_path, "r", newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = []
                for i, row in enumerate(reader):
                    if i >= limit:
                        break
                    rows.append(dict(row))
                return rows
        except Exception as e:
            logger.error(f"CSV read error: {e}")
            return [{"error": str(e)}]
    
    def write(self, file_path: str, data: List[Dict]) -> Dict[str, Any]:
        """Write CSV file."""
        if not file_path or not data:
            return {"error": "file_path and data are required"}
        
        try:
            import csv
            fieldnames = list(data[0].keys())
            with open(file_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(data)
            return {"success": True, "rows_written": len(data)}
        except Exception as e:
            logger.error(f"CSV write error: {e}")
            return {"error": str(e)}
    
    def query(self, file_path: str, sql: str) -> List[Dict[str, Any]]:
        """Query one CSV file with SQL using DuckDB.

        ``$FILE`` stands for the file, for example ``SELECT count(*) FROM $FILE``. The file is
        loaded first; the SQL then runs without access to other files or the network.
        """
        if not file_path or not sql:
            return [{"error": "file_path and sql are required"}]
        
        try:
            import duckdb
            with duckdb.connect(":memory:") as connection:
                sql = _load_file(connection, file_path, sql)
                connection.execute("SET enable_external_access = false")
                connection.execute("SET lock_configuration = true")
                return connection.execute(sql).fetchdf().to_dict(orient="records")
        except ImportError:
            return [{"error": "duckdb not installed for SQL queries"}]
        except Exception as e:
            logger.error(f"CSV query error: {e}")
            return [{"error": str(e)}]


def _load_file(connection: Any, file_path: str, sql: str) -> str:
    """Load the file into a table for each way the SQL reads it, and return the SQL with the table names."""
    path = "'" + str(file_path).replace("'", "''") + "'"
    name = '"' + Path(file_path).name.split(".")[0].replace('"', '""') + '"'  # the name DuckDB gives the file
    if name == '""':  # .csv
        name = "file"
    tables: Dict[str, str] = {}

    def table(match):
        if not match["source"]:
            return match[0]
        source = match["source"].replace("$FILE", path)
        if source not in tables:
            schema = f"csv_tool_{len(tables)}"
            connection.execute(f"CREATE SCHEMA {schema}")
            table_name = f'"{match["reader"]}"' if match["reader"] else name  # as in DuckDB: read_csv.age
            connection.execute(f"CREATE TABLE {schema}.{table_name} AS SELECT * FROM {source}")
            tables[source] = f"{schema}.{table_name}"
        return tables[source]

    return _FILE_SOURCE.sub(table, sql.replace(path, "$FILE"))


def read_csv(file_path: str, limit: int = 100) -> List[Dict[str, Any]]:
    """Read CSV file."""
    return CSVTool().read(file_path=file_path, limit=limit)
