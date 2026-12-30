"""Tools that read any address they are given use the shared fetch helper."""

import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools import BrightDataTool, WebToolsTool
from praisonai_tools.recipe_tools.web_tool import WebTool

pytest.importorskip("praisonaiagents.tools.url_safety")


@pytest.fixture
def server():
    """A web server of this machine; ``server.seen`` holds what it was asked."""
    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            httpd.seen.append((self.command, self.path, self.headers.get("X-Test"), body))
            self.send_response(404 if self.path == "/robots.txt" else 302 if self.path == "/old" else 200)
            if self.path == "/old":
                self.send_header("Location", "/new")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(b"<html><title>Hi</title><p>text</p></html>")

        do_GET = do_POST = do_HEAD = answer

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    httpd.seen, httpd.url = [], f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def test_local_addresses_are_refused(server, monkeypatch, tmp_path):
    pytest.importorskip("bs4")
    monkeypatch.delenv("ALLOW_LOCAL_CRAWL", raising=False)
    web, recipe = WebToolsTool(), WebTool()
    for url in (server.url, server.url.replace("127.0.0.1", "localhost"), "http://169.254.169.254/latest", "file:///etc/hosts"):
        for call in (lambda: web.fetch(url), lambda: web.fetch(url, method="POST", data={"a": 1}), lambda: web.head(url)):
            assert "URL blocked" in call()["error"]
        for call in (lambda: recipe.fetch(url), lambda: recipe.fetch(url, respect_robots=False),
                     lambda: recipe.fetch_sitemap(url), lambda: recipe._download_image(url, tmp_path / "a")):
            with pytest.raises(ValueError, match="URL blocked"):
                call()
    assert server.seen == []


def test_the_requests_are_as_before(server, monkeypatch):
    pytest.importorskip("bs4")
    monkeypatch.setenv("ALLOW_LOCAL_CRAWL", "true")
    web = WebToolsTool()
    got = web.fetch(server.url + "/old", headers={"X-Test": "1"})
    assert got["status_code"] == 200 and "text" in got["content"] and isinstance(got["headers"], dict)
    assert web.fetch(server.url + "/p", method="POST", data={"a": 1})["status_code"] == 200
    assert web.head(server.url + "/old")["url"] == server.url + "/new"
    page = WebTool().fetch(server.url + "/page")
    assert (page.title, page.status_code) == ("Hi", 200)
    assert [(m, p) for m, p, *_ in server.seen] == [
        ("GET", "/old"), ("GET", "/new"), ("POST", "/p"), ("HEAD", "/old"), ("HEAD", "/new"),
        ("GET", "/robots.txt"), ("GET", "/page")]
    assert server.seen[1][2] == "1" and server.seen[2][3].replace(b" ", b"") == b'{"a":1}'


def test_an_older_core_says_what_to_do(monkeypatch):
    monkeypatch.setitem(sys.modules, "praisonaiagents.tools.url_safety", None)
    assert "praisonaiagents 1.8 or newer" in WebToolsTool().fetch("https://a.example")["error"]
    with pytest.raises(ImportError, match="praisonaiagents 1.8 or newer"):
        WebTool().can_fetch("https://a.example/page")


@pytest.mark.parametrize("status, allowed", [(200, False), (401, False), (403, False), (404, True), (503, False)])
def test_the_status_of_robots_txt_decides(status, allowed):
    answer = MagicMock(status_code=status, text="User-agent: *\nDisallow: /")
    with patch("praisonai_tools.recipe_tools.web_tool.fetch_public", return_value=answer):
        assert WebTool().can_fetch("https://a.example/page") is allowed


@pytest.mark.parametrize("path, verify", [(None, True), ("/certs/bd.crt", "/certs/bd.crt")])
def test_brightdata_checks_the_certificate(monkeypatch, path, verify):
    monkeypatch.delenv("BRIGHTDATA_CA_CERT", raising=False)
    if path:
        monkeypatch.setenv("BRIGHTDATA_CA_CERT", path)
    with patch("requests.get", return_value=MagicMock(status_code=200, text="x")) as get:
        assert BrightDataTool("me", "pw").scrape("https://a.example")["content"] == "x"
    assert get.call_args.kwargs["verify"] == verify


def test_brightdata_names_the_setting_for_its_certificate():
    import requests

    with patch("requests.get", side_effect=requests.exceptions.SSLError("bad certificate")):
        assert "BRIGHTDATA_CA_CERT" in BrightDataTool("me", "pw").scrape("https://a.example")["error"]
