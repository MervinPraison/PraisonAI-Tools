"""Optional web search through WebRouter."""

import logging
from typing import Any, Dict, Optional

from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

MAX_RESULTS_LIMIT = 20


class WebRouterTool(BaseTool):
    """Search the web through selected WebRouter backends."""

    name = "webrouter"
    description = "Search the web for relevant links and excerpts using WebRouter."

    def __init__(self, provider: str = "auto",
                 provider_config: Optional[Dict[str, Dict[str, Any]]] = None):
        self.provider = provider
        self._provider_config = provider_config or {}
        super().__init__()

    def run(self, query: str, max_results: int = 5) -> Dict[str, Any]:
        """Search the web with a bounded result count."""
        return self.search(query=query, max_results=max_results)

    def search(self, query: Optional[str], max_results: int = 5) -> Dict[str, Any]:
        """Search the web; return a query and results with title, url and content."""
        if not isinstance(query, str) or not query.strip():
            return {"error": "query is required"}
        try:
            max_results = max(1, min(int(max_results), MAX_RESULTS_LIMIT))
        except (TypeError, ValueError):
            return {"error": "max_results must be an integer"}
        try:
            from web_router import WebRouter
        except ImportError:
            return {"error": "WebRouter requires Python 3.11 or later. On Python 3.11+, install with: pip install 'praisonai-tools[webrouter]'"}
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

def webrouter_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Search the web using WebRouter's automatic backend selection."""
    return WebRouterTool().search(query=query, max_results=max_results)
