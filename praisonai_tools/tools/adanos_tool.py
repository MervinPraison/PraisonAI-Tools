import os
import re
from datetime import date
from types import MappingProxyType
from typing import Literal, Optional

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool, ToolResult

__all__ = ["AdanosTool"]

_SOURCES = MappingProxyType({
    "reddit_stocks": "/reddit/stocks/v1",
    "x_stocks": "/x/stocks/v1",
    "news_stocks": "/news/stocks/v1",
    "polymarket_stocks": "/polymarket/stocks/v1",
    "reddit_crypto": "/reddit/crypto/v1",
})


class AdanosTool(BaseTool):
    """Query Adanos market sentiment for one source and optional UTC date range."""

    name = "adanos_query"
    description = "Query Adanos market_sentiment. Optional from_date/to_date are inclusive UTC dates in YYYY-MM-DD."

    def __init__(self, api_key: Optional[str] = None):
        self._api_key = api_key if api_key is not None else os.getenv("ADANOS_API_KEY")
        super().__init__()

    def to_openai_tool(self):
        # The SDK completion formatter uses this hook, not BaseTool.get_schema().
        return self.get_schema()

    def run(
        self,
        source: Literal["reddit_stocks", "x_stocks", "news_stocks", "polymarket_stocks", "reddit_crypto"],
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> ToolResult:
        """Return the provider's market object or a failed ToolResult."""
        if not self._api_key:
            return ToolResult(None, success=False, error="Configure ADANOS_API_KEY or constructor api_key.")
        if (not isinstance(self._api_key, str) or not self._api_key.isascii()
                or not self._api_key.isprintable() or self._api_key != self._api_key.strip()):
            return ToolResult(None, success=False, error="Invalid Adanos API key configuration.")
        try:
            if not isinstance(source, str) or source not in _SOURCES:
                raise ValueError("Unsupported source.")
            params = {}
            for key, value in (("from", from_date), ("to", to_date)):
                if value is not None:
                    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                        raise ValueError("Dates must use YYYY-MM-DD.")
                    try:
                        date.fromisoformat(value)
                    except ValueError:
                        raise ValueError("Invalid calendar date.") from None
                    params[key] = value
            if from_date is not None and to_date is not None and from_date > to_date:
                raise ValueError("from_date must not follow to_date.")
        except ValueError as error:
            return ToolResult(None, success=False, error=error_text(error))
        try:
            import httpx
        except ImportError:
            return ToolResult(None, success=False, error="Install praisonai-tools[adanos] to use AdanosTool.")
        try:
            with httpx.Client(timeout=30.0, follow_redirects=False) as client:
                response = client.get(
                    "https://api.adanos.com" + _SOURCES[source] + "/market-sentiment",
                    params=params, headers={"X-API-Key": self._api_key},
                )
        except httpx.HTTPError:
            return ToolResult(None, success=False, error="Adanos request failed or timed out.")
        if response.status_code != 200:
            return ToolResult(None, success=False, error=f"Adanos HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            return ToolResult(None, success=False, error="Adanos returned invalid JSON.")
        if not isinstance(data, dict):
            return ToolResult(None, success=False, error="Adanos returned an unexpected response shape.")
        return ToolResult(data)
