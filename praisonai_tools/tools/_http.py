"""Shared by the tools that call a web service."""

import functools
import inspect
import logging
import re
from http.client import responses
from typing import Any, Dict, Optional
from urllib.parse import quote, urlsplit

# Where services put the reason for a refusal, most telling first.
_REASON_KEYS = (
    "message", "msg", "reason", "error_description", "error", "errors", "errorMessages",
    "information", "detail", "details", "title", "err", "meta",
)
_MAX_REASON = 300


def _reason(value: Any, depth: int = 0) -> str:
    """The readable reason inside the body of a refused request, or an empty text."""
    if isinstance(value, str):
        return " ".join(value.split())
    if depth > 4:
        return ""
    if isinstance(value, list):
        return "; ".join(filter(None, (_reason(item, depth + 1) for item in value[:3])))
    if isinstance(value, dict):
        for key in _REASON_KEYS:
            text = _reason(value.get(key), depth + 1)
            if text:
                return text
        if depth:  # {"errors": {"email": ["is invalid"]}} or {"error": {"code": "KEY_INVALID"}}
            pairs = ((key, _reason(item, depth + 1)) for key, item in list(value.items())[:3])
            return "; ".join(f"{key}: {text}" for key, text in pairs if text)
    return ""


def http_error(response: Any, service: str, *keys: Optional[str]) -> Optional[Dict[str, Any]]:
    """The error to return when ``service`` refused a request, or None when it accepted it.

    The text is made from the status and the body only. The request, its URL and its
    headers can hold a key and must stay out of it. The body shows ``***`` for each of the ``keys``.
    """
    status = response.status_code
    if status < 400:
        return None
    try:
        reason = hide(_reason(response.json()), *keys)[:_MAX_REASON]
    except ValueError:  # an HTML error page, or no body
        reason = ""
    error: Dict[str, Any] = {
        "error": f"{service} request failed (HTTP {status})" + (f": {reason}" if reason else ""),
        "status_code": status,
    }
    retry_after = response.headers.get("Retry-After") if status == 429 else None
    if retry_after:
        error["retry_after"] = retry_after
    return error


_LIBRARIES = {"aiohttp", "http", "httpx", "httpx2", "requests", "urllib", "urllib3"}
_KEY_HINT = "check the key for spaces and line breaks"
_SCHEME_HINT = "the address must start with http:// or https://"
_URL_HINT = "check the address, and the host in the settings"
_BROKEN_HINT = "the connection broke during the answer"
_HINTS = {
    "ChunkedEncodingError": _BROKEN_HINT,
    "InvalidHeader": _KEY_HINT,
    "InvalidProxyURL": _URL_HINT,
    "InvalidSchema": _SCHEME_HINT,
    "InvalidURL": _URL_HINT,
    "LocalProtocolError": _KEY_HINT,
    "LocationParseError": _URL_HINT,
    "MissingSchema": _SCHEME_HINT,
    "ProxyError": "no connection through the proxy",
    "RemoteProtocolError": _BROKEN_HINT,
    "SSLError": "no secure connection",
    "UnsupportedProtocol": _SCHEME_HINT,
}
# Help pages of Google and OpenAI stay readable: they say how to enable an API or get a key.
_ADDRESS = re.compile(
    r"""(?i)(\b[a-z][a-z0-9+.-]{0,20}://(?!(?:(?:console\.cloud|developers)\.google|platform\.openai)\.com/)|with url: )"""
    r"""\S*[^\s'"<>),.:;\]}]"""
)
# Shorter forms for the messages of ``http``, ``urllib`` and the SDKs.
_SHORTER = (
    (_ADDRESS, r"\1..."),
    (re.compile(r"(?is)\b((?:invalid|illegal|in) header value)\b.*"), rf"\1: {_KEY_HINT}"),
    (re.compile(r"(?is)\b(unknown url type: ).*"), r"\1..."),
    (re.compile(r"(?is)\s{0,9}\b(?:request|response) headers = .*"), ""),
)


def _is_request_error(exc: BaseException) -> bool:
    libraries = {base.__module__.split(".")[0] for base in type(exc).__mro__}
    return bool(libraries & _LIBRARIES) and not hasattr(exc, "doc")  # ``doc``: the answer is not JSON


def _shorter(text: str) -> str:
    """``text`` with ``...`` for an address, and without the headers of the request."""
    for pattern, short in _SHORTER:
        text = pattern.sub(short, text)
    return text


def _host(exc: BaseException) -> str:
    """Where a request went, such as `` at localhost:8080``, or an empty text."""
    try:
        url = str(exc.request.url)
        host = "" if "@" in url else urlsplit(url).netloc  # with a login in the address, no part of it is shown
    except (AttributeError, RuntimeError, ValueError):  # no request, or not an address
        return ""
    return f" at {host}" if host else ""


