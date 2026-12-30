"""Work tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "JiraTool": [
        "search -> search(jql, max_results)",
        "get_issue -> get_issue(issue_key)",
        "create_issue -> create_issue(project, summary, description, issue_type, priority, assignee)",
        "update_issue -> update_issue(issue_key, summary, description, status)",
        "add_comment -> add_comment(issue_key, comment)",
        "list_projects -> list_projects()",
        "list_boards -> list_boards(board_type, project_key=project, max_results)",
        "get_board -> get_board(board_id)",
        "get_board_configuration -> get_board_configuration(board_id)",
        "get_board_issues -> get_board_issues(board_id, jql, max_results)",
        "get_backlog -> get_backlog(board_id, max_results)",
        "get_transitions -> get_transitions(issue_key)",
        "transition_issue -> transition_issue(issue_key, transition_id, transition_name, comment)",
        "move_issue -> move_issue(issue_key, status)",
        "list_sprints -> list_sprints(board_id, state)",
        "get_active_sprint -> get_active_sprint(board_id)",
    ],
    "LinearTool": [
        "list_issues -> list_issues(limit)",
        "get_issue -> get_issue(issue_id)",
        "create_issue -> create_issue(title, team_id, description)",
        "update_issue -> update_issue(issue_id, title, description, state_id, priority, assignee_id)",
        "add_comment -> add_comment(issue_id, body)",
        "list_teams -> list_teams()",
        "list_cycles -> list_cycles(team_id, limit)",
        "list_issue_states -> list_issue_states(team_id)",
    ],
    "WebexTool": [
        "list_rooms -> list_rooms()",
        "send_message -> send_message(room_id, person_email, text)",
        "create_meeting -> create_meeting(title, start, end)",
        "list_meetings -> list_meetings()",
    ],
    "ClickUpTool": [
        "list_tasks -> list_tasks(list_id)",
        "create_task -> create_task(list_id, name, description)",
        "get_task -> get_task(task_id)",
        "list_spaces -> list_spaces(team_id)",
    ],
    "ZendeskTool": [
        "list_tickets -> list_tickets(limit)",
        "get_ticket -> get_ticket(ticket_id)",
        "create_ticket -> create_ticket(subject, description, priority)",
        "update_ticket -> update_ticket(ticket_id, status, priority)",
        "search_tickets -> search_tickets(query)",
    ],
    "ConfluenceTool": [
        "search -> search(query)",
        "get_page -> get_page(page_id)",
        "create_page -> create_page(space_key, title, content)",
        "list_spaces -> list_spaces()",
    ],
    "TodoistTool": [
        "list_tasks -> list_tasks(project_id)",
        "create_task -> create_task(content, project_id, due_string)",
        "complete_task -> complete_task(task_id)",
        "list_projects -> list_projects()",
    ],
    "ZoomTool": [
        "list -> list_meetings()",
        "create -> create_meeting(topic, duration, start_time)",
        "get -> get_meeting(meeting_id)",
        "delete -> delete_meeting(meeting_id)",
    ],
    "CalComTool": [
        "list_bookings -> list_bookings()",
        "list_event_types -> list_event_types()",
        "get_availability -> get_availability(username, date_from, date_to)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
