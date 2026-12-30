"""ScrapeGraph Tool for PraisonAI Agents.

AI-powered web scraping using ScrapeGraph.

Usage:
    from praisonai_tools import ScrapeGraphTool
    
    sg = ScrapeGraphTool()
    content = sg.scrape("https://example.com", "Extract product prices")
"""

import logging
from typing import Any, Dict, Literal, Optional, Union

from praisonai_tools.tools._actions import given
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

_MODEL = "gpt-6-luna"
# Page chunk size. Below the 272K input tokens above which the model costs more.
_MODEL_TOKENS = 128000


class ScrapeGraphTool(BaseTool):
    """Tool for ScrapeGraph AI scraping."""
    
    name = "scrapegraph"
    description = "AI-powered web scraping using ScrapeGraph."
    approval_actions = {"scrape": None}
    
    def run(
        self,
        action: Literal["scrape"] = "scrape",
        url: Optional[str] = None,
        prompt: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Run one ScrapeGraph action.

        Args:
            action: What to do.
            url: Page to read
            prompt: What to extract (default: the main content)
        """
        if action == "scrape":
            return self.scrape(url=url, **given(prompt=prompt))
        return {"error": f"Unknown action: {action}"}
    
    def scrape(self, url: str, prompt: str = "Extract the main content") -> Dict[str, Any]:
        """Scrape with AI extraction."""
        if not url:
            return {"error": "url is required"}
        
        try:
            from langchain_openai import ChatOpenAI  # installed with scrapegraphai
            from scrapegraphai.graphs import SmartScraperGraph
        except ImportError:
            return {"error": "scrapegraphai not installed. Install with: pip install scrapegraphai"}
        
        try:
            # scrapegraphai does not know this model's window and would fall back to
            # 8192 tokens, which splits a page into many calls. Releases before 2.1.5
            # also forward "model_tokens" to OpenAI, which fails, unless the model is
            # given as an instance.
            llm = ChatOpenAI(model=_MODEL, reasoning_effort="none")
            graph = SmartScraperGraph(
                prompt=prompt,
                source=url,
                config={"llm": {"model_instance": llm, "model_tokens": _MODEL_TOKENS}},
            )
            result = graph.run()
            return {"url": url, "result": result}
        except Exception as e:
            logger.error(f"ScrapeGraph error: {e}")
            return {"error": str(e)}


def scrapegraph_scrape(url: str, prompt: str = "Extract the main content") -> Dict[str, Any]:
    """Scrape with ScrapeGraph."""
    return ScrapeGraphTool().scrape(url=url, prompt=prompt)
