"""Session-scoped spreadsheet tool for PraisonAIUI ```sheet fences."""

from typing import Any, Dict, List, Optional, Union

from praisonai_tools.tools import _studio_documents as studio
from praisonai_tools.tools.base import BaseTool


class StudioSheetTool(BaseTool):
    """Tabbed sheets with bounded formulas — outputs ```sheet markdown fences."""

    name = "studio_sheet"
    description = (
        "Create and edit spreadsheets with tabs and formulas (=SUM, =AVERAGE, etc.). "
        "Paste the returned markdown field into the reply unchanged."
    )
    approval_actions = {
        "create": "medium",
        "set_cells": "high",
        "add_tab": "medium",
        "get": None,
    }

    def __init__(self, session_id: Optional[str] = None, workspace_id: Optional[str] = None):
        self.session_id = session_id
        self.workspace_id = workspace_id
        super().__init__()

    def _scope(self, **kwargs: Any) -> str:
        return studio.resolve_scope(
            session_id=kwargs.get("session_id") or self.session_id,
            workspace_id=kwargs.get("workspace_id") or self.workspace_id,
        )

    def run(
        self,
        action: str = "create",
        book_id: Optional[str] = None,
        title: Optional[str] = None,
        tabs: Optional[List[Dict[str, Any]]] = None,
        tab: Optional[str] = None,
        cells: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        headers: Optional[List[str]] = None,
        rows: Optional[List[List[Any]]] = None,
        **kwargs: Any,
    ) -> Union[Dict[str, Any], str]:
        action = action.lower().replace("-", "_")
        scope = self._scope(**kwargs)
        try:
            if action == "create":
                return studio.sheet_create(title or "Sheet", tabs, scope=scope)
            if action == "set_cells":
                return studio.sheet_set_cells(book_id or "", tab or "", cells or {}, scope=scope)
            if action == "add_tab":
                spec: Dict[str, Any] = {}
                if headers:
                    spec["headers"] = headers
                if rows:
                    spec["rows"] = rows
                return studio.sheet_add_tab(book_id or "", name or tab or "Sheet", spec, scope=scope)
            if action == "get":
                return studio.sheet_get(book_id or "", scope=scope)
            return {"error": f"Unknown action: {action}"}
        except Exception as exc:
            return {"error": str(exc)}