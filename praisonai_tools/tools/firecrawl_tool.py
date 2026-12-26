"""Firecrawl Tool for PraisonAI Agents.

Web scraping and crawling using Firecrawl API.

Usage:
    from praisonai_tools import FirecrawlTool
    
    fc = FirecrawlTool()
    content = fc.scrape("https://example.com")

Environment Variables:
    FIRECRAWL_API_KEY: Firecrawl API key
"""

import os
import re
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class FirecrawlTool(BaseTool):
    """Tool for web scraping using Firecrawl."""
    
    name = "firecrawl"
    description = "Scrape, crawl, and search the web using Firecrawl."
    approval_actions = {"crawl": "high", "scrape": None, "search": None}
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("FIRECRAWL_API_KEY")
        self._client = None
        super().__init__()
    
    @property
    def client(self):
        if self._client is None:
            if not self.api_key:
                raise ValueError("FIRECRAWL_API_KEY is required")
            try:
                from firecrawl import Firecrawl
            except ImportError:
                raise ImportError(
                    "firecrawl-py>=4 not installed. Install with: pip install 'firecrawl-py>=4'"
                )
            self._client = Firecrawl(api_key=self.api_key)
        return self._client
    
    def run(
        self,
        action: Literal["scrape", "crawl", "search"] = "scrape",
        url: Optional[str] = None,
        formats: Optional[List[str]] = None,
        limit: Optional[int] = None,
        query: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Firecrawl action.

        Args:
            action: What to do.
            url: Page or site (scrape, crawl)
            formats: What to return: markdown (default), html, rawHtml, links, images or summary (scrape)
            limit: Most pages (crawl default 10) or results (search default 5)
            query: Search text (search)
        """
        action = action.lower().replace("-", "_")
        
        if action == "scrape":
            return self.scrape(url=url, **given(formats=formats), **kwargs)
        elif action == "crawl":
            return self.crawl(url=url, **given(limit=limit), **kwargs)
        elif action == "search":
            return self.search(query=query or url, **given(limit=limit))
        else:
            return {"error": f"Unknown action: {action}"}
    
    def scrape(self, url: str, formats: List[str] = None) -> Dict[str, Any]:
        """Scrape a single URL."""
        if not url:
            return {"error": "url is required"}
        
        if not self.api_key:
            return {"error": "FIRECRAWL_API_KEY not configured"}
        
        try:
            # firecrawl-py v2 (>=4): kwargs instead of a params dict; returns a
            # typed Document, not a dict.
            kwargs: Dict[str, Any] = {}
            if formats:
                kwargs["formats"] = formats

            result = self.client.scrape(url, **kwargs)

            # v2 returns a Document object; metadata is a typed DocumentMetadata.
            # Coerce to a plain dict to keep this tool's return shape stable.
            metadata = getattr(result, "metadata", None)
            if metadata is not None and hasattr(metadata, "model_dump"):
                metadata = metadata.model_dump(exclude_none=True)
            elif metadata is None:
                metadata = {}

            markdown = getattr(result, "markdown", None) or ""

            page = {
                "url": url,
                "markdown": markdown[:5000],
                "metadata": metadata,
            }
            # The other formats that were asked for, under the name that was given.
            for name in formats or []:
                if not isinstance(name, str) or name in page:
                    continue
                attribute = re.sub(r"([A-Z])", r"_\1", name).lower()  # rawHtml -> raw_html
                value = getattr(result, attribute, None)
                if hasattr(value, "model_dump"):
                    value = value.model_dump(exclude_none=True)
                if value is not None:
                    page[name] = value[:5000] if isinstance(value, str) else value
            return page
        except Exception as e:
            logger.error(f"Firecrawl scrape error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def crawl(self, url: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Crawl a website."""
        if not url:
            return [{"error": "url is required"}]
        
        if not self.api_key:
            return [{"error": "FIRECRAWL_API_KEY not configured"}]
        
        try:
            # `limit` may arrive as a string (e.g. "10") or None when invoked by
            # an LLM/agent; coerce to int so the SDK call and `data[:limit]` slice
            # below don't raise TypeError.
            try:
                limit = int(limit) if limit is not None else 10
            except (ValueError, TypeError):
                limit = 10

            # firecrawl-py v2 (>=4): kwargs instead of a params dict; returns a
            # typed CrawlJob whose `.data` is a list of Document objects.
            result = self.client.crawl(
                url,
                limit=limit,
                poll_interval=5,
            )

            data = getattr(result, "data", None) or []

            pages = []
            for page in data[:limit]:
                metadata = getattr(page, "metadata", None)
                pages.append({
                    "url": getattr(metadata, "source_url", None),
                    "title": getattr(metadata, "title", None),
                    "markdown": (getattr(page, "markdown", None) or "")[:2000],
                })
            return pages
        except Exception as e:
            logger.error(f"Firecrawl crawl error: {error_text(e)}")
            return [{"error": error_text(e)}]
    
    def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Search the web and return results."""
        if not query:
            return [{"error": "query is required"}]
        
        if not self.api_key:
            return [{"error": "FIRECRAWL_API_KEY not configured"}]
        
        try:
            # `limit` may arrive as a string or None from an LLM/agent; coerce to
            # int so the SDK call and `web[:limit]` slice below don't raise.
            try:
                limit = int(limit) if limit is not None else 5
            except (ValueError, TypeError):
                limit = 5

            # firecrawl-py v2 returns a typed SearchData object whose results are
            # grouped by source; read the web results and coerce to plain dicts.
            result = self.client.search(query, limit=limit)
            
            web = getattr(result, "web", None) or []
            results = []
            for item in web[:limit]:
                results.append({
                    "url": getattr(item, "url", None),
                    "title": getattr(item, "title", None),
                    "description": getattr(item, "description", None),
                    "markdown": (getattr(item, "markdown", None) or "")[:2000],
                })
            return results
        except Exception as e:
            logger.error(f"Firecrawl search error: {error_text(e)}")
            return [{"error": error_text(e)}]


def firecrawl_scrape(url: str) -> Dict[str, Any]:
    """Scrape URL with Firecrawl."""
    return FirecrawlTool().scrape(url=url)


def firecrawl_search(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Search the web with Firecrawl."""
    return FirecrawlTool().search(query=query, limit=limit)
