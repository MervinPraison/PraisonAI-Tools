"""Unit tests for TinyFishTool."""

import io
import json
import os
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from praisonai_tools.tools.tinyfish_tool import (
    TINYFISH_CLIENT_NAME,
    TINYFISH_FETCH_URL,
    TINYFISH_MAX_FETCH_URLS,
    TINYFISH_MAX_SEARCH_RESULTS,
    TINYFISH_SEARCH_URL,
    TinyFishTool,
    _NoRedirect,
    tinyfish_fetch,
    tinyfish_search,
)

API_KEY = "test-tinyfish-key"


class _FakeResponse:
    def __init__(self, raw: bytes):
        self._raw = raw

    def read(self, amt=None):
        return self._raw if amt is None else self._raw[:amt]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _opener(payload=None, raw=None, side_effect=None, captured=None):
    def fake_open(request, timeout=None):
        if captured is not None:
            captured["url"] = request.full_url
            captured["method"] = request.get_method()
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            captured["body"] = json.loads(request.data) if request.data else None
        if side_effect is not None:
            raise side_effect
        return _FakeResponse(raw if raw is not None else json.dumps(payload).encode("utf-8"))

    opener = MagicMock()
    opener.open.side_effect = fake_open
    return patch("urllib.request.build_opener", return_value=opener)


SEARCH = {
    "query": "q",
    "results": [
        {"position": 1, "title": "T", "url": "https://example.com", "snippet": "hello", "site_name": "example.com", "date": "2026-12-01"},
        {"position": 2, "title": "no url"},
    ],
}
FETCH = {
    "results": [{"url": "https://example.com", "title": "Example", "text": "# Example", "format": "markdown"}],
    "errors": [{"url": "https://example.com/missing", "error": "page_not_found"}],
}


class TestImportAndSchema:
    def test_import_via_package(self):
        from praisonai_tools import TinyFishTool as PkgTool

        assert PkgTool is TinyFishTool

    def test_schema_generation(self):
        schema = TinyFishTool(api_key=API_KEY).get_schema()
        assert schema["function"]["name"] == "tinyfish"
        props = schema["function"]["parameters"]["properties"]
        for name in ("action", "query", "urls", "max_results", "include_domains", "exclude_domains", "location", "language", "format"):
            assert name in props

    def test_key_from_env(self):
        with patch.dict(os.environ, {"TINYFISH_API_KEY": " env-key "}, clear=True):
            assert TinyFishTool().api_key == "env-key"


class TestSearch:
    def test_request_and_mapping(self):
        captured = {}
        with _opener(SEARCH, captured=captured):
            out = TinyFishTool(api_key=API_KEY).search("python", include_domains=["docs.python.org", " "], location="US")

        parts = urlsplit(captured["url"])
        assert f"{parts.scheme}://{parts.netloc}" == TINYFISH_SEARCH_URL
        assert parse_qs(parts.query) == {"query": ["python"], "include_domains": ["docs.python.org"], "location": ["US"]}
        assert captured["method"] == "GET"
        assert captured["headers"]["x-api-key"] == API_KEY
        assert captured["headers"]["x-tf-client-name"] == TINYFISH_CLIENT_NAME
        assert out == [{
            "title": "T",
            "url": "https://example.com",
            "snippet": "hello",
            "site_name": "example.com",
            "date": "2026-12-01",
            "provider": "tinyfish",
        }]

    def test_caps_results(self):
        many = {"results": [{"url": f"https://a.com/{i}"} for i in range(15)]}
        with _opener(many):
            assert len(TinyFishTool(api_key=API_KEY).search("q", max_results=50)) == TINYFISH_MAX_SEARCH_RESULTS
        with _opener(many):
            assert len(TinyFishTool(api_key=API_KEY).search("q", max_results=3)) == 3

    def test_no_request_without_query_or_key(self):
        with _opener(SEARCH) as build:
            assert TinyFishTool(api_key=API_KEY).search("") == [{"error": "query is required"}]
            with patch.dict(os.environ, {}, clear=True):
                out = TinyFishTool().search("q")
            assert "TINYFISH_API_KEY" in out[0]["error"]
            build.assert_not_called()

    def test_http_error_message(self):
        body = io.BytesIO(json.dumps({"error": {"code": "UNAUTHORIZED", "message": "Invalid API key"}}).encode())
        err = HTTPError(TINYFISH_SEARCH_URL, 401, "Unauthorized", {}, body)
        with _opener(side_effect=err):
            out = TinyFishTool(api_key=API_KEY).search("q")
        assert out == [{"error": "TinyFish API error (401): Invalid API key"}]

    def test_network_error(self):
        with _opener(side_effect=URLError("down")):
            out = TinyFishTool(api_key=API_KEY).search("q")
        assert out == [{"error": "Could not reach TinyFish: down"}]

    def test_invalid_json(self):
        with _opener(raw=b"<html>"):
            out = TinyFishTool(api_key=API_KEY).search("q")
        assert out[0]["error"].startswith("TinyFish returned invalid JSON")

    def test_module_function(self):
        with patch.dict(os.environ, {"TINYFISH_API_KEY": API_KEY}, clear=True), _opener(SEARCH):
            assert tinyfish_search("q")[0]["url"] == "https://example.com"


