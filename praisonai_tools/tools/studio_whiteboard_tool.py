"""Session-scoped whiteboard tool for PraisonAIUI ```whiteboard fences."""

from typing import Any, Dict, List, Optional, Union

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
        board_id: Optional[str] = None,
        title: Optional[str] = None,
        items: Optional[List[Dict[str, Any]]] = None,
        item_id: Optional[str] = None,
        text: Optional[str] = None,
        **kwargs: Any,
    ) -> Union[Dict[str, Any], str]:
        action = action.lower().replace("-", "_")
        scope = self._scope(**kwargs)
        try:
            if action == "create":
                return studio.whiteboard_create(title or "Whiteboard", items, scope=scope)
            if action == "add":
                return studio.whiteboard_add(board_id or "", items or [], scope=scope)
            if action == "update":
                fields: Dict[str, Any] = {}
                if text is not None:
                    fields["text"] = text
                if kwargs.get("x") is not None:
                    fields["x"] = kwargs["x"]
                if kwargs.get("y") is not None:
                    fields["y"] = kwargs["y"]
                return studio.whiteboard_update(board_id or "", item_id or "", scope=scope, **fields)
            if action == "remove":
                return studio.whiteboard_remove(board_id or "", item_id or "", scope=scope)
            if action == "get":
                return studio.whiteboard_get(board_id or "", scope=scope)
            return {"error": f"Unknown action: {action}"}
        except Exception as exc:
            return {"error": str(exc)}