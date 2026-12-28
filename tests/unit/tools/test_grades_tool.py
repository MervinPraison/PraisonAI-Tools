"""Unit tests for GradesTool. Every HTTP call is mocked: nothing reaches the network."""

import os
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools.tools.grades_tool import BASE_URL, GradesTool

KEY = "grades-test-key"
BIZ = "11111111-1111-4111-8111-111111111111"
REV = "22222222-2222-4222-8222-222222222222"


def _response(payload, status_code=200, headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    if isinstance(payload, Exception):
        resp.json.side_effect = payload
    else:
        resp.json.return_value = payload
    return resp


@pytest.fixture
def tool():
    return GradesTool(api_key=KEY)


@pytest.fixture
def req():
    with patch("requests.request") as mocked:
        mocked.return_value = _response({"data": []})
        yield mocked


class TestSetup:
    def test_missing_key_names_where_to_get_one(self, req):
        with patch.dict(os.environ, {}, clear=True):
            result = GradesTool().list_businesses()
        assert "GRADES_API_KEY" in result["error"]
        assert "my.grades.com/connect" in result["error"]
        req.assert_not_called()

    def test_key_from_environment(self, req):
        with patch.dict(os.environ, {"GRADES_API_KEY": "env-key"}):
            GradesTool().list_businesses()
        assert req.call_args.kwargs["headers"]["Authorization"] == "Bearer env-key"

    def test_key_with_a_line_break_is_refused(self, req):
        result = GradesTool(api_key="abc\ndef").list_businesses()
        assert "spaces and line breaks" in result["error"]
        req.assert_not_called()

    def test_missing_requests_names_the_extra(self, tool):
        with patch.dict("sys.modules", {"requests": None}):
            result = tool.list_businesses()
        assert "praisonai-tools[grades]" in result["error"]

    def test_approval_levels(self):
        assert GradesTool.approval_actions["send_review_request"] == "high"
        assert GradesTool.approval_actions["search_reviews"] is None
        assert GradesTool.approval_actions["list_businesses"] is None


class TestRequests:
    def test_list_businesses(self, tool, req):
        req.return_value = _response({"data": [{
            "uuid": BIZ, "name": "Main Street Dental", "location_nickname": "Downtown",
            "address": {"city": "Austin"}, "website": "https://example.com",
        }]})
        result = tool.run(action="list_businesses")
        assert result == {"count": 1, "businesses": [{
            "id": BIZ, "name": "Main Street Dental", "location": "Downtown",
            "city": "Austin", "website": "https://example.com",
        }]}
        args, kwargs = req.call_args
        assert args == ("GET", f"{BASE_URL}/companies")
        assert kwargs["headers"]["Authorization"] == f"Bearer {KEY}"
        assert kwargs["allow_redirects"] is False

    def test_search_reviews_sends_only_set_filters(self, tool, req):
        req.return_value = _response({
            "data": [{"uuid": REV, "source_name": "Google", "rating": 2, "text": "Slow service",
                      "needs_reply": True}],
            "meta": {"next_cursor": "abc"},
        })
        result = tool.search_reviews(company=BIZ, query=" slow ", needs_reply=True, max_rating=2,
                                     published_from="2026-12-01", limit=10)
        assert req.call_args.args == ("GET", f"{BASE_URL}/companies/{BIZ}/reviews")
        assert req.call_args.kwargs["params"] == {
            "s": "slow", "max_rating": 2, "published_from": "2026-12-01", "limit": 10, "needs_reply": "true",
        }
        assert result["count"] == 1 and result["next_cursor"] == "abc"
        assert result["reviews"][0]["id"] == REV and result["reviews"][0]["site"] == "Google"

    @pytest.mark.parametrize("kwargs, message", [
        ({"company": "not-an-id"}, "company must be an ID"),
        ({"company": BIZ, "min_rating": 6}, "min_rating"),
        ({"company": BIZ, "limit": 0}, "limit"),
        ({"company": BIZ, "published_to": "12/01/2026"}, "published_to"),
    ])
    def test_search_reviews_checks_inputs_before_calling(self, tool, req, kwargs, message):
        assert message in tool.search_reviews(**kwargs)["error"]
        req.assert_not_called()

    def test_review_summary(self, tool, req):
        req.return_value = _response({"data": {"total": 12, "average_rating": 4.5}})
        result = tool.run(action="review_summary", company=BIZ, from_date="2026-11-01", to_date="2026-11-30")
        assert result == {"total": 12, "average_rating": 4.5}
        assert req.call_args.kwargs["params"] == {"from": "2026-11-01", "to": "2026-11-30"}

    def test_review_summary_dates_in_order(self, tool, req):
        result = tool.review_summary(company=BIZ, from_date="2026-12-02", to_date="2026-12-01")
        assert "must not be after" in result["error"]
        req.assert_not_called()

    def test_draft_reply_posts_nothing_else(self, tool, req):
        req.return_value = _response({"data": {"draft": "Thank you!", "needs_review": False,
                                               "remaining_this_month": 9}})
        result = tool.run(action="draft_reply", company=BIZ, review=REV, instructions="Mention parking")
        assert req.call_args.args == ("POST", f"{BASE_URL}/companies/{BIZ}/reviews/{REV}/reply-draft")
        assert req.call_args.kwargs["json"] == {"instructions": "Mention parking"}
        assert result == {"draft": "Thank you!", "needs_review": False, "remaining_this_month": 9}

    def test_draft_reply_not_ready(self, tool, req):
        req.return_value = _response({"data": {}})
        assert "not ready" in tool.draft_reply(company=BIZ, review=REV)["error"]


class TestReviewRequest:
    def test_without_confirm_it_only_previews(self, tool, req):
        result = tool.run(action="send_review_request", company=BIZ, email="pat@example.com",
                          customer_name="Pat", external_ref="JOB-7")
        req.assert_not_called()
        assert result["accepted"] is False
        assert result["preview"] == {"company": BIZ, "contact": {"email": "pat@example.com", "name": "Pat"},
                                     "channels": ["email"], "external_ref": "JOB-7"}

    def test_a_truthy_string_is_not_a_confirmation(self, tool, req):
        assert tool.send_review_request(company=BIZ, email="pat@example.com", confirm="yes")["accepted"] is False
        req.assert_not_called()

    @pytest.mark.parametrize("confirm", ["true", "True", " TRUE "])
    def test_the_text_true_confirms(self, tool, req, confirm):
        # Runtimes that describe confirm as a string send the JSON boolean as text after the user's yes.
        req.return_value = _response({"data": {"id": "rr_1", "status": "scheduled"}})
        assert tool.send_review_request(company=BIZ, email="pat@example.com", confirm=confirm)["accepted"] is True
        req.assert_called_once()

    @pytest.mark.parametrize("confirm", ["false", "1", 1, "", None])
    def test_other_values_only_preview(self, tool, req, confirm):
        assert tool.send_review_request(company=BIZ, email="pat@example.com", confirm=confirm)["accepted"] is False
        req.assert_not_called()

    @pytest.mark.parametrize("payload", [{"data": ["rr_1"]}, {"data": "rr_1"}, {"data": None}, {"data": {}},
                                         {"meta": {"existing": True}}])
    def test_an_unreadable_send_answer_is_an_unknown_outcome(self, tool, req, payload):
        req.return_value = _response(payload, status_code=202)
        result = tool.send_review_request(company=BIZ, email="pat@example.com", confirm=True)
        assert result["accepted"] is None
        assert "not known whether" in result["error"]

    def test_a_list_meta_does_not_break_a_sent_request(self, tool, req):
        req.return_value = _response({"data": {"id": "rr_1", "status": "queued"}, "meta": ["existing"]})
        result = tool.send_review_request(company=BIZ, email="pat@example.com", confirm=True)
        assert result["accepted"] is True and result["existing"] is False

    @pytest.mark.parametrize("method", ["run", "send_review_request"])
    def test_executor_keeps_a_string_confirmation_a_string(self, tool, req, method):
        # praisonaiagents casts "yes" to True for a bool parameter; Literal keeps the value as given.
        from typing import get_type_hints
        _coerce_value = getattr(pytest.importorskip("praisonaiagents.agent.tool_execution"), "_coerce_value", None)
        if _coerce_value is None:
            pytest.skip("this praisonaiagents has no _coerce_value")
        annotation = get_type_hints(getattr(tool, method))["confirm"]
        assert _coerce_value("yes", annotation, strict_model=True) == "yes"
        assert _coerce_value(True, annotation, strict_model=True) is True
        assert tool.get_schema()["function"]["parameters"]["properties"]["confirm"]["type"] == "boolean"

    def test_confirmed_request_is_sent(self, tool, req):
        req.return_value = _response({"data": {"id": "rr_1", "status": "scheduled"}, "meta": {"existing": False}})
        result = tool.send_review_request(company=BIZ, email="pat@example.com", delay_minutes=60, confirm=True)
        assert req.call_args.args == ("POST", f"{BASE_URL}/companies/{BIZ}/review-requests")
        assert req.call_args.kwargs["json"] == {"contact": {"email": "pat@example.com"},
                                                "channels": ["email"], "delay_minutes": 60}
        assert result == {"accepted": True, "request_id": "rr_1", "status": "scheduled", "existing": False,
                          "note": None}

    @pytest.mark.parametrize("email", ["", "no-at-sign", "a@b@c", "pat @example.com", "@", "pat@", "@example.com"])
    def test_bad_email(self, tool, req, email):
        assert "email" in tool.send_review_request(company=BIZ, email=email, confirm=True)["error"]
        req.assert_not_called()


class TestErrors:
    def test_unexpected_shapes_do_not_raise(self, tool, req):
        req.return_value = _response({"data": [{"uuid": BIZ, "address": ["Main St"]}, "x"], "meta": ["n"]})
        assert tool.list_businesses() == {"businesses": [{"id": BIZ, "name": None, "location": None, "city": None,
                                                          "website": None}], "count": 1}
        req.return_value = _response({"data": {"uuid": REV}, "meta": {"next_cursor": ["c"]}})
        assert tool.search_reviews(company=BIZ) == {"reviews": [], "count": 0, "next_cursor": ""}
        req.return_value = _response({"data": ["draft"]})
        assert "not ready" in tool.draft_reply(company=BIZ, review=REV)["error"]
        req.return_value = _response({"data": {"draft": {"text": "Thanks"}}})
        assert "not ready" in tool.draft_reply(company=BIZ, review=REV)["error"]

    def test_refusal_shows_reason_without_the_key(self, tool, req):
        req.return_value = _response({"detail": f"Invalid key {KEY}"}, status_code=401)
        result = tool.list_businesses()
        assert result["status_code"] == 401
        assert "Grades.com request failed (HTTP 401)" in result["error"]
        assert KEY not in result["error"]

    def test_rate_limit_keeps_retry_after(self, tool, req):
        req.return_value = _response({"title": "Too many requests"}, status_code=429, headers={"Retry-After": "30"})
        assert tool.list_businesses()["retry_after"] == "30"

    def test_connection_error_hides_the_key(self, tool, req):
        req.side_effect = RuntimeError(f"boom {KEY}")
        result = tool.list_businesses()
        assert KEY not in result["error"]

    def test_unreadable_answer(self, tool, req):
        req.return_value = _response(ValueError("not json"))
        assert "could not read" in tool.list_businesses()["error"]

    def test_a_redirect_is_not_a_success(self, tool, req):
        req.return_value = _response({"detail": "Temporary Redirect"}, status_code=307)
        result = tool.send_review_request(company=BIZ, email="pat@example.com", confirm=True)
        assert result == {"error": "Grades.com request failed (HTTP 307)", "status_code": 307}

    def test_unknown_action(self, tool, req):
        assert "Unknown action" in tool.run(action="delete_everything")["error"]
        req.assert_not_called()
