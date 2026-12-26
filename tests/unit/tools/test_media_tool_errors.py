"""Zoom, ElevenLabs, Giphy, Oxylabs and SurrealDB report a refused request. No network is used."""

import json

import pytest
import requests

from praisonai_tools import ElevenLabsTool, GiphyTool, OxylabsTool, SurrealDBTool, ZoomTool


@pytest.fixture
def answer(monkeypatch):
    """Let requests get these replies, the last one for all further requests. Returns the requests."""
    sent = []

    def set_replies(*replies):
        waiting = list(replies)

        def send(self, request, **kwargs):
            sent.append(request)
            status, body = waiting.pop(0) if len(waiting) > 1 else waiting[0]
            reply = requests.Response()
            reply.status_code = status
            reply._content = body if isinstance(body, bytes) else json.dumps(body).encode()
            return reply

        monkeypatch.setattr(requests.Session, "send", send)
        return sent

    return set_replies


elevenlabs = ElevenLabsTool(api_key="k")
giphy = GiphyTool(api_key="k")
oxylabs = OxylabsTool(username="u", password="p")
surrealdb = SurrealDBTool(url="ws://db.example/rpc")

LISTS = {
    "elevenlabs-voices": lambda: elevenlabs.list_voices(),
    "elevenlabs-models": lambda: elevenlabs.list_models(),
    "giphy-search": lambda: giphy.search("x"),
    "giphy-trending": lambda: giphy.trending(),
    "surrealdb-query": lambda: surrealdb.query("SELECT 1"),
    "surrealdb-select": lambda: surrealdb.select("person"),
}
SINGLE = {
    "elevenlabs-voice": lambda: elevenlabs.get_voice("1"),
    "elevenlabs-history": lambda: elevenlabs.get_history(),
    "elevenlabs-user": lambda: elevenlabs.get_user_info(),
    "giphy-random": lambda: giphy.random(),
    "oxylabs-scrape": lambda: oxylabs.scrape("https://site.example"),
    "surrealdb-create": lambda: surrealdb.create("person", {"name": "Ada"}),
}


@pytest.mark.parametrize("call", LISTS.values(), ids=LISTS.keys())
def test_a_refused_list_is_an_error(answer, call):
    answer((401, {"message": "Unauthorized"}))
    [result] = call()
    assert result["status_code"] == 401
    assert result["error"].endswith("request failed (HTTP 401): Unauthorized")

    answer((500, b"<html></html>"))
    [result] = call()
    assert result["status_code"] == 500


@pytest.mark.parametrize("call", SINGLE.values(), ids=SINGLE.keys())
def test_a_refused_request_is_an_error(answer, call):
    answer((401, {"message": "Unauthorized"}))
    assert call()["status_code"] == 401
    answer((500, b"<html></html>"))
    assert call()["status_code"] == 500


def test_surrealdb_says_what_is_wrong_with_the_query(answer):
    answer((400, {
        "code": 400,
        "details": "Request problems detected",
        "description": "There is a problem with your request.",
        "information": "There was a problem with the database: Parse error: Unexpected token `FORM`",
    }))
    [result] = surrealdb.query("SELECT * FORM person")
    assert result["error"].endswith("Parse error: Unexpected token `FORM`")


@pytest.mark.parametrize("call", [
    lambda: ElevenLabsTool(api_key="LONG-KEY").list_voices()[0],
    lambda: ElevenLabsTool(api_key="LONG-KEY").get_user_info(),
    lambda: GiphyTool(api_key="LONG-KEY").search("x")[0],
    lambda: OxylabsTool(username="u", password="LONG-KEY").scrape("https://site.example"),
    lambda: ZoomTool(account_id="a", client_id="b", client_secret="LONG-KEY").get_meeting("1"),
])
def test_a_repeated_key_is_hidden(answer, call):
    answer((401, {"message": "Unknown key LONG-KEY"}))
    assert call()["error"].endswith("(HTTP 401): Unknown key ***")


def test_good_replies_are_unchanged(answer):
    answer((200, {"voices": []}))
    assert elevenlabs.list_voices() == []
    answer((200, [{"model_id": "m"}]))
    assert elevenlabs.list_models() == [{"model_id": "m"}]
    answer((200, {"data": []}))
    assert giphy.search("x") == []
    answer((200, {"results": [{"content": "page"}]}))
    assert oxylabs.scrape("https://site.example") == {"url": "https://site.example", "content": "page"}
    answer((200, [{"status": "OK", "result": [{"id": "person:1"}]}]))
    assert surrealdb.create("person", {"name": "Ada"})["status"] == "OK"


TOKEN = (200, {"access_token": "first", "expires_in": 3600})


def new_zoom():
    return ZoomTool(account_id="a", client_id="b", client_secret="ZOOM-SECRET")


