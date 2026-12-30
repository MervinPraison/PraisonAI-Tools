"""Baidu Search Tool for PraisonAI Agents.

Search using Baidu.

Usage:
    from praisonai_tools import BaiduSearchTool
    
    baidu = BaiduSearchTool()
    results = baidu.search("AI news")
"""

import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._http import error_text, http_error
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class BaiduSearchTool(BaseTool):
    """Tool for Baidu search."""
    
    name = "baidu_search"
    description = "Search using Baidu."
    approval_actions = {"search": None}
    
    def run(
        self,
        action: Literal["search"] = "search",
        query: Optional[str] = None,
        num: int = 10,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one BaiduSearch action.

        Args:
            action: What to do.
            query: Search text
            num: Most results
        """
        if action == "search":
            return self.search(query=query, num=num)
        return {"error": f"Unknown action: {action}"}
    
    def search(self, query: str, num: int = 10) -> List[Dict[str, Any]]:
        """Search Baidu."""
        if not query:
            return [{"error": "query is required"}]
        
        try:
            import requests
            from bs4 import BeautifulSoup
        except ImportError:
            return [{"error": "requests and beautifulsoup4 required"}]
        
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            params = {"wd": query, "rn": num}
            resp = requests.get("https://www.baidu.com/s", headers=headers, params=params, timeout=10)
            failed = http_error(resp, "Baidu")
            if failed:
                return [failed]
            soup = BeautifulSoup(resp.text, "html.parser")
            
            results = []
            for item in soup.select(".result")[:num]:
                title_el = item.select_one("h3 a")
                if title_el:
                    results.append({
                        "title": title_el.get_text(strip=True),
                        "url": title_el.get("href", ""),
                        "snippet": item.select_one(".c-abstract").get_text(strip=True) if item.select_one(".c-abstract") else "",
                    })
            return results
        except Exception as e:
            logger.error(f"Baidu search error: {error_text(e)}")
            return [{"error": error_text(e)}]


def baidu_search(query: str, num: int = 10) -> List[Dict[str, Any]]:
    """Search with Baidu."""
    return BaiduSearchTool().search(query=query, num=num)
