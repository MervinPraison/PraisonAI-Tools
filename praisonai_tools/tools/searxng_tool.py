"""SearxNG Tool for PraisonAI Agents.

Privacy-respecting metasearch using SearxNG.

Usage:
    from praisonai_tools import SearxNGTool
    
    searx = SearxNGTool()
    results = searx.search("AI news")

Environment Variables:
    SEARXNG_URL: SearxNG instance URL
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._http import error_text, http_error

logger = logging.getLogger(__name__)


class SearxNGTool(BaseTool):
    """Tool for SearxNG metasearch."""
    
    name = "searxng"
    description = "Privacy-respecting metasearch using SearxNG."
    approval_actions = {"search": None}
    
    def __init__(self, url: Optional[str] = None):
        self.url = url or os.getenv("SEARXNG_URL", "https://searx.be")
        super().__init__()
    
    def run(
        self,
        action: Literal["search"] = "search",
        query: Optional[str] = None,
        categories: Optional[str] = None,
        num: Optional[int] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one SearxNG action.

        Args:
            action: What to do.
            query: Search text
            categories: Categories, separated by commas (default general)
            num: Most results (default 10)
        """
        if action == "search":
            return self.search(query=query, **given(categories=categories, num=num), **kwargs)
        return {"error": f"Unknown action: {action}"}
    
    def search(self, query: str, categories: str = "general", num: int = 10) -> List[Dict[str, Any]]:
        """Search SearxNG."""
        if not query:
            return [{"error": "query is required"}]
        
        try:
            import requests
        except ImportError:
            return [{"error": "requests not installed"}]
        
        try:
            params = {"q": query, "format": "json", "categories": categories}
            resp = requests.get(f"{self.url}/search", params=params, timeout=10)
            failed = http_error(resp, "SearxNG")
            if failed:
                return [failed]
            data = resp.json()
            
            results = []
            for item in data.get("results", [])[:num]:
                results.append({
                    "title": item.get("title"),
                    "url": item.get("url"),
                    "content": item.get("content"),
                    "engine": item.get("engine"),
                })
            return results
        except Exception as e:
            logger.error(f"SearxNG search error: {error_text(e)}")
            return [{"error": error_text(e)}]


def searxng_search(query: str, num: int = 10) -> List[Dict[str, Any]]:
    """Search with SearxNG."""
    return SearxNGTool().search(query=query, num=num)
