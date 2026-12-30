"""A web service that does not answer must not hang a tool."""

import ast
import socket
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

import praisonai_tools
from praisonai_tools import (
    FacebookTool, InstagramTool, LinkedInTool, MediumTool, OutlookTool, PinterestTool, ThreadsTool, TikTokTool,
)
from praisonai_tools.tools import _requests, facebook_tool

VERBS = {"get", "post", "put", "delete", "patch", "request"}
PACKAGE = Path(praisonai_tools.__file__).parent

URL = "https://example.com/file"
FACEBOOK = {"page_access_token": "test-token", "page_id": "1"}
META = {"access_token": "test-token"}

CALLS = [
    (FacebookTool, FACEBOOK, "post_text", {"text": "a"}),
    (FacebookTool, FACEBOOK, "post_image", {"image_url": URL}),
    (FacebookTool, FACEBOOK, "post_link", {"link": URL}),
    (FacebookTool, FACEBOOK, "post_video", {"video_url": URL}),
    (FacebookTool, FACEBOOK, "get_page_info", {}),
    (FacebookTool, FACEBOOK, "get_posts", {}),
    (FacebookTool, FACEBOOK, "delete_post", {"post_id": "1"}),
    (InstagramTool, {**META, "account_id": "1"}, "post_image", {"image_url": URL}),
    (InstagramTool, {**META, "account_id": "1"}, "post_carousel", {"image_urls": [URL, URL]}),
    (InstagramTool, {**META, "account_id": "1"}, "post_reel", {"video_url": URL}),
    (InstagramTool, {**META, "account_id": "1"}, "get_media", {}),
    (InstagramTool, {**META, "account_id": "1"}, "get_account_info", {}),
    (LinkedInTool, {**META, "person_urn": "1"}, "post_text", {"text": "a"}),
    (LinkedInTool, {**META, "person_urn": "1"}, "post_image", {"text": "a", "image_url": URL}),
    (LinkedInTool, {**META, "person_urn": "1"}, "post_article", {"text": "a", "article_url": URL}),
    (LinkedInTool, {**META, "person_urn": "1"}, "get_profile", {}),
    (LinkedInTool, {**META, "person_urn": "1"}, "delete_post", {"post_urn": "1"}),
    (MediumTool, {"token": "test-token"}, "get_user", {}),
    (MediumTool, {"token": "test-token"}, "publish_post", {"title": "a", "content": "a"}),
    (MediumTool, {"token": "test-token"}, "list_publications", {}),
    (PinterestTool, META, "create_pin", {"board_id": "1", "image_url": URL}),
    (PinterestTool, META, "create_video_pin", {"board_id": "1", "video_url": URL}),
    (PinterestTool, META, "list_boards", {}),
    (PinterestTool, META, "get_pin", {"pin_id": "1"}),
    (PinterestTool, META, "delete_pin", {"pin_id": "1"}),
    (PinterestTool, META, "get_account_info", {}),
    (ThreadsTool, {**META, "user_id": "1"}, "post_text", {"text": "a"}),
    (ThreadsTool, {**META, "user_id": "1"}, "post_image", {"image_url": URL}),
    (ThreadsTool, {**META, "user_id": "1"}, "post_video", {"video_url": URL}),
    (ThreadsTool, {**META, "user_id": "1"}, "post_carousel", {"items": [{"url": URL}, {"url": URL}]}),
    (ThreadsTool, {**META, "user_id": "1"}, "get_threads", {}),
    (ThreadsTool, {**META, "user_id": "1"}, "get_profile", {}),
    (TikTokTool, META, "get_creator_info", {}),
    (TikTokTool, META, "post_video", {"video_url": URL}),
    (TikTokTool, META, "get_post_status", {"publish_id": "1"}),
    (TikTokTool, META, "post_photo", {"photo_urls": [URL]}),
]
IDS = [f"{cls.__name__}.{method}" for cls, _, method, _ in CALLS]


