"""Shared by the tools that call a web service with ``requests``."""

from typing import Any, Dict, Optional

# Where services put the reason for a refusal, most telling first.
_REASON_KEYS = (
    "message", "msg", "reason", "error_description", "error", "errors", "errorMessages",
    "detail", "details", "information", "title", "err", "meta",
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


def http_error(response: Any, service: str) -> Optional[Dict[str, Any]]:
    """The error to return when ``service`` refused a request, or None when it accepted it.

    The text is made from the status and the body only. The request, its URL and its
    headers can hold a key and must stay out of it.
    """
    status = response.status_code
    if status < 400:
        return None
    try:
        reason = _reason(response.json())[:_MAX_REASON]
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
