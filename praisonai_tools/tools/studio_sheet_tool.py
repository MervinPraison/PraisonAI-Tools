"""Session-scoped spreadsheet tool for PraisonAIUI ```sheet fences."""

from typing import Any, Dict, List, Literal, Optional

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
        "set_cells": "medium",
        "add_tab": "medium",
        "get": None,
    }

    def __init__(self, session_id: Optional[str] = None, workspace_id: Optional[str] = None):
        self._scope = studio.resolve_scope(session_id=session_id, workspace_id=workspace_id)
        super().__init__()

    @staticmethod
    def _answer(result: Dict[str, Any]) -> Dict[str, Any]:
        """The markdown holds the document, so it is not sent twice."""
        return {name: value for name, value in result.items() if name != "document"}

    def run(
        self,
        action: Literal["create", "set_cells", "add_tab", "get"] = "create",
        book_id: Optional[str] = None,
        title: Optional[str] = None,
        tabs: Optional[List[Dict[str, Any]]] = None,
        tab: Optional[str] = None,
        cells: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        headers: Optional[List[str]] = None,
        rows: Optional[List[List[Any]]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Create or change a spreadsheet.

        Args:
            action: What to do.
            book_id: ID of the spreadsheet, for every action but create
            title: Title of the new spreadsheet
            tabs: Tabs to create. Each has a name, headers and rows. The headers are row 1. A cell that starts
                with = is a formula with + - * / or SUM, AVERAGE, MIN, MAX and COUNT, such as =SUM(B2:B4)
            tab: Tab whose cells set_cells changes
            cells: New cells by address, such as {"B2": "250"}
            name: Name of the tab to add
            headers: Headers of the tab to add
            rows: Rows of the tab to add
        """
        action = action.lower().replace("-", "_")
        scope = self._scope
        try:
            if action == "create":
                return self._answer(studio.sheet_create(title or "Sheet", tabs, scope=scope))
            if action == "set_cells":
                return self._answer(studio.sheet_set_cells(book_id or "", tab or "", cells or {}, scope=scope))
            if action == "add_tab":
                spec = {"headers": headers or [], "rows": rows or []}
                return self._answer(studio.sheet_add_tab(book_id or "", name or tab or "Sheet", spec, scope=scope))
            if action == "get":
                return self._answer(studio.sheet_get(book_id or "", scope=scope))
            return {"error": f"Unknown action: {action}"}
        except Exception as exc:
            return {"error": str(exc)}
