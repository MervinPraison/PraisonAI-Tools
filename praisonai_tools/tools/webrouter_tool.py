"""Web search and page extraction through WebRouter (pip install webrouter>=0.17)."""

import logging
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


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
            from web_router import WebRouter
        except ImportError:
            return {"error": "WebRouter requires Python 3.11 or later. On Python 3.11+, install with: pip install 'webrouter>=0.17'"}
        try:
            with WebRouter(use_environment=False, provider_config=self._provider_config) as router:
                response = router.search(query, provider=self.provider, max_results=max_results)
            return {"query": query, "results": [
                {"title": r.title, "url": r.url, "content": r.content}
                for r in response.results
            ]}
        except Exception:
            logger.error("WebRouter search failed")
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
        try:
            from web_router import WebRouter
        except ImportError:
            return {"error": "WebRouter requires Python 3.11 or later. On Python 3.11+, install with: pip install 'webrouter>=0.17'"}
        try:
            with WebRouter(use_environment=False, provider_config=self._provider_config) as router:
                response = router.extract(url, provider=self.extract_provider)
            return {"documents": [
                {"url": d.url, "content": d.content} for d in response.documents
            ]}
        except Exception:
            logger.error("WebRouter extract failed")
            return {"error": "WebRouter extract failed; check provider configuration"}


def webrouter_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Search the web using WebRouter's automatic backend selection."""
    return WebRouterTool().search(query=query, max_results=max_results)


def webrouter_extract(url: str) -> Dict[str, Any]:
    """Extract a web page using WebRouter's automatic backend selection."""
    return WebRouterTool().extract(url=url)
