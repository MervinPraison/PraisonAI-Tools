"""A failed request gives a short error text: type and status or cause. No network is used."""

import ast
import http.client
import logging
import re
import ssl
import urllib.error
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import requests
from urllib3 import exceptions as u3
from urllib3.exceptions import MaxRetryError, NewConnectionError

import praisonai_tools as tools
from praisonai_tools.tools._http import error_text, hide, short_request_errors

KEY = "k3yvalue-0123456789"
PACKAGE = Path(tools.__file__).parent
LOGGERS = (
    "httpx", "httpx2", "httpcore.http11", "httpcore2.http11", "urllib3.connection", "urllib3.connectionpool",
    "urllib3.util.retry", "slack_sdk.web.base_client",
)

CALLS = [pytest.param(call, id=name) for name, call in {
    "serpapi": lambda: tools.SerpAPITool(KEY).search("a"),
    "serpapi-images": lambda: tools.SerpAPITool(KEY).images("a"),
    "serpapi-news": lambda: tools.SerpAPITool(KEY).news("a"),
    "giphy": lambda: tools.GiphyTool(KEY).search("a"),
    "giphy-trending": lambda: tools.GiphyTool(KEY).trending(),
    "giphy-random": lambda: tools.GiphyTool(KEY).random(),
    "trello": lambda: tools.TrelloTool(api_key=KEY, token=KEY).list_boards(),
    "calcom": lambda: tools.CalComTool(KEY).list_bookings(),
    "youtube": lambda: tools.YouTubeTool(KEY).search("a"),
    "weather": lambda: tools.WeatherTool(KEY).get_current(lat=1, lon=2),
    "telegram": lambda: tools.TelegramTool(f"123456:{KEY}").get_me(),
    "discord": lambda: tools.DiscordTool(webhook_url=f"https://discord.com/api/webhooks/1/{KEY}").send_webhook("a"),
    "facebook": lambda: tools.FacebookTool(KEY, "1").get_page_info(),
    "facebook-delete": lambda: tools.FacebookTool(KEY, "1").delete_post("1"),
    "threads": lambda: tools.ThreadsTool(access_token=KEY, user_id="1").get_threads(),
    "instagram": lambda: tools.InstagramTool(access_token=KEY, account_id="1").get_media(),
}.items()]


@pytest.fixture
def output(caplog):
    """Run a call; give its result or raised error as text, and all log lines with tracebacks."""
    for name in (None, *LOGGERS):
        caplog.set_level(logging.DEBUG, logger=name)

    def run(call):
        try:
            text = repr(call())
        except Exception as exc:
            logging.getLogger().exception("call failed")
            text = f"{exc} {exc!r}"
        return text, caplog.text

    return run


def refuse(self, request, **kwargs):
    try:
        raise NewConnectionError(None, KEY) from ConnectionRefusedError(111, "Connection refused")
    except NewConnectionError as exc:
        raise requests.ConnectionError(MaxRetryError(None, request.url, exc), request=request)


def deny(self, request, **kwargs):
    response = requests.Response()
    response.status_code, response.reason, response.url = 401, "Unauthorized", request.url
    response.request, response._content = request, f'{{"error": "no {KEY}", "description": "no 123456:{KEY}"}}'.encode()
    return response


@pytest.mark.parametrize("call", CALLS)
def test_no_connection(monkeypatch, output, call):
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", refuse)
    text, log = output(call)
    assert re.search(r"ConnectionError at [\w.]+ \(Connection refused\)", text + log)
    assert KEY not in text + log


@pytest.mark.parametrize("call", CALLS)
def test_unauthorized(monkeypatch, output, call):
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", deny)
    text, log = output(call)
    assert KEY not in text + log


@pytest.mark.parametrize("call", [
    lambda: tools.YouTubeTool(KEY).search("a"),
    lambda: tools.WeatherTool(KEY).get_current(lat=1, lon=2),
], ids=["youtube", "weather"])
def test_status_in_the_text(monkeypatch, output, call):
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", deny)
    text, log = output(call)
    assert "HTTPError: 401 Unauthorized" in text and "HTTPError: 401 Unauthorized" in log


