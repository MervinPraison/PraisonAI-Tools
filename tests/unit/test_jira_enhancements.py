"""Tests for Jira sprint operations (list, active)."""

import os
from unittest.mock import MagicMock, patch

import pytest
from praisonaiagents import Agent

ENV = {
    "JIRA_URL": "https://test.atlassian.net",
    "JIRA_EMAIL": "test@example.com",
    "JIRA_API_TOKEN": "super-secret-token",
}


class TestSprintOperations:
    @patch.dict(os.environ, ENV)
    def test_list_sprints(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "_agile_request") as mock_req:
            mock_req.return_value = {
                "values": [
                    {"id": 42, "name": "Sprint 3", "state": "active",
                     "startDate": "2026-01-01", "endDate": "2026-01-14", "goal": "Ship"},
                ]
            }
            sprints = jira.list_sprints(board_id=5, state="active")

            assert len(sprints) == 1
            assert sprints[0]["id"] == 42
            assert sprints[0]["goal"] == "Ship"
            call = mock_req.call_args
            assert call[0][0] == "/board/5/sprint"
            assert call[1]["params"]["state"] == "active"

    @patch.dict(os.environ, ENV)
    def test_list_sprints_paginates(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        pages = [
            {"values": [{"id": 1}, {"id": 2}], "isLast": False},
            {"values": [{"id": 3}], "isLast": True},
        ]
        start_ats = []

        def fake(endpoint, params=None, **kwargs):
            start_ats.append(params["startAt"])
            return pages[len(start_ats) - 1]

        with patch.object(jira, "_agile_request", side_effect=fake):
            sprints = jira.list_sprints(board_id=5, state="closed")

        assert [s["id"] for s in sprints] == [1, 2, 3]
        assert start_ats == [0, 2]

    @patch.dict(os.environ, ENV)
    def test_list_sprints_requires_board(self):
        from praisonai_tools import JiraTool

        assert "error" in JiraTool().list_sprints(board_id=None)[0]

    @patch.dict(os.environ, ENV)
    def test_list_sprints_propagates_error(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "_agile_request", return_value={"error": "boom"}):
            assert jira.list_sprints(board_id=5) == [{"error": "boom"}]

    @patch.dict(os.environ, ENV)
    def test_get_active_sprint(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "_agile_request") as mock_req:
            mock_req.return_value = {
                "values": [{"id": 42, "name": "Sprint 3", "state": "active"}]
            }
            sprint = jira.get_active_sprint(board_id=5)
            assert sprint["id"] == 42
            assert mock_req.call_args[1]["params"]["state"] == "active"

    @patch.dict(os.environ, ENV)
    def test_get_active_sprint_none(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "_agile_request", return_value={"values": []}):
            assert jira.get_active_sprint(board_id=5) == {"error": "no active sprint"}


class TestRunRouting:
    @patch.dict(os.environ, ENV)
    def test_run_list_sprints(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "list_sprints", return_value=[]) as m:
            jira.run(action="list_sprints", board_id=5, state="future")
            m.assert_called_once_with(board_id=5, state="future")

    @patch.dict(os.environ, ENV)
    def test_run_get_active_sprint(self):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        with patch.object(jira, "get_active_sprint", return_value={}) as m:
            jira.run(action="get_active_sprint", board_id=5)
            m.assert_called_once_with(board_id=5)


class TestRequestBounds:
    @patch.dict(os.environ, ENV)
    @pytest.mark.parametrize("method", ["GET", "POST", "PUT"])
    def test_agile_requests_have_a_timeout(self, method):
        from praisonai_tools import JiraTool

        jira = JiraTool()
        jira._session = MagicMock()
        jira._agile_request("/board/5/sprint", method=method)
        assert getattr(jira._session, method.lower()).call_args.kwargs["timeout"] == 30

    @patch.dict(os.environ, ENV)
    def test_list_sprints_page_limit(self, monkeypatch):
        from praisonai_tools.tools import jira_tool

        monkeypatch.setattr(jira_tool, "MAX_SPRINT_PAGES", 3)
        jira = jira_tool.JiraTool()
        # Four answers only: without a limit the fifth request raises StopIteration.
        pages = [{"values": [{"id": i}], "isLast": False} for i in range(4)]
        with patch.object(jira, "_agile_request", side_effect=pages) as mock_req:
            sprints = jira.list_sprints(board_id=5, state="closed")
        assert mock_req.call_count == 3
        assert [s["id"] for s in sprints] == [0, 1, 2]


class TestHelpers:
    @patch.dict(os.environ, ENV)
    def test_helpers_forward_arguments(self):
        from praisonai_tools import JiraTool, jira_get_active_sprint, jira_list_sprints

        page = {"values": [{"id": 42, "name": "Sprint 3"}], "isLast": True}
        with patch.object(JiraTool, "_agile_request", return_value=page) as mock_req:
            assert jira_list_sprints(board_id=5, state="closed")[0]["id"] == 42
            assert mock_req.call_args[1]["params"]["state"] == "closed"
            assert jira_get_active_sprint(board_id=5)["id"] == 42
            assert mock_req.call_args[1]["params"]["state"] == "active"

    def test_helper_schemas_through_agent(self):
        from praisonai_tools import jira_get_active_sprint, jira_list_sprints

        agent = Agent(instructions="Sprints", tools=[jira_list_sprints, jira_get_active_sprint])
        tools = {t["function"]["name"]: t["function"]["parameters"]
                 for t in agent._format_tools_for_completion()}
        assert set(tools) == {"jira_list_sprints", "jira_get_active_sprint"}
        assert set(tools["jira_list_sprints"]["properties"]) == {"board_id", "state"}
        assert tools["jira_list_sprints"]["properties"]["state"]["type"] == "string"
        assert set(tools["jira_get_active_sprint"]["properties"]) == {"board_id"}
        for params in tools.values():
            assert params["properties"]["board_id"]["type"] == "integer"
            assert params["required"] == ["board_id"]

    def test_tool_schema_lists_state(self):
        from praisonai_tools import JiraTool

        params = JiraTool().get_schema()["function"]["parameters"]
        assert {"board_id", "state"} <= set(params["properties"])
