"""Zoom Tool for PraisonAI Agents.

Manage Zoom meetings.

Usage:
    from praisonai_tools import ZoomTool
    
    zoom = ZoomTool()
    meetings = zoom.list_meetings()

Environment Variables:
    ZOOM_ACCOUNT_ID: Zoom account ID
    ZOOM_CLIENT_ID: Zoom client ID
    ZOOM_CLIENT_SECRET: Zoom client secret
"""

import os
import time
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._http import error_text, http_error

logger = logging.getLogger(__name__)


class ZoomTool(BaseTool):
    """Tool for Zoom meetings."""
    
    name = "zoom"
    description = "Manage Zoom meetings."
    approval_actions = {
        "create": "medium", "delete": "high", "create_meeting": "medium", "delete_meeting": "high",
        "list": None, "get": None, "list_meetings": None, "get_meeting": None,
    }
    
    def __init__(
        self,
        account_id: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
    ):
        self.account_id = account_id or os.getenv("ZOOM_ACCOUNT_ID")
        self.client_id = client_id or os.getenv("ZOOM_CLIENT_ID")
        self.client_secret = client_secret or os.getenv("ZOOM_CLIENT_SECRET")
        self._token = None
        self._token_expires = 0.0
        super().__init__()
    
    def _sign_in(self) -> Optional[Dict[str, Any]]:
        """Get a new token when there is none or it is about to expire. Returns the error, if any."""
        if self._token and time.time() < self._token_expires:
            return None
        
        import requests
        
        resp = requests.post(
            "https://zoom.us/oauth/token",
            auth=(self.client_id, self.client_secret),
            data={"grant_type": "account_credentials", "account_id": self.account_id},
            timeout=10,
        )
        failed = http_error(resp, "Zoom sign-in", self.client_secret)
        if failed:
            return failed
        reply = resp.json()
        if not reply.get("access_token"):
            return {"error": "Zoom sign-in sent no access token"}
        self._token = reply["access_token"]
        self._token_expires = time.time() + float(reply.get("expires_in") or 3600) - 60
        return None
    
    def _request(self, method: str, path: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Call the Zoom API. A failure comes back as {"error": ...}."""
        if not all([self.account_id, self.client_id, self.client_secret]):
            return {"error": "ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET required"}
        
        try:
            import requests
        except ImportError:
            return {"error": "requests not installed"}
        
        try:
            failed = self._sign_in()
            if failed:
                return failed
            resp = requests.request(
                method,
                f"https://api.zoom.us/v2/{path}",
                headers={"Authorization": f"Bearer {self._token}"},
                json=data,
                timeout=10,
            )
            if resp.status_code == 401:
                self._token_expires = 0.0  # sign in again on the next call
            if method == "DELETE" and resp.status_code == 204:
                return {"success": True}
            reply = http_error(resp, "Zoom", self._token) or resp.json()
            return reply if isinstance(reply, dict) else {"error": "Zoom sent an unexpected reply"}
        except Exception as e:
            logger.error(f"Zoom {method} error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def run(
        self,
        action: Literal["list", "create", "get", "delete"] = "list",
        topic: Optional[str] = None,
        duration: Optional[int] = None,
        start_time: Optional[str] = None,
        meeting_id: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Zoom action.

        Args:
            action: What to do.
            topic: Meeting title (create)
            duration: Length in minutes (create, default 60)
            start_time: Start time, ISO 8601 (create)
            meeting_id: Meeting ID (get, delete)
        """
        action = action.lower().replace("-", "_")
        
        if action == "list":
            return self.list_meetings()
        elif action == "create":
            return self.create_meeting(
                **given(topic=topic, duration=duration, start_time=start_time),
                **kwargs
            )
        elif action == "get":
            return self.get_meeting(meeting_id=meeting_id)
        elif action == "delete":
            return self.delete_meeting(meeting_id=meeting_id)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def list_meetings(self) -> List[Dict[str, Any]]:
        """List meetings."""
        result = self._request("GET", "users/me/meetings")
        if "error" in result:
            return [result]
        
        return [
            {
                "id": m.get("id"),
                "topic": m.get("topic"),
                "start_time": m.get("start_time"),
                "duration": m.get("duration"),
                "join_url": m.get("join_url"),
            }
            for m in result.get("meetings") or []
        ]
    
    def create_meeting(self, topic: str, duration: int = 60, start_time: str = None) -> Dict[str, Any]:
        """Create meeting."""
        if not topic:
            return {"error": "topic is required"}
        
        data = {"topic": topic, "type": 2, "duration": duration}
        if start_time:
            data["start_time"] = start_time
        
        result = self._request("POST", "users/me/meetings", data)
        if "error" in result:
            return result
        
        return {
            "id": result.get("id"),
            "topic": result.get("topic"),
            "join_url": result.get("join_url"),
            "start_url": result.get("start_url"),
        }
    
    def get_meeting(self, meeting_id: str) -> Dict[str, Any]:
        """Get meeting details."""
        if not meeting_id:
            return {"error": "meeting_id is required"}
        return self._request("GET", f"meetings/{meeting_id}")
    
    def delete_meeting(self, meeting_id: str) -> Dict[str, Any]:
        """Delete meeting."""
        if not meeting_id:
            return {"error": "meeting_id is required"}
        return self._request("DELETE", f"meetings/{meeting_id}")


def list_zoom_meetings() -> List[Dict[str, Any]]:
    """List Zoom meetings."""
    return ZoomTool().list_meetings()
