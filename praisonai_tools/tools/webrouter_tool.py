"""Web search and page extraction through WebRouter (pip install webrouter==0.17.0)."""

import ipaddress
import logging
import re
import socket
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

MAX_RESULTS_LIMIT = 20
_NUMERIC_HOST = re.compile(r"^[0-9a-fx.]+$", re.IGNORECASE)
_NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")


def _is_local_host(hostname: str) -> bool:
    """Return True for localhost names and non-public IP literals (no DNS lookup)."""
    host = hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not _NUMERIC_HOST.match(host):
            return False
        try:  # shorthand IPv4 forms such as 127.1 or 0x7f000001
            address = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return False
    if address.version == 6:
        embedded = address.ipv4_mapped or address.sixtofour
        if embedded is None and (address in _NAT64_PREFIX or address in _IPV4_COMPATIBLE):
            embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if embedded is not None:
            address = embedded
    return not address.is_global


class WebRouterTool(BaseTool):
    """Search and extract with automatic backend fallback, including keyless backends."""

    name = "webrouter"
    description = (
        "Search the web or extract a page using WebRouter. For search, provide query and "
        "max_results; url is ignored. For extract, provide url; query and max_results are ignored."
    )

    def __init__(self, provider: str = "auto", extract_provider: str = "auto",
                 provider_config: Optional[Dict[str, Dict[str, Any]]] = None):
        self.provider = provider
        self.extract_provider = extract_provider
        self._provider_config = provider_config or {}
        super().__init__()

    def run(self, action: str = "search", query: Optional[str] = None,
            url: Optional[str] = None, max_results: int = 5) -> Dict[str, Any]:
        """Run search with query/max_results, or extract with url; ignore other inputs."""
        if action == "search":
            return self.search(query=query, max_results=max_results)
        if action == "extract":
            return self.extract(url=url)
        return {"error": f"Unknown action: {action}"}

    def search(self, query: Optional[str], max_results: int = 5) -> Dict[str, Any]:
        """Search the web; return a query and results with title, url and content."""
        if not query:
            return {"error": "query is required"}
        try:
            max_results = max(1, min(int(max_results), MAX_RESULTS_LIMIT))
        except (TypeError, ValueError):
            return {"error": "max_results must be an integer"}
        try:
            from web_router import WebRouter
        except ImportError:
            return {"error": "WebRouter requires Python 3.11 or later. On Python 3.11+, install with: pip install 'webrouter==0.17.0'"}
        try:
            with WebRouter(use_environment=False, provider_config=self._provider_config) as router:
                response = router.search(query, provider=self.provider, max_results=max_results)
            return {"query": query, "results": [
                {"title": r.title, "url": r.url, "content": r.content}
                for r in response.results
            ]}
        except Exception as exc:
            logger.error("WebRouter search failed (%s)", type(exc).__name__)
            return {"error": "WebRouter search failed; check provider configuration"}

    def extract(self, url: Optional[str]) -> Dict[str, Any]:
        """Extract a web page; return documents with url and content."""
        if not url:
            return {"error": "url is required"}
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme in ("http", "https") and bool(parsed.hostname)
        except ValueError:
            valid_url = False
        if not valid_url:
            return {"error": "url must be an HTTP or HTTPS URL with a hostname"}
        if _is_local_host(parsed.hostname):
            return {"error": "url must not point to localhost or a private, loopback or link-local address"}
        try:
            from web_router import WebRouter
        except ImportError:
            return {"error": "WebRouter requires Python 3.11 or later. On Python 3.11+, install with: pip install 'webrouter==0.17.0'"}
        try:
            with WebRouter(use_environment=False, provider_config=self._provider_config) as router:
                response = router.extract(url, provider=self.extract_provider)
            return {"documents": [
                {"url": d.url, "content": d.content} for d in response.documents
            ]}
        except Exception as exc:
            logger.error("WebRouter extract failed (%s)", type(exc).__name__)
            return {"error": "WebRouter extract failed; check provider configuration"}


def webrouter_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Search the web using WebRouter's automatic backend selection."""
    return WebRouterTool().search(query=query, max_results=max_results)


def webrouter_extract(url: str) -> Dict[str, Any]:
    """Extract a web page using WebRouter's automatic backend selection."""
    return WebRouterTool().extract(url=url)