@pytest.mark.parametrize("call", [
    lambda zoom: zoom.list_meetings()[0],
    lambda zoom: zoom.create_meeting("t"),
    lambda zoom: zoom.get_meeting("1"),
    lambda zoom: zoom.delete_meeting("1"),
])
def test_zoom_reports_a_refused_request(answer, call):
    answer(TOKEN, (404, {"code": 3001, "message": "Meeting does not exist"}))
    assert call(new_zoom()) == {
        "error": "Zoom request failed (HTTP 404): Meeting does not exist",
        "status_code": 404,
    }


def test_zoom_good_replies(answer):
    zoom = new_zoom()
    meeting = {"id": 5, "topic": "t", "start_time": "s", "duration": 60, "join_url": "j"}
    sent = answer((200, {"access_token": "first"}), (200, {"meetings": [{**meeting, "type": 2}]}))
    assert zoom.list_meetings() == [meeting]
    answer((201, {"id": 5, "topic": "t", "join_url": "j", "start_url": "s"}))
    assert zoom.create_meeting("t", start_time="2027-01-01T10:00:00Z") == {"id": 5, "topic": "t", "join_url": "j", "start_url": "s"}
    answer((204, b""))
    assert zoom.delete_meeting("5") == {"success": True}
    answer((200, {"id": 5}))
    assert zoom.get_meeting("5") == {"id": 5}
    assert [(r.method, r.url) for r in sent] == [
        ("POST", "https://zoom.us/oauth/token"),
        ("GET", "https://api.zoom.us/v2/users/me/meetings"),
        ("POST", "https://api.zoom.us/v2/users/me/meetings"),
        ("DELETE", "https://api.zoom.us/v2/meetings/5"),
        ("GET", "https://api.zoom.us/v2/meetings/5"),
    ]
    assert sent[0].body == "grant_type=account_credentials&account_id=a"
    assert json.loads(sent[2].body) == {
        "topic": "t", "type": 2, "duration": 60, "start_time": "2027-01-01T10:00:00Z",
    }


@pytest.mark.parametrize("body", [None, [], "x"])
def test_zoom_unexpected_reply_is_an_error(answer, body):
    answer(TOKEN, (200, body))
    zoom = new_zoom()
    assert zoom.list_meetings() == [{"error": "Zoom sent an unexpected reply"}]
    assert zoom.create_meeting("t") == {"error": "Zoom sent an unexpected reply"}


def test_zoom_other_unusual_replies(answer):
    answer((200, {"access_token": "first", "expires_in": None}), (200, {"meetings": None}))
    zoom = new_zoom()
    assert zoom.list_meetings() == []
    answer((204, b""))
    assert "error" in zoom.create_meeting("t")


def test_zoom_hides_a_repeated_token(answer):
    answer(TOKEN, (401, {"message": "Invalid access token first"}))
    assert new_zoom().get_meeting("1")["error"].endswith("Invalid access token ***")


def test_zoom_sign_in_without_a_token(answer):
    sent = answer((200, {}))
    assert new_zoom().get_meeting("1") == {"error": "Zoom sign-in sent no access token"}
    assert len(sent) == 1


def test_zoom_no_connection(monkeypatch):
    def send(self, request, **kwargs):
        raise requests.ConnectionError("https://api.zoom.us/private")

    monkeypatch.setattr(requests.Session, "send", send)
    assert new_zoom().get_meeting("1") == {"error": "ConnectionError"}


def test_zoom_failed_sign_in_is_the_error(answer):
    sent = answer((400, {"reason": "Invalid client_id or client_secret", "error": "invalid_client"}))
    [result] = new_zoom().list_meetings()
    assert result == {
        "error": "Zoom sign-in request failed (HTTP 400): Invalid client_id or client_secret",
        "status_code": 400,
    }
    assert len(sent) == 1  # Zoom is not called without a token


def test_zoom_signs_in_again_when_the_token_is_old(answer, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("praisonai_tools.tools.zoom_tool.time.time", lambda: now[0])
    zoom = new_zoom()
    sent = answer((200, {"access_token": "first", "expires_in": 1800}), (200, {"meetings": []}))
    zoom.list_meetings()
    zoom.list_meetings()
    assert [r.url.split("/")[2] for r in sent] == ["zoom.us", "api.zoom.us", "api.zoom.us"]

    now[0] += 1750  # less than a minute is left
    sent.clear()
    answer((200, {"access_token": "second", "expires_in": 3600}), (200, {"meetings": []}))
    zoom.list_meetings()
    assert [r.headers["Authorization"] for r in sent][1] == "Bearer second"


def test_zoom_signs_in_again_after_a_401(answer):
    zoom = new_zoom()
    answer(TOKEN, (401, {"code": 124, "message": "Invalid access token."}))
    assert zoom.list_meetings()[0]["status_code"] == 401
    sent = answer((200, {"access_token": "second", "expires_in": 3600}), (404, {}))
    sent.clear()
    zoom.get_meeting("1")
    zoom.get_meeting("1")  # a 404 keeps the token
    assert [r.headers["Authorization"] for r in sent][1:] == ["Bearer second", "Bearer second"]


def test_zoom_without_credentials(answer, monkeypatch):
    for name in ("ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert "required" in ZoomTool().get_meeting("1")["error"]
