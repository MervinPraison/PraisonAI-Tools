"""Giphy Tool for PraisonAI Agents.

Search and get GIFs from Giphy.

Usage:
    from praisonai_tools import GiphyTool
    
    giphy = GiphyTool()
    gifs = giphy.search("funny cat")

Environment Variables:
    GIPHY_API_KEY: Giphy API key
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._http import error_text, http_error

logger = logging.getLogger(__name__)


class GiphyTool(BaseTool):
    """Tool for Giphy GIF search."""
    
    name = "giphy"
    description = "Search and get GIFs from Giphy."
    approval_actions = {"search": None, "trending": None, "random": None}
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GIPHY_API_KEY")
        super().__init__()
    
    def run(
        self,
        action: Literal["search", "trending", "random"] = "search",
        query: Optional[str] = None,
        limit: Optional[int] = None,
        tag: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Giphy action.

        Args:
            action: What to do.
            query: Search text (search)
            limit: Most GIFs to return (search, trending; default 10)
            tag: Topic of the GIF (random)
        """
        if action == "search":
            return self.search(query=query, **given(limit=limit), **kwargs)
        elif action == "trending":
            return self.trending(**given(limit=limit), **kwargs)
        elif action == "random":
            return self.random(tag=tag)
        return {"error": f"Unknown action: {action}"}
    
    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Search GIFs."""
        if not query:
            return [{"error": "query is required"}]
        if not self.api_key:
            return [{"error": "GIPHY_API_KEY required"}]
        
        try:
            import requests
        except ImportError:
            return [{"error": "requests not installed"}]
        
        try:
            params = {"api_key": self.api_key, "q": query, "limit": limit}
            resp = requests.get("https://api.giphy.com/v1/gifs/search", params=params, timeout=10)
            failed = http_error(resp, "Giphy", self.api_key)
            if failed:
                return [failed]
            data = resp.json()
            
            gifs = []
            for g in data.get("data", []):
                gifs.append({
                    "id": g.get("id"),
                    "title": g.get("title"),
                    "url": g.get("url"),
                    "gif_url": g.get("images", {}).get("original", {}).get("url"),
                })
            return gifs
        except Exception as e:
            logger.error(f"Giphy search error: {error_text(e)}")
            return [{"error": error_text(e)}]
    
    def trending(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get trending GIFs."""
        if not self.api_key:
            return [{"error": "GIPHY_API_KEY required"}]
        
        try:
            import requests
        except ImportError:
            return [{"error": "requests not installed"}]
        
        try:
            params = {"api_key": self.api_key, "limit": limit}
            resp = requests.get("https://api.giphy.com/v1/gifs/trending", params=params, timeout=10)
            failed = http_error(resp, "Giphy", self.api_key)
            if failed:
                return [failed]
            data = resp.json()
            
            gifs = []
            for g in data.get("data", []):
                gifs.append({
                    "id": g.get("id"),
                    "title": g.get("title"),
                    "url": g.get("url"),
                    "gif_url": g.get("images", {}).get("original", {}).get("url"),
                })
            return gifs
        except Exception as e:
            logger.error(f"Giphy trending error: {error_text(e)}")
            return [{"error": error_text(e)}]
    
    def random(self, tag: str = None) -> Dict[str, Any]:
        """Get random GIF."""
        if not self.api_key:
            return {"error": "GIPHY_API_KEY required"}
        
        try:
            import requests
        except ImportError:
            return {"error": "requests not installed"}
        
        try:
            params = {"api_key": self.api_key}
            if tag:
                params["tag"] = tag
            resp = requests.get("https://api.giphy.com/v1/gifs/random", params=params, timeout=10)
            failed = http_error(resp, "Giphy", self.api_key)
            if failed:
                return failed
            data = resp.json().get("data", {})
            
            return {
                "id": data.get("id"),
                "title": data.get("title"),
                "url": data.get("url"),
                "gif_url": data.get("images", {}).get("original", {}).get("url"),
            }
        except Exception as e:
            logger.error(f"Giphy random error: {error_text(e)}")
            return {"error": error_text(e)}


def giphy_search(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Search Giphy."""
    return GiphyTool().search(query=query, limit=limit)