class TestFetch:
    def test_request_and_mapping(self):
        captured = {}
        with _opener(FETCH, captured=captured):
            out = TinyFishTool(api_key=API_KEY).fetch("https://example.com, https://example.com/missing,https://example.com")

        assert captured["url"] == TINYFISH_FETCH_URL
        assert captured["method"] == "POST"
        assert captured["body"] == {"urls": ["https://example.com", "https://example.com/missing"], "format": "markdown"}
        assert captured["headers"]["x-tf-client-name"] == TINYFISH_CLIENT_NAME
        assert out == [
            {"url": "https://example.com", "title": "Example", "text": "# Example", "provider": "tinyfish"},
            {"url": "https://example.com/missing", "error": "page_not_found", "provider": "tinyfish"},
        ]

    def test_validation_without_request(self):
        tool = TinyFishTool(api_key=API_KEY)
        with _opener(FETCH) as build:
            assert tool.fetch([]) == [{"error": "urls is required"}]
            assert "http(s) URL" in tool.fetch(["file:///etc/passwd"])[0]["error"]
            assert "http(s) URL" in tool.fetch("https://[bad")[0]["error"]
            too_many = [f"https://a.com/{i}" for i in range(TINYFISH_MAX_FETCH_URLS + 1)]
            assert "at most" in tool.fetch(too_many)[0]["error"]
            assert "format" in tool.fetch(["https://a.com"], format="pdf")[0]["error"]
            build.assert_not_called()

    def test_run_dispatch(self):
        with _opener(FETCH):
            out = TinyFishTool(api_key=API_KEY).run(action="fetch", urls=["https://example.com"], format="html")
        assert out[0]["title"] == "Example"
        assert TinyFishTool(api_key=API_KEY).run(action="nope") == [{"error": "Unknown action: nope"}]

    def test_module_function(self):
        with patch.dict(os.environ, {"TINYFISH_API_KEY": API_KEY}, clear=True), _opener(FETCH):
            assert tinyfish_fetch(["https://example.com"])[0]["text"] == "# Example"


class TestReviewFixes:
    def test_commas_inside_urls_are_kept(self):
        captured = {}
        with _opener(FETCH, captured=captured):
            TinyFishTool(api_key=API_KEY).fetch("https://a.com/?q=one,two\nhttps://b.com/x, https://c.com/")
        assert captured["body"]["urls"] == ["https://a.com/?q=one,two", "https://b.com/x", "https://c.com/"]

    def test_malformed_fetch_response_is_an_error(self):
        for payload in ({}, {"results": None}, {"results": [], "errors": "oops"}):
            with _opener(payload):
                out = TinyFishTool(api_key=API_KEY).fetch(["https://a.com"])
            assert out == [{"error": "TinyFish returned an invalid response shape"}]

    def test_unreadable_error_body_keeps_the_status(self):
        err = HTTPError(TINYFISH_SEARCH_URL, 502, "Bad Gateway", {}, io.BytesIO(b""))
        err.read = MagicMock(side_effect=TimeoutError("read timed out"))
        with _opener(side_effect=err):
            assert TinyFishTool(api_key=API_KEY).search("q") == [{"error": "TinyFish API error (502)"}]

    def test_key_with_control_characters_is_refused_without_a_request(self):
        with patch("urllib.request.build_opener") as build:
            tool = TinyFishTool(api_key="abc\ndef")
            for out in (tool.search("q"), tool.fetch(["https://a.com"])):
                assert "control characters" in out[0]["error"]
                assert "abc" not in out[0]["error"]
        build.assert_not_called()

    def test_unexpected_errors_report_only_the_type(self):
        with _opener(side_effect=ValueError(f"bad header {API_KEY}")):
            out = TinyFishTool(api_key=API_KEY).search("q")
        assert out == [{"error": "TinyFish request failed: ValueError"}]


def test_bad_action_and_max_results_are_error_rows():
    tool = TinyFishTool(api_key=API_KEY)
    with _opener(SEARCH) as build:
        assert tool.run(action=None, query="q") == [{"error": "Unknown action: "}]
        for value in ("five", None, float("inf")):
            assert tool.run(query="q", max_results=value) == [{"error": "max_results must be an integer"}]
    build.assert_not_called()


def test_requests_refuse_redirects():
    assert _NoRedirect().redirect_request() is None
    tool = TinyFishTool(api_key=API_KEY)
    for call, payload in ((lambda: tool.search("q"), SEARCH), (lambda: tool.fetch(["https://a.com"]), FETCH)):
        with _opener(payload) as build:
            call()
        build.assert_called_once_with(_NoRedirect)