def _cause_text(exc: BaseException) -> str:
    """What a request error started from, such as `` (Connection refused)``, or an empty text."""
    cause = exc
    for _ in range(10):  # requests and urllib3 keep the cause in ``args`` or ``reason``
        inner = (cause.__cause__, getattr(cause, "reason", None), *cause.args)
        found = next((item for item in inner if isinstance(item, BaseException)), None)
        if found is None:
            break
        cause = found
    if isinstance(cause, OSError) and not _is_request_error(cause):
        text = _shorter(cause.strerror or str(cause))
        if text:
            return f" ({text})"
    return "" if type(cause).__name__ == type(exc).__name__ else f" ({type(cause).__name__})"


def error_text(exc: BaseException) -> str:
    """The text to return and to log when a request raised ``exc``.

    An error of a request library gives its type and status or cause, such as ``HTTPError: 401 Unauthorized``
    or ``ConnectionError at localhost:8080 (Connection refused)``. Any other error keeps its message, with ``...``
    for an address and without the headers of the request.
    """
    if not _is_request_error(exc):
        return _shorter(str(exc))
    name = type(exc).__name__
    status = getattr(getattr(exc, "response", None), "status_code", None) or getattr(exc, "status", None)
    if isinstance(status, int) and status >= 300:
        return f"{name}: {status} {responses.get(status, '')}".rstrip()
    return name + _host(exc) + (f": {_HINTS[name]}" if name in _HINTS else "") + _cause_text(exc)


def hide(value: Any, *keys: Optional[str]) -> Any:
    """``value`` with ``***`` for each of the ``keys``, also inside dicts and lists."""
    if isinstance(value, dict):
        return {name: hide(item, *keys) for name, item in value.items()}
    if isinstance(value, list):
        return [hide(item, *keys) for item in value]
    if isinstance(value, str):
        for key in filter(None, ((key or "").strip() for key in keys)):
            value = value.replace(key, "***").replace(quote(key, safe=""), "***")
    return value


def short_request_errors(key: str):
    """Class decorator: a public method raises the same error with ``error_text`` as its message.

    Its result shows ``***`` for the value of the attribute ``key``. For plain methods that use ``requests``.
    """
    def wrap(method):
        @functools.wraps(method)
        def call(self, *args, **kwargs):
            try:
                return hide(method(self, *args, **kwargs), getattr(self, key))
            except Exception as exc:
                text = error_text(exc)
                if getattr(exc, "_short", False) or (not _is_request_error(exc) and text == str(exc)):
                    raise  # already short from a method that this one calls, or nothing to shorten
                exc.args, exc._short = (text,), True
                raise exc from None
        # Without __wrapped__ an agent finds the tool, and its approval_actions, through the bound method.
        call.__signature__ = inspect.signature(method)
        del call.__wrapped__
        return call

    def decorate(cls):
        for name, method in list(vars(cls).items()):
            if inspect.isfunction(method) and not name.startswith("_") and name != "run":  # ``run`` calls the others
                setattr(cls, name, wrap(method))
        return cls
    return decorate


def fetch_public(url: str, **kwargs: Any) -> Any:
    """The ``httpx.Response`` of a public web address, for tools that read any address they are given.

    Local and private addresses raise a ``ValueError``, also behind a redirect. ``ALLOW_LOCAL_CRAWL=true``
    allows them for local development. Takes ``method``, ``headers``, ``json`` and ``timeout``.
    """
    try:
        from praisonaiagents.tools.url_safety import safe_fetch
    except ImportError:
        raise ImportError("This tool needs praisonaiagents 1.8 or newer: pip install -U praisonaiagents") from None
    return safe_fetch(url, **kwargs)


_KEYS = re.compile(
    r"""(?i)([?&][\w-]*(?:key|token|secret|password|appid|signature)=)["']?[^&\s"']+"""
    r"""|(/bot(?=["']?[^/\s"']*(?::|%3A))|/webhooks/\d+/)["']?[^/?\s"']+"""
    r"""|(header value:? )(?s:.+)"""
)


def _mask_keys(record: logging.LogRecord) -> bool:
    """Log filter: ``***`` for the keys in the addresses and headers that the request libraries log."""
    message = record.getMessage()
    masked = _KEYS.sub(r"\1\2\3***", message)
    if masked != message:
        record.msg, record.args = masked, ()
    return True


for _name in ("httpx", "httpx2", "httpcore.http11", "httpcore2.http11", "urllib3.connection", "urllib3.connectionpool",
              "urllib3.util.retry", "slack_sdk.web.base_client"):
    logging.getLogger(_name).addFilter(_mask_keys)
