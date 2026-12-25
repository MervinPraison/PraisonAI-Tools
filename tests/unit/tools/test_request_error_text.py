"""A failed request gives a short error text: type and status or cause. No network is used."""

import logging
import ssl
from unittest.mock import Mock

import httpx
import pytest
import requests
from urllib3 import exceptions as u3
from urllib3.exceptions import MaxRetryError, NewConnectionError

import praisonai_tools as tools
from praisonai_tools.tools._http import error_text, hide, short_request_errors

KEY = "k3yvalue-0123456789"
LOGGERS = ("httpx", "httpcore.http11", "urllib3.connection", "urllib3.connectionpool", "urllib3.util.retry")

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
    assert "ConnectionError (Connection refused)" in text + log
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
    (httpx_error, "Connection error: ConnectError (Connection refused)", "ConnectError (Connection refused)"),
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

    assert Tool.check.__doc__ == "Doc."
    with pytest.raises(requests.HTTPError, match=r"^HTTPError: 404 Not Found$") as info:
        Tool().fetch()
    assert info.value.response is response
    with pytest.raises(FileNotFoundError) as info:
        Tool().check()
    assert info.value.args == (2, "No such file")


def test_hide():
    answer = {"error": [f"bad {KEY}", {"url": "/?key=a%2Fb"}], "code": 190}
    assert hide(answer, f"{KEY}\n", "a/b", None, " ") == {"error": ["bad ***", {"url": "/?key=***"}], "code": 190}


def from_urllib3(error, reason):
    return error(MaxRetryError(None, f"/?key={KEY}", reason))


def with_status(error, status):
    response = requests.Response()
    response.status_code = status
    return error(KEY, response=response)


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
    (requests.JSONDecodeError("Expecting value", "", 0), "Expecting value: line 1 column 1 (char 0)"),
    (requests.ReadTimeout(KEY), "ReadTimeout"),
    (httpx.ConnectError(KEY), "ConnectError"),
    (type("Refused", (requests.ConnectionError,), {"__module__": "sdk"})(KEY), "Refused"),
    (with_status(requests.HTTPError, 599), "HTTPError: 599"),
    (with_status(requests.TooManyRedirects, 302), "TooManyRedirects"),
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
