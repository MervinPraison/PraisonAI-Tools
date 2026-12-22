"""TinyFish Search and Fetch Tool for PraisonAI Agents.

Web search and page fetching with TinyFish, using only the Python standard
library (``urllib``), so no extra install is needed.

Usage:
    from praisonai_tools import TinyFishTool

    tinyfish = TinyFishTool()
    results = tinyfish.search("latest Python release")
    pages = tinyfish.fetch(["https://docs.python.org/3/whatsnew/"])

Environment Variables:
    TINYFISH_API_KEY: Required. Create a key at https://agent.tinyfish.ai/api-keys
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler

from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

TINYFISH_SEARCH_URL = "https://api.search.tinyfish.ai"
TINYFISH_FETCH_URL = "https://api.fetch.tinyfish.ai"
TINYFISH_CLIENT_NAME = "praisonai"
TINYFISH_SEARCH_TIMEOUT_SECONDS = 60
TINYFISH_FETCH_TIMEOUT_SECONDS = 150
TINYFISH_MAX_RESPONSE_BYTES = 20_000_000
TINYFISH_MAX_SEARCH_RESULTS = 10
TINYFISH_MAX_FETCH_URLS = 10
TINYFISH_FETCH_FORMATS = ("markdown", "html", "json")
# A comma separates URLs only when another http(s) URL follows it.
_URL_SEPARATOR = re.compile(r"\s*\n\s*|,\s*(?=https?://)", re.IGNORECASE)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class _NoRedirect(HTTPRedirectHandler):
    """Refuse redirects, so ``X-API-Key`` is never resent to another host."""

    def redirect_request(self, *args, **kwargs):
        """Return ``None`` so urllib does not issue a follow-up request."""
        return None


def _domains(value: Union[str, List[str], None]) -> str:
    """Normalize a domain list into the comma-separated form the API takes."""
    if not value:
        return ""
    parts = value.split(",") if isinstance(value, str) else value
    return ",".join(str(part).strip() for part in parts if str(part).strip())


def _error_detail(raw: bytes) -> str:
    """Pull the message out of a TinyFish error body, if there is one."""
    try:
        body = json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", "replace").strip()[:300]
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or "")[:300]
        return str(error or body.get("message") or "")[:300]
    return ""


class TinyFishTool(BaseTool):
    """Tool for web search and page fetching with TinyFish."""

    name = "tinyfish"
    description = (
        "Search the web with TinyFish (action='search') or read up to 10 pages "
        "as clean markdown (action='fetch')."
    )

    def __init__(self, api_key: Optional[str] = None):
        """Create the tool, resolving the API key from the argument or env.

        Args:
            api_key: TinyFish API key. Falls back to ``TINYFISH_API_KEY``.
        """
        self.api_key = (api_key or os.getenv("TINYFISH_API_KEY") or "").strip()
        super().__init__()

    def run(
        self,
        action: str = "search",
        query: Optional[str] = None,
        urls: Optional[Union[str, List[str]]] = None,
        max_results: int = 5,
        include_domains: Optional[Union[str, List[str]]] = None,
        exclude_domains: Optional[Union[str, List[str]]] = None,
        location: Optional[str] = None,
        language: Optional[str] = None,
        format: str = "markdown",
    ) -> List[Dict[str, Any]]:
        """Dispatch a TinyFish action: ``search`` or ``fetch``.

        Args:
            action: ``search`` (needs ``query``) or ``fetch`` (needs ``urls``).
            query: Search query string.
            urls: Up to 10 http(s) URLs to read, as a list or one per line.
            max_results: Maximum search results to return (up to 10).
            include_domains: Only return search results from these domains.
            exclude_domains: Leave out search results from these domains.
            location: Country code for localized search results, such as ``US``.
            language: Language code for search results, such as ``en``.
            format: Fetch output format: ``markdown``, ``html`` or ``json``.
        """
        action = str(action or "").strip().lower()
        if action == "search":
            return self.search(
                query=query,
                max_results=max_results,
                include_domains=include_domains,
                exclude_domains=exclude_domains,
                location=location,
                language=language,
            )
        if action == "fetch":
            return self.fetch(urls=urls, format=format)
        return [{"error": f"Unknown action: {action}"}]

    def _request(self, request, timeout: int) -> Union[Dict[str, Any], str]:
        """Send ``request`` and return the JSON object, or an error string."""
        from urllib.error import HTTPError, URLError
        from urllib.request import build_opener

        try:
            opener = build_opener(_NoRedirect)
            with opener.open(request, timeout=timeout) as response:
                raw = response.read(TINYFISH_MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            message = f"TinyFish API error ({exc.code})"
            try:
                detail = _error_detail(exc.read(4096) if exc.fp else b"")
            except Exception:
                detail = ""
            finally:
                exc.close()
            return f"{message}: {detail}" if detail else message
        except URLError as exc:
            return f"Could not reach TinyFish: {exc.reason}"
        except Exception as exc:
            # Only the type: some exceptions echo header values, including the key.
            return f"TinyFish request failed: {type(exc).__name__}"

        if len(raw) > TINYFISH_MAX_RESPONSE_BYTES:
            return "TinyFish returned an oversized response"
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            return f"TinyFish returned invalid JSON: {exc}"
        if not isinstance(payload, dict):
            return "TinyFish returned an invalid response shape"
        return payload

    def _key_error(self) -> Optional[str]:
        if not self.api_key:
            return "TINYFISH_API_KEY is not set; create a key at https://agent.tinyfish.ai/api-keys"
        if _CONTROL_CHARS.search(self.api_key):
            return "TINYFISH_API_KEY contains control characters; check the configured key"
        return None

    def _headers(self) -> Dict[str, str]:
        return {
            "Accept": "application/json",
            "User-Agent": "praisonai-tools",
            "X-API-Key": self.api_key,
            "X-TF-Client-Name": TINYFISH_CLIENT_NAME,
        }

    def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Union[str, List[str], None] = None,
        exclude_domains: Union[str, List[str], None] = None,
        location: Optional[str] = None,
        language: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search the web with TinyFish.

        Args:
            query: Search query string.
            max_results: Maximum results to return (capped at 10).
            include_domains: Only return results from these domains.
            exclude_domains: Leave out results from these domains.
            location: Country code for localized results, such as ``US``.
            language: Language code for results, such as ``en``.

        Returns:
            List of dicts with ``title``, ``url``, ``snippet``, ``site_name``,
            ``date`` and ``provider``, or a single-item list with an ``error`` key.
        """
        if not query:
            return [{"error": "query is required"}]
        key_error = self._key_error()
        if key_error:
            return [{"error": key_error}]
        try:
            result_limit = max(0, min(int(max_results), TINYFISH_MAX_SEARCH_RESULTS))
        except (TypeError, ValueError, OverflowError):
            return [{"error": "max_results must be an integer"}]
        if result_limit == 0:
            return []

        from urllib.request import Request

        params = {
            "query": query,
            "include_domains": _domains(include_domains),
            "exclude_domains": _domains(exclude_domains),
            "location": (location or "").strip(),
            "language": (language or "").strip(),
        }
        url = f"{TINYFISH_SEARCH_URL}?{urlencode({k: v for k, v in params.items() if v})}"
        payload = self._request(Request(url, headers=self._headers(), method="GET"), TINYFISH_SEARCH_TIMEOUT_SECONDS)
        if isinstance(payload, str):
            logger.error(f"TinyFish search error: {payload}")
            return [{"error": payload}]
        if not isinstance(payload.get("results"), list):
            return [{"error": "TinyFish returned an invalid response shape"}]

        results = []
        for item in payload["results"]:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str) or not item["url"]:
                continue
            results.append({
                "title": str(item.get("title") or ""),
                "url": item["url"],
                "snippet": str(item.get("snippet") or ""),
                "site_name": str(item.get("site_name") or ""),
                "date": item.get("date"),
                "provider": "tinyfish",
            })
            if len(results) >= result_limit:
                break
        return results

    def fetch(self, urls: Union[str, List[str], None], format: str = "markdown") -> List[Dict[str, Any]]:
        """Read up to 10 pages with TinyFish Fetch.

        Args:
            urls: A list of http(s) URLs, or a string with one URL per line
                (commas also separate URLs; commas inside a URL are kept).
            format: ``markdown`` (default), ``html`` or ``json``.

        Returns:
            One dict per URL: ``url``, ``title`` and ``text`` for a page that was
            read, or ``url`` and ``error`` for one that could not be. ``text`` is
            an object when ``format`` is ``json``.
        """
        if isinstance(urls, str):
            urls = _URL_SEPARATOR.split(urls)
        cleaned = list(dict.fromkeys(str(u).strip() for u in urls or [] if str(u).strip()))
        if not cleaned:
            return [{"error": "urls is required"}]
        if len(cleaned) > TINYFISH_MAX_FETCH_URLS:
            return [{"error": f"TinyFish Fetch reads at most {TINYFISH_MAX_FETCH_URLS} URLs per request"}]
        for url in cleaned:
            try:
                parts = urlsplit(url)
                valid = parts.scheme in ("http", "https") and bool(parts.hostname)
            except ValueError:
                valid = False
            if not valid:
                return [{"error": f"not an http(s) URL: {url}"}]
        if format not in TINYFISH_FETCH_FORMATS:
            return [{"error": f"format must be one of {', '.join(TINYFISH_FETCH_FORMATS)}"}]
        key_error = self._key_error()
        if key_error:
            return [{"error": key_error}]

        from urllib.request import Request

        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps({"urls": cleaned, "format": format}).encode("utf-8")
        payload = self._request(
            Request(TINYFISH_FETCH_URL, data=body, headers=headers, method="POST"),
            TINYFISH_FETCH_TIMEOUT_SECONDS,
        )
        if isinstance(payload, str):
            logger.error(f"TinyFish fetch error: {payload}")
            return [{"error": payload}]

        results = payload.get("results")
        errors = payload.get("errors") or []
        if not isinstance(results, list) or not isinstance(errors, list):
            return [{"error": "TinyFish returned an invalid response shape"}]

        pages = []
        for item in results:
            if isinstance(item, dict):
                pages.append({
                    "url": item.get("url"),
                    "title": str(item.get("title") or ""),
                    "text": item.get("text") or "",
                    "provider": "tinyfish",
                })
        # A URL TinyFish could not read is listed in ``errors``; the others still return.
        for item in errors:
            if isinstance(item, dict):
                pages.append({"url": item.get("url"), "error": str(item.get("error") or ""), "provider": "tinyfish"})
        return pages


def tinyfish_search(query: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """Search the web with TinyFish (needs TINYFISH_API_KEY)."""
    return TinyFishTool().search(query=query, max_results=max_results)


def tinyfish_fetch(urls: Union[str, List[str]]) -> List[Dict[str, Any]]:
    """Read up to 10 web pages as markdown with TinyFish (needs TINYFISH_API_KEY)."""
    return TinyFishTool().fetch(urls=urls)