@pytest.mark.parametrize("call", [
    lambda: tools.LinkedInTool(KEY).get_profile(),
    lambda: tools.MediumTool(KEY).get_user(),
    lambda: tools.PinterestTool(KEY).list_boards(),
    lambda: tools.TikTokTool(KEY).get_creator_info(),
], ids=["linkedin", "medium", "pinterest", "tiktok"])
def test_answer_shows_stars_for_the_key(monkeypatch, output, call):
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", deny)
    text, log = output(call)
    assert "***" in text
    assert KEY not in text + log


@pytest.mark.parametrize("method", ["get_user", "list_publications"])
def test_cause_stays_when_one_method_calls_another(monkeypatch, output, method):
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", refuse)
    assert "ConnectionError at api.medium.com (Connection refused)" in output(getattr(tools.MediumTool(KEY), method))[1]


def httpx_error(request):
    raise httpx.ConnectError(KEY) from ConnectionRefusedError(111, "Connection refused")


def other_error(request):
    raise RuntimeError(f"no answer from https://a.example/{KEY}")


@pytest.mark.parametrize("call", [
    lambda: tools.AgentIDTool(KEY).verify("https://a.example"),
    lambda: tools.AgentFolioTool(KEY).check_behavioral_trust("a", "b"),
], ids=["agentid", "agentfolio"])
@pytest.mark.parametrize("answer, result, line", [
    (lambda request: httpx.Response(401, text=f"no {KEY}"), "API error (401): no ***", "HTTP Request: GET https://"),
    (httpx_error, "Connection error: ConnectError at ", "(Connection refused)"),
    (other_error, "Unexpected error: no answer from https://...", "no answer from https://..."),
], ids=["401", "connection", "other"])
def test_httpx(monkeypatch, output, call, answer, result, line):
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, request: answer(request))
    text, log = output(call)
    assert result in text and line in log
    assert KEY not in text + log


@pytest.mark.parametrize("path, shown", [
    (f"/x?key={KEY}&q=a", "/x?key=***&q=a"),
    (f"/x?apiKey='{KEY}'", "/x?apiKey=***'"),
    (f"/x?access_token={KEY}", "/x?access_token=***"),
    (f"/x?client_secret={KEY}", "/x?client_secret=***"),
    (f"/x?password={KEY}", "/x?password=***"),
    (f"/x?appid={KEY}", "/x?appid=***"),
    (f"/x?signature={KEY}", "/x?signature=***"),
    (f"/bot123456:{KEY}/getMe", "/bot***/getMe"),
    (f"/bot%20123456:{KEY}/getMe", "/bot***/getMe"),
    (f"/api/webhooks/1/{KEY}?wait=true", "/api/webhooks/1/***?wait=true"),
    ("/bot2024/list?q=a", "/bot2024/list?q=a"),
])
def test_log_line(output, path, shown):
    def log():
        for name in LOGGERS[1:]:  # ``praisonaiagents`` has its own filter for ``httpx``
            logging.getLogger(name).warning('%s:%s "GET %s" %s', "a.example", 443, path, 200)

    _, text = output(log)
    assert text.count(f'a.example:443 "GET {shown}" 200') == len(LOGGERS) - 1


def test_log_line_with_a_header(output):
    def log():
        for name in LOGGERS[1:]:
            logging.getLogger(name).warning("failed: Illegal header value %r", f"Bearer {KEY}\n".encode())

    _, text = output(log)
    assert text.count("failed: Illegal header value ***") == len(LOGGERS) - 1
    assert KEY not in text


def test_google_maps(output):
    class TransportError(Exception):
        """Like the one of the SDK: the text is the text of the error of ``requests``."""

    maps = tools.GoogleMapsTool(KEY)
    maps._client = Mock()
    for name in ("geocode", "reverse_geocode", "places", "place", "directions", "distance_matrix"):
        getattr(maps._client, name).side_effect = TransportError(
            f"Max retries exceeded with url: /maps/api?address=a&key={KEY} (Caused by X)"
        )
    text, log = output(lambda: [
        maps.geocode("a"), maps.reverse_geocode(1, 2), maps.search_places("a"),
        maps.place_details("a"), maps.directions("a", "b"), maps.distance("a", "b"),
    ])
    assert text.count("Max retries exceeded with url: ... (Caused by X)") == 6
    assert KEY not in text + log


