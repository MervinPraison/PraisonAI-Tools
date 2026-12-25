"""A search that a service refused is an error, not an empty list. No network is used."""

import json

import pytest
import requests

from praisonai_tools import (
    BraveSearchTool,
    LinkUpTool,
    SearxNGTool,
    SerpAPITool,
    SerperTool,
    ValyuTool,
)
from praisonai_tools.tools._http import http_error


def make_reply(status, body, headers=None):
    reply = requests.Response()
    reply.status_code = status
    reply._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    reply.headers.update(headers or {})
    return reply


@pytest.fixture
def answer(monkeypatch):
    """Let every request get this reply."""

    def set_reply(status, body, headers=None):
        monkeypatch.setattr(
            requests.Session, "send", lambda self, request, **kwargs: make_reply(status, body, headers)
        )

    return set_reply


# One line for each search: the call, a reply with one hit, a reply without a hit.
SEARCHES = [
    pytest.param(lambda: SerperTool(api_key="secret-key").search("x"),
                 {"organic": [{"title": "T"}]}, {"organic": []}, id="serper"),
    pytest.param(lambda: SerperTool(api_key="secret-key").news("x"),
                 {"news": [{"title": "T"}]}, {"news": []}, id="serper-news"),
    pytest.param(lambda: SerperTool(api_key="secret-key").images("x"),
                 {"images": [{"title": "T"}]}, {"images": []}, id="serper-images"),
    # SerpAPI answers 200 and still sets "error" when there is no hit.
    pytest.param(lambda: SerpAPITool(api_key="secret-key").search("x"),
                 {"organic_results": [{"title": "T"}]},
                 {"error": "Google hasn't returned any results for this query."}, id="serpapi"),
    pytest.param(lambda: SerpAPITool(api_key="secret-key").news("x"),
                 {"news_results": [{"title": "T"}]}, {}, id="serpapi-news"),
    pytest.param(lambda: SerpAPITool(api_key="secret-key").images("x"),
                 {"images_results": [{"title": "T"}]}, {}, id="serpapi-images"),
    pytest.param(lambda: BraveSearchTool(api_key="secret-key").search("x"),
                 {"web": {"results": [{"title": "T"}]}}, {}, id="brave"),
    pytest.param(lambda: BraveSearchTool(api_key="secret-key").news("x"),
                 {"results": [{"title": "T"}]}, {"results": []}, id="brave-news"),
    pytest.param(lambda: LinkUpTool(api_key="secret-key").search("x"),
                 {"results": [{"title": "T"}]}, {"results": []}, id="linkup"),
    pytest.param(lambda: ValyuTool(api_key="secret-key").search("x"),
                 {"results": [{"title": "T"}]}, {"results": []}, id="valyu"),
    pytest.param(lambda: SearxNGTool(url="https://search.example").search("x"),
                 {"results": [{"title": "T"}]}, {"results": []}, id="searxng"),
]


@pytest.mark.parametrize("search, hit, no_hit", SEARCHES)
def test_a_refused_search_is_an_error(answer, search, hit, no_hit):
    answer(401, {"message": "Unauthorized."})
    [result] = search()
    assert result["status_code"] == 401
    assert result["error"].endswith("request failed (HTTP 401): Unauthorized.")

    answer(429, {"error": "Too many requests"}, {"Retry-After": "7"})
    [result] = search()
    assert result["status_code"] == 429
    assert result["retry_after"] == "7"

    answer(500, b"<html>Server error</html>")
    [result] = search()
    assert result["status_code"] == 500
    assert result["error"].endswith("request failed (HTTP 500)")


@pytest.mark.parametrize("search, hit, no_hit", SEARCHES)
def test_a_search_that_worked_is_unchanged(answer, search, hit, no_hit):
    answer(200, hit)
    [result] = search()
    assert result["title"] == "T"

    answer(200, no_hit)
    assert search() == []


@pytest.mark.parametrize("output_type, result", [
    ("searchResults", []),
    ("sourcedAnswer", [{"content": ""}]),
])
def test_linkup_without_a_hit_is_no_error(answer, output_type, result):
    # LinkUp answers 400, not 200, when it found nothing.
    answer(400, {"statusCode": 400, "error": {
        "code": "SEARCH_QUERY_NO_RESULT",
        "message": "The query did not yield any result",
        "details": [],
    }})
    assert LinkUpTool(api_key="secret-key").search("x", output_type=output_type) == result


def test_linkup_with_a_bad_request_is_an_error(answer):
    answer(400, {"statusCode": 400, "error": {"code": "VALIDATION_ERROR", "message": "Validation failed"}})
    assert LinkUpTool(api_key="secret-key").search("x") == [
        {"error": "LinkUp request failed (HTTP 400): Validation failed", "status_code": 400}
    ]


@pytest.mark.parametrize("body, reason", [
    ({"message": "Unauthorized."}, "Unauthorized."),
    ({"error": "Invalid API key."}, "Invalid API key."),
    ({"error": {"code": "KEY", "message": "Wrong key"}}, "Wrong key"),
    ({"type": "ErrorResponse", "error": {"code": "SUBSCRIPTION_TOKEN_INVALID"}}, "code: SUBSCRIPTION_TOKEN_INVALID"),
    ({"errors": [{"message": "One"}, {"message": "Two"}]}, "One; Two"),
    ({"errors": {"email": ["is invalid"]}}, "email: is invalid"),
    ({"errorMessages": [], "errors": {"summary": "is required"}}, "summary: is required"),
    ({"detail": {"status": "invalid_api_key", "message": "Invalid API key"}}, "Invalid API key"),
    ({"data": [], "meta": {"status": 401, "msg": "Unauthorized"}}, "Unauthorized"),
])
def test_the_reason_is_found(body, reason):
    assert http_error(make_reply(401, body), "Service") == {
        "error": f"Service request failed (HTTP 401): {reason}",
        "status_code": 401,
    }


@pytest.mark.parametrize("body", [b"", b"<html></html>", {}, [], None, {"error": None}, {"ok": False}])
def test_a_body_without_a_reason_gives_the_status(body):
    assert http_error(make_reply(503, body), "Service") == {
        "error": "Service request failed (HTTP 503)",
        "status_code": 503,
    }


def test_a_long_reason_is_cut():
    assert len(http_error(make_reply(400, {"message": "x" * 5000}), "Service")["error"]) < 400


@pytest.mark.parametrize("status", [200, 201, 204])
def test_an_accepted_request_is_no_error(status):
    assert http_error(make_reply(status, {"error": "only a field"}), "Service") is None
