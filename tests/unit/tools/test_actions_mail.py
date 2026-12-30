"""Mail, calendar, Drive and LINE tools: the model sees each action and argument, and each argument arrives."""

from urllib.parse import parse_qs

import pytest
from action_cases import check_tool

from praisonai_tools import tools

CASES = {
    "GmailTool": [
        "list -> list_emails(max_results, label)",
        "get -> get_email(message_id)",
        "send -> send_email(to, subject, body)",
        "search -> search_emails(query, max_results)",
        "archive -> archive_email(message_id)",
        "label -> label_email(message_id, label)",
        "mark_read -> mark_read(message_id)",
        "draft -> draft_email(to, subject, body)",
        "reply -> reply_email(message_id, body, draft)",
        "trash -> trash_email(message_id)",
    ],
    "OutlookTool": [
        "list -> list_emails(limit, folder)",
        "get -> read_email(message_id)",
        "send -> send_email(to, subject, body)",
        "search -> search_emails(query, limit)",
        "archive -> archive_email(message_id)",
        "draft -> draft_email(to, subject, body)",
        "mark_read -> mark_read(message_id)",
        "trash -> trash_email(message_id)",
    ],
    "GoogleCalendarTool": [
        "list_events -> list_events(max_results, days_ahead)",
        "create_event -> create_event(summary, start, end, description, location, attendees)",
        "get_event -> get_event(event_id)",
        "delete_event -> delete_event(event_id)",
    ],
    "GoogleDriveTool": [
        "list -> list_files(page_size)",
        "get -> get_file(file_id)",
        "search -> search(query)",
        "download -> download(file_id, output_path)",
        "upload -> upload(file_path, name, folder_id)",
    ],
    "LineTool": [
        "push -> push_message(to, message, messages, notification_disabled)",
        "reply -> reply_message(reply_token, message, messages, notification_disabled)",
        "multicast -> multicast(user_ids, message, messages, notification_disabled)",
        "broadcast -> broadcast(message, messages, notification_disabled)",
        "get_profile -> get_profile(user_id=to)",
        "get_quota -> get_message_quota()",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])


def test_outlook_search_request(monkeypatch):
    """Graph sorts the results itself and takes no $orderby with $search."""
    sent = []
    tool = tools.OutlookTool()
    monkeypatch.setattr(tool, "_graph_request", lambda method, endpoint: sent.append(endpoint) or {"value": []})
    assert tool.run(action="search", query='R&D "plan"', limit=5) == []
    path, _, query = sent[0].partition("?")
    assert path == "/me/messages"
    assert parse_qs(query) == {"$search": ['"R&D \\"plan\\""'], "$top": ["5"]}