def test_brightdata_with_a_wrong_host(output):
    text, log = output(lambda: tools.BrightDataTool("me", KEY, "a.example:99999").scrape("https://a.example"))
    assert "check the address" in text
    assert KEY not in text + log


BROKEN = f"{KEY}\n{KEY}"  # as read from a file with two lines


@pytest.mark.parametrize("call", [
    lambda: tools.NotionTool(api_key=BROKEN).search("a"),
    lambda: tools.StripeTool(api_key=BROKEN).get_customer("a"),
    lambda: tools.HubSpotTool(BROKEN).get_contact("1"),
    lambda: tools.SerperTool(api_key=BROKEN).search("a"),
    lambda: tools.LinkedInTool(BROKEN).get_profile(),
    lambda: tools.MediumTool(BROKEN).get_user(),
    lambda: tools.PinterestTool(BROKEN).list_boards(),
    lambda: tools.TikTokTool(BROKEN).get_creator_info(),
    lambda: tools.KeenableSearchTool(api_key=BROKEN).search("a"),  # uses ``urllib``
], ids=["notion", "stripe", "hubspot", "serper", "linkedin", "medium", "pinterest", "tiktok", "keenable"])
def test_key_with_a_line_break(monkeypatch, output, call):
    monkeypatch.setattr("http.client.HTTPConnection.connect", Mock(side_effect=AssertionError("no network")))
    text, log = output(call)
    assert "check the key for spaces and line breaks" in text
    assert KEY not in text + log


def test_slack_token_with_a_line_break(monkeypatch, output):
    pytest.importorskip("slack_sdk")
    monkeypatch.setattr("http.client.HTTPConnection.connect", lambda self: setattr(self, "sock", Mock()))
    monkeypatch.setattr("http.client.HTTPSConnection.connect", lambda self: setattr(self, "sock", Mock()))
    slack = tools.SlackTool(token=BROKEN)
    text, log = output(lambda: [
        slack.send_message("#a", "x"), slack.reply_to_thread("C1", "1.1", "x"),
        slack.list_channels(), slack.get_history("C1"), slack.list_users(),
    ])
    assert text.count("Invalid header value: check the key for spaces and line breaks") == 5
    assert KEY not in text + log


def test_qdrant(output):
    qdrant = tools.QdrantTool(url="http://a.example", api_key=KEY)
    qdrant._client = Mock()
    qdrant._client.get_collections.side_effect = qdrant._client.get_collection.side_effect = Exception(
        f"Illegal header value b'{KEY}\\n'"
    )
    text, log = output(lambda: [qdrant.list_collections(), qdrant.get_collection("a")])
    assert text.count("Illegal header value: check the key for spaces and line breaks") == 2
    assert KEY not in text + log


def test_jira(output):
    jira = tools.JiraTool("https://a.example", "me@a.example", KEY)
    jira._client = Mock()
    jira._client.search_issues.side_effect = jira._client.issue.side_effect = Exception(
        f"JiraError HTTP 401 url: https://a.example/{KEY}\n\ttext: Log in first\n\t\n"
        f"\trequest headers = {{'Authorization': 'Basic {KEY}'}}\n\tresponse headers = {{'Set-Cookie': '{KEY}'}}"
    )
    text, log = output(lambda: [jira.search("a"), jira.get_issue("A-1")])
    assert text.count("JiraError HTTP 401 url: https://...\\n\\ttext: Log in first'") == 2
    assert KEY not in text + log


def test_raised_error_keeps_its_type_and_response():
    response = requests.Response()
    response.status_code = 404

    @short_request_errors("token")
    class Tool:
        token = KEY

        def fetch(self):
            raise requests.HTTPError(f"404 for url: https://a.example/?key={KEY}", response=response)

        def check(self):
            """Doc."""
            raise FileNotFoundError(2, "No such file", "a.png")

        def send(self):
            raise ValueError(f"Invalid header value b'Bearer {KEY}\\n'")

    assert Tool.check.__doc__ == "Doc."
    with pytest.raises(requests.HTTPError, match=r"^HTTPError: 404 Not Found$") as info:
        Tool().fetch()
    assert info.value.response is response
    with pytest.raises(FileNotFoundError) as info:
        Tool().check()
    assert info.value.args == (2, "No such file")
    with pytest.raises(ValueError, match="^Invalid header value: check the key for spaces and line breaks$"):
        Tool().send()


