"""Unit tests for GoogleCalendarTool (fake Calendar service, no network)."""

from unittest.mock import MagicMock

import pytest

from praisonai_tools.tools.google_calendar_tool import GoogleCalendarTool

SHARED = "team@group.calendar.google.com"


@pytest.mark.parametrize("env, argument, expected", [
    (None, None, "primary"),
    (SHARED, None, SHARED),
    ("other", SHARED, SHARED),
])
def test_every_action_uses_the_chosen_calendar(monkeypatch, env, argument, expected):
    monkeypatch.delenv("GOOGLE_CALENDAR_ID", raising=False)
    if env:
        monkeypatch.setenv("GOOGLE_CALENDAR_ID", env)
    tool = GoogleCalendarTool(calendar_id=argument)
    tool._service = MagicMock()
    events = tool._service.events.return_value

    tool.run("list_events")
    tool.run("create_event", summary="s", start="2026-01-01T10:00:00", end="2026-01-01T11:00:00")
    tool.run("get_event", event_id="e")
    tool.run("delete_event", event_id="e")

    for call in (events.list, events.insert, events.get, events.delete):
        assert call.call_args.kwargs["calendarId"] == expected
