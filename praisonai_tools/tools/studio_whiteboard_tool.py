"""Session-scoped whiteboard tool for PraisonAIUI ```whiteboard fences."""

from typing import Any, Dict, List, Literal, Optional

from praisonai_tools.tools import _studio_documents as studio
from praisonai_tools.tools.base import BaseTool


class StudioWhiteboardTool(BaseTool):
    """Stickies, shapes, and arrows — output markdown fences for the UI."""

    name = "studio_whiteboard"
    description = (
        "Create and edit a whiteboard (stickies, shapes, arrows). "
        "Always paste the returned markdown field into the reply unchanged."
    )
    approval_actions = {
        "create": "medium",
        "add": "medium",
        "update": "medium",
        "remove": "medium",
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
        action: Literal["create", "add", "update", "remove", "get"] = "create",
        board_id: Optional[str] = None,
        title: Optional[str] = None,
        items: Optional[List[Dict[str, Any]]] = None,
        item_id: Optional[str] = None,
        text: Optional[str] = None,
        x: Optional[float] = None,
        y: Optional[float] = None,
        color: Optional[str] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Create or change a whiteboard.

        Args:
            action: What to do.
            board_id: ID of the board, for every action but create
            title: Title of the new board
            items: Items to create or add. Each has a type (sticky, shape, text, group or arrow), and text, x, y,
                w, h, color and an id. An arrow has from and to with the ids of two items, and may have a label
            item_id: Item to update or remove
            text: New text of the item, or new label of the arrow
            x: New position of the item
            y: New position of the item
            color: New color of the item
        """
        action = action.lower().replace("-", "_")
        scope = self._scope
        try:
            if action == "create":
                return self._answer(studio.whiteboard_create(title or "Whiteboard", items, scope=scope))
            if action == "add":
                return self._answer(studio.whiteboard_add(board_id or "", items or [], scope=scope))
            if action == "update":
                return self._answer(studio.whiteboard_update(board_id or "", item_id or "", scope=scope, text=text, x=x, y=y, color=color))
            if action == "remove":
                return self._answer(studio.whiteboard_remove(board_id or "", item_id or "", scope=scope))
            if action == "get":
                return self._answer(studio.whiteboard_get(board_id or "", scope=scope))
            return {"error": f"Unknown action: {action}"}
        except Exception as exc:
            return {"error": str(exc)}