def test_hide():
    answer = {"error": [f"bad {KEY}", {"url": "/?key=a%2Fb"}], "code": 190}
    assert hide(answer, f"{KEY}\n", "a/b", None, " ") == {"error": ["bad ***", {"url": "/?key=***"}], "code": 190}


def from_urllib3(error, reason):
    return error(MaxRetryError(None, f"/?key={KEY}", reason))


class ClientResponseError(Exception):
    """Like the one of ``aiohttp``, which is not needed for the tests."""

    __module__ = "aiohttp.client_exceptions"
    status = 403


def with_status(error, status):
    response = requests.Response()
    response.status_code = status
    return error(KEY, response=response)


def at(error, url):
    error.request = httpx.Request("GET", url)
    return error


CERTIFICATE = ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate")
TUNNEL = OSError("Tunnel connection failed: 407 Proxy Authentication Required")
SCHEME = "the address must start with http:// or https://"
SETTINGS = "check the address, and the host in the settings"


@pytest.mark.parametrize("error,text", [
    (ValueError("limit must be positive"), "limit must be positive"),
    (KeyError("items"), "'items'"),
    (RuntimeError(f"cannot open 'https://a.example/{KEY}': 403"), "cannot open 'https://...': 403"),
    (RuntimeError(f"cannot open postgres://a:{KEY}@db/x"), "cannot open postgres://..."),
    (RuntimeError(f"enable it at https://console.cloud.google.com/billing or https://a.example/{KEY}"),
     "enable it at https://console.cloud.google.com/billing or https://..."),
    (ValueError(f"unknown url type: '{KEY}/x'"), "unknown url type: ..."),
    (ClientResponseError(KEY), "ClientResponseError: 403 Forbidden"),
    (urllib.error.HTTPError(f"https://a.example/{KEY}", 401, KEY, {}, None), "HTTPError: 401 Unauthorized"),
    (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), "URLError (Connection refused)"),
    (requests.JSONDecodeError("Expecting value", "", 0), "Expecting value: line 1 column 1 (char 0)"),
    (requests.ReadTimeout(KEY), "ReadTimeout"),
    (httpx.ConnectError(KEY), "ConnectError"),
    (at(httpx.ConnectError(KEY), f"http://localhost:8080/{KEY}?key={KEY}#{KEY}"), "ConnectError at localhost:8080"),
    (at(httpx.ConnectError(KEY), f"https://a:{KEY}@a.example/x"), "ConnectError"),
    (at(httpx.ConnectError(KEY), f"https://a/{KEY}@a.example/x"), "ConnectError"),
    (httpx.RemoteProtocolError(KEY), "RemoteProtocolError: the connection broke during the answer"),
    (http.client.IncompleteRead(KEY.encode()), "IncompleteRead"),
    (requests.ConnectionError(OSError(f"Invalid header value b'{KEY}'")),
     "ConnectionError (Invalid header value: check the key for spaces and line breaks)"),
    (RuntimeError(f"failed: Illegal header value b'{KEY}\\n'"),
     "failed: Illegal header value: check the key for spaces and line breaks"),
    (RuntimeError(f"no line break in header value: 'Bearer {KEY}\\n'"),
     "no line break in header value: check the key for spaces and line breaks"),
    (RuntimeError(f"x\n\tresponse headers = {{'Set-Cookie': '{KEY}'}}\n\tresponse text = b"), "x"),
    (RuntimeError("see https://platform.openai.com/account/api-keys."),
     "see https://platform.openai.com/account/api-keys."),
    (type("Refused", (requests.ConnectionError,), {"__module__": "sdk"})(KEY), "Refused"),
    (with_status(requests.HTTPError, 599), "HTTPError: 599"),
    (with_status(requests.TooManyRedirects, 302), "TooManyRedirects: 302 Found"),
    (from_urllib3(requests.ConnectionError, NewConnectionError(None, KEY)), "ConnectionError (NewConnectionError)"),
    (from_urllib3(requests.exceptions.SSLError, u3.SSLError(CERTIFICATE)),
     "SSLError: no secure connection (certificate verify failed: self-signed certificate)"),
    (from_urllib3(requests.exceptions.ProxyError, u3.ProxyError(KEY, TUNNEL)),
     f"ProxyError: no connection through the proxy ({TUNNEL})"),
    (from_urllib3(requests.exceptions.SSLError, u3.SSLError(KEY)), "SSLError: no secure connection"),
    (requests.exceptions.ChunkedEncodingError(u3.ProtocolError(KEY)),
     "ChunkedEncodingError: the connection broke during the answer (ProtocolError)"),
    (requests.exceptions.InvalidHeader(KEY), "InvalidHeader: check the key for spaces and line breaks"),
    (httpx.LocalProtocolError(KEY), "LocalProtocolError: check the key for spaces and line breaks"),
    (requests.exceptions.MissingSchema(KEY), f"MissingSchema: {SCHEME}"),
    (requests.exceptions.InvalidSchema(KEY), f"InvalidSchema: {SCHEME}"),
    (httpx.UnsupportedProtocol(KEY), f"UnsupportedProtocol: {SCHEME}"),
    (requests.exceptions.InvalidURL(KEY), f"InvalidURL: {SETTINGS}"),
    (requests.exceptions.InvalidProxyURL(KEY), f"InvalidProxyURL: {SETTINGS}"),
    (u3.LocationParseError(KEY), f"LocationParseError: {SETTINGS}"),
])
def test_error_text(error, text):
    assert error_text(error) == text