@pytest.fixture
def silent_server():
    """The address of a server that accepts connections and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"


@pytest.mark.parametrize("cls,settings,method,arguments", CALLS, ids=IDS)
def test_no_answer_is_an_error_result(cls, settings, method, arguments, silent_server, monkeypatch):
    monkeypatch.setattr(_requests, "REQUEST_TIMEOUT", 0.2)
    monkeypatch.setattr(_requests, "UPLOAD_TIMEOUT", 0.2)
    module = __import__(cls.__module__, fromlist=["x"])
    monkeypatch.setattr(module, "GRAPH_API_BASE" if hasattr(module, "GRAPH_API_BASE") else "API_BASE", silent_server)

    result = getattr(cls(**settings), method)(**arguments)

    assert result == {"error": _requests.NO_ANSWER}


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n{"])
def test_a_broken_connection_is_an_error_result(answer, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as server:
        def serve():
            connection = server.accept()[0]
            with connection:
                connection.recv(65536)
                connection.sendall(answer)

        threading.Thread(target=serve, daemon=True).start()
        monkeypatch.setattr(facebook_tool, "GRAPH_API_BASE", f"http://127.0.0.1:{server.getsockname()[1]}")
        assert FacebookTool(**FACEBOOK).post_text(text="a") == {"error": _requests.NO_ANSWER}


def test_no_answer_when_publishing_after_the_first_step():
    created = MagicMock(status_code=200, json=lambda: {"id": "1"})
    with patch("requests.post", side_effect=[created, requests.ReadTimeout()]) as post, patch("time.sleep"):
        result = InstagramTool(access_token="test-token", account_id="1").post_image(image_url=URL)
    assert "may still have been carried out" in result["error"]
    assert post.call_count == 2  # not sent again


def test_outlook_reports_no_answer(silent_server, monkeypatch):
    monkeypatch.setattr(_requests, "REQUEST_TIMEOUT", 0.2)
    tool = OutlookTool()
    tool._token = "test-token"
    monkeypatch.setattr(OutlookTool, "GRAPH_BASE", silent_server)
    assert tool.send_email(to="a@example.com", subject="a", body="a") == {"error": _requests.NO_ANSWER}
    assert tool.list_emails() == [{"error": _requests.NO_ANSWER}]


def test_uploads_get_more_time(tmp_path):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"a")
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"error": {"code": "ok"}, "data": {"publish_id": "1", "upload_url": URL}}
    with patch("requests.post", return_value=ok) as post, patch("requests.put", return_value=ok) as put:
        FacebookTool(**FACEBOOK).post_video(video_url=URL)
        assert post.call_args.kwargs["timeout"] == _requests.UPLOAD_TIMEOUT
        FacebookTool(**FACEBOOK).post_video(video_path=str(video))
        assert post.call_args.kwargs["timeout"] == _requests.UPLOAD_TIMEOUT
        TikTokTool(access_token="test-token").post_video(video_path=str(video))
        assert post.call_args.kwargs["timeout"] == _requests.REQUEST_TIMEOUT
        assert put.call_args.kwargs["timeout"] == _requests.UPLOAD_TIMEOUT


def test_tools_load_without_requests():
    code = (
        "import sys; sys.modules['requests'] = None\n"
        "from praisonai_tools import FacebookTool, OutlookTool\n"
        "print(FacebookTool(page_access_token='test-token', page_id='1').post_text(text='a'))\n"
        "print(OutlookTool().send_email(to='a@example.com', subject='a', body='a'))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=100)
    assert done.stdout.count("requests not installed") == 2, done.stderr


def _calls_without_timeout(source):
    tree = ast.parse(source)
    if not any(isinstance(n, ast.Import) and any(a.name == "requests" for a in n.names) for n in ast.walk(tree)):
        return []
    return [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in VERBS
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "requests"
        and not any(k.arg in ("timeout", None) for k in node.keywords)
    ]


def test_every_requests_call_in_the_package_has_a_timeout():
    found = [
        f"{path.relative_to(PACKAGE)}:{line}"
        for path in sorted(PACKAGE.rglob("*.py")) for line in _calls_without_timeout(path.read_text(encoding="utf-8"))
    ]
    assert found == []
    assert _calls_without_timeout("import requests\nrequests.get('x')\nrequests.get('x', timeout=1)") == [2]
