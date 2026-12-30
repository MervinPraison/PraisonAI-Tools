"""Google Calendar Tool for PraisonAI Agents.

Manage Google Calendar events.

Usage:
    from praisonai_tools import GoogleCalendarTool
    
    calendar = GoogleCalendarTool()
    events = calendar.list_events()

Environment Variables:
    GOOGLE_CALENDAR_CREDENTIALS: Path to credentials.json
    GOOGLE_SERVICE_ACCOUNT_FILE: Service account key for servers (no browser)
    GOOGLE_SERVICE_ACCOUNT_SUBJECT: User the service account acts for (optional)
    GOOGLE_CALENDAR_ID: Calendar to use (default "primary", the calendar of the
        signed-in account). A service account without a subject has its own
        empty primary calendar: share a calendar with its e-mail address and
        set the ID of that calendar here.
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union
from datetime import datetime, timedelta

from praisonai_tools.tools._google_auth import build_google_service
from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class GoogleCalendarTool(BaseTool):
    """Tool for managing Google Calendar."""
    
    name = "google_calendar"
    description = "Create, list, and manage Google Calendar events."
    approval_actions = {
        "create_event": "medium", "delete_event": "high",
        "list_events": None, "get_event": None,
    }
    
    def __init__(
        self,
        credentials_path: Optional[str] = None,
        token_path: Optional[str] = None,
        calendar_id: Optional[str] = None,
    ):
        self.calendar_id = calendar_id or os.getenv("GOOGLE_CALENDAR_ID") or "primary"
        self.credentials_path = credentials_path or os.getenv("GOOGLE_CALENDAR_CREDENTIALS", "credentials.json")
        self.token_path = token_path or os.getenv("GOOGLE_CALENDAR_TOKEN", "token.json")
        # Sign-in files chosen for this tool win over GOOGLE_SERVICE_ACCOUNT_FILE.
        self._use_service_account = not (
            credentials_path or token_path or os.getenv("GOOGLE_CALENDAR_CREDENTIALS") or os.getenv("GOOGLE_CALENDAR_TOKEN")
        )
        self._service = None
        super().__init__()
    
    @property
    def service(self):
        if self._service is None:
            self._service = build_google_service(
                "calendar", "v3", ["https://www.googleapis.com/auth/calendar"],
                self.credentials_path, self.token_path, self._use_service_account,
            )
        return self._service
    
    def run(
        self,
        action: Literal["list_events", "create_event", "get_event", "delete_event"] = "list_events",
        event_id: Optional[str] = None,
        summary: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        max_results: Optional[int] = None,
        days_ahead: Optional[int] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Google Calendar action.

        Args:
            action: What to do.
            event_id: ID of the event (get_event, delete_event)
            summary: Title of the event (create_event)
            start: Start in UTC, for example 2026-01-31T09:00:00 (create_event)
            end: End in UTC, for example 2026-01-31T10:00:00 (create_event)
            max_results: Most events to return (list_events, default 10)
            days_ahead: How many days to look ahead (list_events, default 7)
            description: Notes of the event (create_event)
            location: Place of the event (create_event)
            attendees: Email addresses to invite (create_event)
        """
        action = action.lower().replace("-", "_")
        
        if action == "list_events":
            return self.list_events(**given(max_results=max_results, days_ahead=days_ahead), **kwargs)
        elif action == "create_event":
            return self.create_event(
                summary=summary, start=start, end=end,
                **given(description=description, location=location, attendees=attendees),
                **kwargs
            )
        elif action == "get_event":
            return self.get_event(event_id=event_id)
        elif action == "delete_event":
            return self.delete_event(event_id=event_id)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def list_events(self, max_results: int = 10, days_ahead: int = 7) -> List[Dict[str, Any]]:
        """List upcoming events."""
        try:
            now = datetime.utcnow().isoformat() + "Z"
            end_time = (datetime.utcnow() + timedelta(days=days_ahead)).isoformat() + "Z"
            
            events_result = self.service.events().list(
                calendarId=self.calendar_id,
                timeMin=now,
                timeMax=end_time,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            ).execute()
            
            events = []
            for event in events_result.get("items", []):
                start = event["start"].get("dateTime", event["start"].get("date"))
                events.append({
                    "id": event["id"],
                    "summary": event.get("summary", "No title"),
                    "start": start,
                    "end": event["end"].get("dateTime", event["end"].get("date")),
                    "location": event.get("location"),
                })
            return events
        except Exception as e:
            logger.error(f"Google Calendar list_events error: {e}")
            return [{"error": str(e)}]
    
    def create_event(
        self,
        summary: str,
        start: str,
        end: str,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Create a calendar event."""
        if not summary:
            return {"error": "summary is required"}
        if not start or not end:
            return {"error": "start and end are required"}
        
        try:
            event = {
                "summary": summary,
                "start": {"dateTime": start, "timeZone": "UTC"},
                "end": {"dateTime": end, "timeZone": "UTC"},
            }
            
            if description:
                event["description"] = description
            if location:
                event["location"] = location
            if attendees:
                event["attendees"] = [{"email": email} for email in attendees]
            
            result = self.service.events().insert(calendarId=self.calendar_id, body=event).execute()
            
            return {
                "success": True,
                "id": result["id"],
                "summary": result.get("summary"),
                "link": result.get("htmlLink"),
            }
        except Exception as e:
            logger.error(f"Google Calendar create_event error: {e}")
            return {"error": str(e)}
    
    def get_event(self, event_id: str) -> Dict[str, Any]:
        """Get event details."""
        if not event_id:
            return {"error": "event_id is required"}
        
        try:
            event = self.service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()
            return {
                "id": event["id"],
                "summary": event.get("summary"),
                "start": event["start"].get("dateTime", event["start"].get("date")),
                "end": event["end"].get("dateTime", event["end"].get("date")),
                "description": event.get("description"),
                "location": event.get("location"),
                "attendees": [a.get("email") for a in event.get("attendees", [])],
            }
        except Exception as e:
            logger.error(f"Google Calendar get_event error: {e}")
            return {"error": str(e)}
    
    def delete_event(self, event_id: str) -> Dict[str, Any]:
        """Delete an event."""
        if not event_id:
            return {"error": "event_id is required"}
        
        try:
            self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()
            return {"success": True, "deleted": event_id}
        except Exception as e:
            logger.error(f"Google Calendar delete_event error: {e}")
            return {"error": str(e)}


def list_calendar_events(max_results: int = 10) -> List[Dict[str, Any]]:
    """List Google Calendar events."""
    return GoogleCalendarTool().list_events(max_results=max_results)