# Tools that send requests through the library of a service.
WITH_LIBRARY = {f"{name}_tool.py" for name in (
    "apify", "composio", "e2b", "exa", "fal", "firecrawl", "github", "google_maps", "higgsfield", "jira_watch",
    "pinecone", "qdrant", "replicate", "slack", "supabase", "tavily", "todoist", "twilio", "upstash", "weaviate", "x",
    "youdotcom", "zep",
)}
SENDS_REQUESTS = re.compile(r"^\s*(import|from) (requests|httpx|aiohttp|urllib\.request|urllib\.error)\b", re.M)
KEEPS_LINKS = "get_transcript"  # YouTube: the text links to the video and to help


def raw_uses(source):
    """Lines of ``except ... as e`` branches that use ``e`` as text without the helper."""
    tree = ast.parse(source)
    skipped = {node for function in ast.walk(tree) if getattr(function, "name", "") == KEEPS_LINKS
               for node in ast.walk(function)}
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or not handler.name or handler in skipped:
            continue
        for node in ast.walk(handler):
            if isinstance(node, ast.Name) and node.id == handler.name and isinstance(node.ctx, ast.Load):
                parent = parents[node]
                function = getattr(parent, "func", None)
                called = getattr(function, "id", getattr(function, "attr", ""))
                answer = isinstance(parent, ast.Attribute) and parent.attr == "response"
                cause = isinstance(parent, ast.Raise) and parent.cause is node
                if called not in {"error_text", "isinstance", "_http_error"} and not answer and not cause:
                    yield node.lineno


@pytest.mark.parametrize("line, found", [
    ("log(f'x {e}')", [4]), ("log('%s', e)", [4]), ("x = str(e)", [4]), ("x = e.request.url", [4]), ("x = e.args", [4]),
    ("x = error_text(e), e.response.status_code", []),
])
def test_raw_uses(line, found):
    assert list(raw_uses(f"try:\n    pass\nexcept Exception as e:\n    {line}\n")) == found


def test_list_of_libraries_has_only_real_files():
    assert WITH_LIBRARY <= {path.name for path in PACKAGE.rglob("*.py")}


def test_every_tool_that_sends_requests_uses_the_helper():
    found, checked = [], 0
    for path in sorted(PACKAGE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if path.name in WITH_LIBRARY or SENDS_REQUESTS.search(source):
            checked += 1
            found += [f"{path.relative_to(PACKAGE)}:{line}" for line in raw_uses(source)]
    assert checked > 60
    assert found == [], "use error_text from praisonai_tools/tools/_http.py"
