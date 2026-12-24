"""Unit tests for HubSpotTool."""

import os
from unittest.mock import MagicMock, patch

import pytest
from praisonaiagents import Agent

from praisonai_tools.tools.hubspot_tool import (
    HubSpotTool,
    hubspot_get_contact,
    hubspot_search_contacts,
)


def _mock_response(payload, status_code=200, headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.content = b"{}" if payload is not None else b""
    resp.json.return_value = payload
    resp.text = ""
    return resp


# ── _request wiring ─────────────────────────────────────────────────
class TestRequest:
    def test_missing_token_returns_error(self):
        with patch.dict(os.environ, {}, clear=True):
            tool = HubSpotTool()
            assert tool._request("GET", "/x") == {"error": "HUBSPOT_ACCESS_TOKEN required"}

    def test_missing_requests_names_the_extra(self):
        with patch.dict("sys.modules", {"requests": None}):
            result = HubSpotTool(access_token="x")._request("GET", "/x")
        assert "praisonai-tools[hubspot]" in result["error"]

    def test_sends_bearer_header(self):
        tool = HubSpotTool(access_token="pat-123")
        with patch("requests.request") as req:
            req.return_value = _mock_response({"ok": True})
            tool._request("GET", "/crm/v3/objects/contacts")
            headers = req.call_args.kwargs["headers"]
            assert headers["Authorization"] == "Bearer pat-123"

    def test_masks_token_in_error(self):
        tool = HubSpotTool(access_token="secret-tok")
        with patch("requests.request", side_effect=RuntimeError("boom secret-tok leaked")):
            result = tool._request("GET", "/x")
        assert "secret-tok" not in result["error"]
        assert "***" in result["error"]

    def test_retries_on_429_then_succeeds(self):
        tool = HubSpotTool(access_token="x", max_retries=2)
        responses = [
            _mock_response(None, status_code=429, headers={"Retry-After": "0"}),
            _mock_response({"ok": True}),
        ]
        with patch("requests.request", side_effect=responses), patch("time.sleep"):
            result = tool._request("GET", "/x")
        assert result == {"ok": True}

    def test_retry_after_http_date_is_honoured(self):
        # Retry-After may be an HTTP-date; wait until then (capped at 60s).
        tool = HubSpotTool(access_token="x", max_retries=1)
        responses = [
            _mock_response(
                None,
                status_code=429,
                headers={"Retry-After": "Wed, 21 Oct 2026 07:28:10 GMT"},
            ),
            _mock_response({"ok": True}),
        ]
        now = 1792567680.0  # Wed, 21 Oct 2026 07:28:00 GMT
        with patch("requests.request", side_effect=responses), patch("time.sleep") as slp, \
                patch("time.time", return_value=now):
            result = tool._request("GET", "/x")
        assert result == {"ok": True}
        assert slp.call_args.args[0] == pytest.approx(10)

    def test_unparseable_retry_after_falls_back_to_backoff(self):
        tool = HubSpotTool(access_token="x", max_retries=1)
        responses = [
            _mock_response(None, status_code=429, headers={"Retry-After": "soon"}),
            _mock_response({"ok": True}),
        ]
        with patch("requests.request", side_effect=responses), patch("time.sleep") as slp:
            assert tool._request("GET", "/x") == {"ok": True}
        assert slp.call_args.args[0] == 1  # 2 ** attempt(0)

    def test_negative_retry_after_is_clamped(self):
        tool = HubSpotTool(access_token="x", max_retries=1)
        responses = [
            _mock_response(None, status_code=429, headers={"Retry-After": "-5"}),
            _mock_response({"ok": True}),
        ]
        with patch("requests.request", side_effect=responses), patch("time.sleep") as slp:
            tool._request("GET", "/x")
        assert slp.call_args.args[0] == 1

    def test_huge_retry_after_is_capped(self):
        tool = HubSpotTool(access_token="x", max_retries=1)
        responses = [
            _mock_response(None, status_code=429, headers={"Retry-After": "99999"}),
            _mock_response({"ok": True}),
        ]
        with patch("requests.request", side_effect=responses), patch("time.sleep") as slp:
            tool._request("GET", "/x")
        assert slp.call_args.args[0] == 60

    def test_bodyless_error_is_not_success(self):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request", return_value=_mock_response(None, status_code=404)):
            result = tool._request("GET", "/x")
        assert result == {"error": "HTTP 404", "status_code": 404}

    def test_malformed_json_on_success_is_error(self):
        tool = HubSpotTool(access_token="x")
        resp = _mock_response({})
        resp.json.side_effect = ValueError("bad json")
        with patch("requests.request", return_value=resp):
            assert tool.search_contacts("a") == [{"error": "Invalid JSON response"}]

    def test_http_error_returns_message(self):
        tool = HubSpotTool(access_token="x")
        with patch(
            "requests.request",
            return_value=_mock_response({"message": "Invalid input"}, status_code=400),
        ):
            result = tool._request("POST", "/x", {})
        assert result["error"] == "Invalid input"
        assert result["status_code"] == 400


    def test_non_string_error_message_uses_status(self):
        tool = HubSpotTool(access_token="x")
        resp = _mock_response({"message": ["invalid input"]}, status_code=400)
        with patch("requests.request", return_value=resp):
            assert tool._request("GET", "/x") == {"error": "HTTP 400", "status_code": 400}

    def test_non_object_json_on_success_is_error(self):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request", return_value=_mock_response([])):
            assert tool.search_contacts("a") == [{"error": "Invalid JSON response"}]


# ── Contacts ────────────────────────────────────────────────────────
class TestContacts:
    def test_get_contact_requires_id_and_passes_properties(self):
        tool = HubSpotTool(access_token="x")
        assert tool.get_contact(contact_id="") == {"error": "contact_id required"}
        with patch("requests.request", return_value=_mock_response({"id": "7"})) as req:
            assert tool.get_contact(contact_id="7", properties=["email", "phone"]) == {"id": "7"}
        assert req.call_args.args[1].endswith("/crm/v3/objects/contacts/7")
        assert req.call_args.kwargs["params"] == {"properties": "email,phone"}

    def test_get_contact_accepts_comma_separated_properties(self):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request", return_value=_mock_response({"id": "7"})) as req:
            tool.get_contact(contact_id="7", properties="email, phone")
        assert req.call_args.kwargs["params"] == {"properties": "email,phone"}

    def test_get_contact_escapes_id_in_path(self):
        tool = HubSpotTool(access_token="t")
        with patch("requests.request") as req:
            req.return_value = _mock_response({"id": "x"})
            tool.get_contact("../../../oauth/v1/x?a=1")
            url = req.call_args.args[1]
            assert url == "https://api.hubapi.com/crm/v3/objects/contacts/..%2F..%2F..%2Foauth%2Fv1%2Fx%3Fa%3D1"

    def test_search_contacts_surfaces_error(self):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request", return_value=_mock_response({"message": "bad"}, status_code=400)):
            assert tool.search_contacts(query="a") == [{"error": "bad", "status_code": 400}]

    def test_search_contacts_returns_results(self):
        tool = HubSpotTool(access_token="x")
        payload = {"results": [{"id": "1"}, {"id": "2"}]}
        with patch("requests.request", return_value=_mock_response(payload)):
            out = tool.search_contacts(query="alice")
        assert len(out) == 2

    @pytest.mark.parametrize("asked, sent", [(-1, 1), (0, 1), (20, 20), (5000, 200)])
    def test_search_limit_is_bounded(self, asked, sent):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request", return_value=_mock_response({"results": []})) as req:
            tool.search_contacts(query="alice", limit=asked)
        assert req.call_args.kwargs["json"] == {"query": "alice", "limit": sent}


# ── run() dispatcher ────────────────────────────────────────────────
class TestRunDispatcher:
    def test_unknown_action(self):
        tool = HubSpotTool(access_token="x")
        assert tool.run(action="bogus") == {"error": "Unknown action: bogus"}

    def test_routes_get_contact(self):
        tool = HubSpotTool(access_token="x")
        with patch.object(tool, "get_contact", return_value={"id": "7"}) as m:
            assert tool.run(action="get-contact", contact_id="7", properties=["email"]) == {"id": "7"}
        m.assert_called_once_with(contact_id="7", properties=["email"])

    def test_routes_search_contacts(self):
        tool = HubSpotTool(access_token="x")
        with patch.object(tool, "search_contacts", return_value=[]) as m:
            assert tool.run(query="alice", limit=5) == []
        m.assert_called_once_with(query="alice", limit=5)

    def test_missing_arguments_are_errors(self):
        tool = HubSpotTool(access_token="x")
        with patch("requests.request") as req:
            assert tool.run(action="get_contact") == {"error": "contact_id required"}
            assert tool.run(action="search_contacts") == [{"error": "query required"}]
        req.assert_not_called()


# ── Standalone helpers ──────────────────────────────────────────────
class TestStandaloneHelpers:
    def test_search_contacts_helper(self):
        with patch.object(HubSpotTool, "search_contacts", return_value=["x"]) as m:
            assert hubspot_search_contacts(query="a", limit=3) == ["x"]
        m.assert_called_once_with(query="a", limit=3)

    def test_get_contact_helper(self):
        with patch.object(HubSpotTool, "get_contact", return_value={"id": "1"}) as m:
            assert hubspot_get_contact("1") == {"id": "1"}
        m.assert_called_once_with(contact_id="1", properties=None)


# ── What the model sees ─────────────────────────────────────────────
class TestToolSchemas:
    def test_helper_schemas_through_agent(self):
        agent = Agent(instructions="CRM", tools=[hubspot_get_contact, hubspot_search_contacts])
        tools = {t["function"]["name"]: t["function"]["parameters"]
                 for t in agent._format_tools_for_completion()}
        assert set(tools) == {"hubspot_get_contact", "hubspot_search_contacts"}

        get = tools["hubspot_get_contact"]
        assert set(get["properties"]) == {"contact_id", "properties"}
        assert get["properties"]["contact_id"]["type"] == "string"
        assert get["required"] == ["contact_id"]

        search = tools["hubspot_search_contacts"]
        assert set(search["properties"]) == {"query", "limit"}
        assert search["properties"]["query"]["type"] == "string"
        assert search["properties"]["limit"]["type"] == "integer"
        assert search["required"] == ["query"]

    def test_tool_schema_names_every_argument(self):
        params = HubSpotTool(access_token="x").get_schema()["function"]["parameters"]
        assert set(params["properties"]) == {"action", "contact_id", "query", "limit", "properties"}
