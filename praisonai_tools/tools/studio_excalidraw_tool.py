"""Session-scoped Excalidraw diagram tool (```excalidraw fences)."""

from typing import Any, Dict, List, Optional, Union

from praisonai_tools.tools import _studio_documents as studio
from praisonai_tools.tools.base import BaseTool


class StudioExcalidrawTool(BaseTool):
    """Hand-drawn diagrams — separate from the sticky whiteboard."""

    name = "studio_excalidraw"
    description = (
        "Create Excalidraw-style diagrams (rectangles, arrows, text). "
        "Paste the returned markdown field into the reply unchanged."
    )
    approval_actions = {
        "create": "medium",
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
        scene_id: Optional[str] = None,
        title: Optional[str] = None,
        elements: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Union[Dict[str, Any], str]:
        action = action.lower().replace("-", "_")
        scope = self._scope(**kwargs)
        try:
            if action == "create":
                return studio.excalidraw_create(title or "Diagram", elements, scope=scope)
            if action == "get":
                return studio.excalidraw_get(scene_id or "", scope=scope)
            return {"error": f"Unknown action: {action}"}
        except Exception as exc:
            return {"error": str(exc)}