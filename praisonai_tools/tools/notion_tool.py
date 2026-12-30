"""Notion Tool for PraisonAI Agents.

Interact with Notion workspaces - create pages, query databases, update content.

Usage:
    from praisonai_tools import NotionTool
    
    notion = NotionTool()  # Uses NOTION_API_KEY env var
    
    # Search pages
    results = notion.search("meeting notes")
    
    # Read a page as markdown
    text = notion.get_page_content(page_id="...")

    # Create a page
    notion.create_page(parent_id="...", title="New Page", content="Hello!")

Environment Variables:
    NOTION_API_KEY: Notion Integration Token (Internal Integration)
"""

import os
import logging
from typing import Any, Dict, List, Optional, Union

from praisonai_tools.tools import notion_blocks
from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


# 100 blocks per request, so at most 5,000 top-level blocks per page.
_MAX_CONTENT_REQUESTS = 50

# Columns of these types have always been returned under their own name.
_PLAIN_TYPES = ("title", "rich_text", "number", "select", "multi_select", "checkbox", "date")


def _plain_text(rich_text: Optional[List[Dict[str, Any]]]) -> str:
    """Join rich text: Notion splits it wherever the formatting changes."""
    return "".join(part.get("plain_text", "") for part in rich_text or [])


def _property_value(prop: Dict[str, Any]) -> Any:
    """Return a database property as a plain value, or None when it is empty."""
    value = prop.get(prop.get("type"))
    if prop.get("type") in ("title", "rich_text"):
        return _plain_text(value)
    if prop.get("type") in ("select", "status"):
        return value.get("name") if value else None
    if prop.get("type") in ("multi_select", "people"):
        # Notion leaves out names that the integration may not see.
        return [item.get("name") or item.get("id") for item in value or []]
    if prop.get("type") == "date":
        return value.get("start") if value else None
    return value


def _paragraphs(text: str) -> List[Dict[str, Any]]:
    """Split plain text into paragraph blocks that Notion accepts."""
    return notion_blocks.paragraphs_from_text(text)


def _blocks_to_markdown(blocks: List[Dict[str, Any]]) -> str:
    """Convert Notion block dicts to markdown (top-level only; legacy flat mode)."""
    return notion_blocks.blocks_to_markdown(blocks, nested=False)


class NotionTool(BaseTool):
    """Tool for interacting with Notion."""
    
    name = "notion"
    description = "Interact with Notion - search, read page content, create pages, query databases."
    approval_actions = {
        "create_page": "medium",
        "append_blocks": "medium",
        "update_block": "high",
        "search": None,
        "get_page": None,
        "get_page_content": None,
        "get_block_children": None,
        "query_database": None,
        "get_database": None,
    }
    
    def __init__(
        self,
        api_key: Optional[str] = None,
    ):
        """Initialize NotionTool.
        
        Args:
            api_key: Notion Integration Token (or use NOTION_API_KEY env var)
        """
        self.api_key = api_key or os.getenv("NOTION_API_KEY") or os.getenv("NOTION_TOKEN")
        self.api_base = "https://api.notion.com/v1"
        self.api_version = "2022-06-28"
        super().__init__()
    
    def _request(self, method: str, endpoint: str, data: Optional[Dict] = None) -> Dict:
        """Make Notion API request."""
        try:
            import requests
        except ImportError:
            return {"error": "requests not installed"}
        
        if not self.api_key:
            return {"error": "NOTION_API_KEY not configured"}
        
        try:
            url = f"{self.api_base}/{endpoint}"
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Notion-Version": self.api_version,
            }
            
            if method == "GET":
                response = requests.get(url, headers=headers, timeout=10)
            elif method == "POST":
                response = requests.post(url, headers=headers, json=data or {}, timeout=10)
            elif method == "PATCH":
                response = requests.patch(url, headers=headers, json=data or {}, timeout=10)
            else:
                return {"error": f"Unsupported method: {method}"}
            
            result = response.json()
            
            if response.status_code >= 400:
                return {"error": result.get("message", f"HTTP {response.status_code}")}
            
            return result
        except Exception as e:
            logger.error(f"Notion API error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def run(
        self,
        action: str = "search",
        query: Optional[str] = None,
        page_id: Optional[str] = None,
        database_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        title: Optional[str] = None,
        content: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Execute Notion action."""
        action = action.lower().replace("-", "_")
        
        if action == "search":
            return self.search(query=query)
        elif action == "get_page":
            return self.get_page(page_id=page_id)
        elif action == "get_page_content":
            return self.get_page_content(page_id=page_id)
        elif action == "create_page":
            return self.create_page(parent_id=parent_id, title=title, content=content)
        elif action == "query_database":
            return self.query_database(database_id=database_id, **kwargs)
        elif action == "get_database":
            return self.get_database(database_id=database_id)
        elif action == "get_block_children":
            return self.get_block_children(block_id=kwargs.get("block_id") or page_id)
        elif action == "append_blocks":
            return self.append_blocks(
                block_id=kwargs.get("block_id") or page_id or parent_id,
                content=content,
                blocks=kwargs.get("blocks"),
            )
        elif action == "update_block":
            if "text" in kwargs:
                text_arg = kwargs.get("text")
            elif content is not None:
                text_arg = content
            else:
                text_arg = None
            return self.update_block(
                block_id=kwargs.get("block_id"),
                text=text_arg,
                checked=kwargs.get("checked"),
                block_type=kwargs.get("block_type"),
            )
        else:
            return {"error": f"Unknown action: {action}"}

    def _api_request(self, method: str, endpoint: str, data: Optional[Dict] = None) -> Dict:
        """Adapter for ``notion_blocks`` pagination helpers."""
        return self._request(method, endpoint, data)

    def search(
        self,
        query: Optional[str] = None,
        limit: int = 10,
        start_cursor: Optional[str] = None,
        filter_type: Optional[str] = None,
        page: bool = False,
    ) -> Union[List[Dict[str, Any]], Dict[str, Any]]:
        """Search Notion workspace.

        Args:
            query: Search query string.
            limit: Maximum items when aggregating pages (``page=False``).
            start_cursor: Continue a previous search page (``page=True``).
            filter_type: Optional ``"page"`` or ``"database"``.
            page: When True, return one API page: ``{results, next_cursor, has_more}``.

        Returns:
            List of hits (default), or a single page dict when ``page=True``.
        """
        data: Dict[str, Any] = {"page_size": min(limit, 100) if not page else min(limit, 100)}
        if query:
            data["query"] = query
        if start_cursor:
            data["start_cursor"] = start_cursor
        if filter_type in ("page", "database"):
            data["filter"] = {"value": filter_type, "property": "object"}

        items: List[Dict[str, Any]] = []

        def _consume(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            if "error" in result:
                return result
            for item in result.get("results", []):
                items.append(self._search_item(item))
            return None

        if page:
            result = self._request("POST", "search", data)
            err = _consume(result)
            if err:
                return err
            return {
                "results": items,
                "next_cursor": result.get("next_cursor"),
                "has_more": bool(result.get("has_more")),
            }

        seen_cursors: set = set()
        while len(items) < limit:
            data["page_size"] = min(limit - len(items), 100)
            result = self._request("POST", "search", data)
            err = _consume(result)
            if err:
                return [err]
            if not result.get("has_more"):
                break
            cursor = result.get("next_cursor")
            if not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
            data["start_cursor"] = cursor

        return items[:limit]

    def _search_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        obj_type = item.get("object")
        if obj_type == "page":
            title = ""
            props = item.get("properties", {})
            for prop in props.values():
                if prop.get("type") == "title":
                    title = _plain_text(prop.get("title"))
                    break
            return {
                "id": item.get("id"),
                "type": "page",
                "title": title,
                "url": item.get("url"),
                "created_time": item.get("created_time"),
            }
        if obj_type == "database":
            return {
                "id": item.get("id"),
                "type": "database",
                "title": _plain_text(item.get("title")),
                "url": item.get("url"),
            }
        return {"id": item.get("id"), "type": obj_type, "url": item.get("url")}
    
    def get_page(self, page_id: str) -> Dict[str, Any]:
        """Get page details.
        
        Args:
            page_id: Notion page ID
            
        Returns:
            Page details
        """
        if not page_id:
            return {"error": "page_id is required"}
        
        result = self._request("GET", f"pages/{page_id}")
        
        if "error" in result:
            return result
        
        title = ""
        props = result.get("properties", {})
        for prop in props.values():
            if prop.get("type") == "title":
                title = _plain_text(prop.get("title"))
                break
        
        return {
            "id": result.get("id"),
            "title": title,
            "url": result.get("url"),
            "created_time": result.get("created_time"),
            "last_edited_time": result.get("last_edited_time"),
            "properties": props,
        }
    
    def get_page_content(
        self,
        page_id: str,
        *,
        include_nested: bool = True,
        max_depth: int = 8,
    ) -> Union[str, Dict[str, Any]]:
        """Read page blocks as markdown.

        By default nested toggles, sub-lists, and tables are expanded up to
        ``max_depth``. Pass ``include_nested=False`` for the legacy top-level-only
        view with ``[nested … content not shown]`` markers.

        Args:
            page_id: Page ID
            include_nested: Fetch child blocks recursively
            max_depth: Nesting limit when ``include_nested`` is True

        Returns:
            Markdown string, or an error dict
        """
        if not page_id:
            return {"error": "page_id is required"}

        if include_nested:
            md, flag, api_error = notion_blocks.collect_blocks_markdown(
                self._api_request,
                page_id,
                max_depth=max_depth,
                max_requests=_MAX_CONTENT_REQUESTS,
            )
            if api_error:
                return {"error": api_error}
            if isinstance(md, str) and flag == "truncated" and "[page content truncated]" not in md:
                return f"{md}\n\n[page content truncated]"
            return md

        budget = [_MAX_CONTENT_REQUESTS]
        blocks, err = notion_blocks.fetch_children_paginated(
            self._api_request,
            page_id,
            request_budget=budget,
        )
        if err and err != "truncated":
            if not blocks:
                return {"error": err}
        md = _blocks_to_markdown(blocks)
        if err == "truncated":
            return f"{md}\n\n[page content truncated]"
        if err and blocks:
            return {"error": err, "partial_markdown": md}
        return md

    def get_block_children(self, block_id: str, limit: int = 100) -> Union[List[Dict[str, Any]], Dict[str, Any]]:
        """Return direct child blocks for a page or block ID."""
        if not block_id:
            return {"error": "block_id is required"}
        budget = [_MAX_CONTENT_REQUESTS]
        blocks, err = notion_blocks.fetch_children_paginated(
            self._api_request,
            block_id,
            request_budget=budget,
            max_blocks=limit,
        )
        if err and err != "truncated":
            if not blocks:
                return {"error": err}
            return {"error": err, "results": blocks}
        if err == "truncated":
            return blocks
        return blocks

    def append_blocks(
        self,
        block_id: str,
        content: Optional[str] = None,
        blocks: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Append paragraph or custom blocks under a page or block."""
        if not block_id:
            return {"error": "block_id is required"}
        payload = notion_blocks.append_children_payload(content=content, blocks=blocks)
        if "error" in payload:
            return payload
        result = self._request("PATCH", f"blocks/{block_id}/children", payload)
        if "error" in result:
            return result
        return {"success": True, "block_id": block_id, "children": result.get("results", [])}

    def update_block(
        self,
        block_id: str,
        text: Optional[str] = None,
        checked: Optional[bool] = None,
        block_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update an existing block (paragraph text or to-do checked state)."""
        if not block_id:
            return {"error": "block_id is required"}
        payload = notion_blocks.update_block_payload(
            text=text,
            checked=checked,
            block_type=block_type,
        )
        if "error" in payload:
            return payload
        result = self._request("PATCH", f"blocks/{block_id}", payload)
        if "error" in result:
            return result
        return {"success": True, "id": result.get("id"), "type": result.get("type")}

    def create_page(
        self,
        parent_id: str,
        title: str,
        content: Optional[str] = None,
        parent_type: str = "page",
    ) -> Dict[str, Any]:
        """Create a new page.
        
        Args:
            parent_id: Parent page or database ID
            title: Page title
            content: Page content (plain text)
            parent_type: "page" or "database"
            
        Returns:
            Created page info
        """
        if not parent_id:
            return {"error": "parent_id is required"}
        if not title:
            return {"error": "title is required"}
        
        # Build parent reference
        if parent_type == "database":
            parent = {"database_id": parent_id}
            properties = {
                "Name": {"title": [{"text": {"content": title}}]}
            }
        else:
            parent = {"page_id": parent_id}
            properties = {
                "title": {"title": [{"text": {"content": title}}]}
            }
        
        data = {
            "parent": parent,
            "properties": properties,
        }
        
        # Add content as children blocks
        if content:
            data["children"] = _paragraphs(content)
        
        result = self._request("POST", "pages", data)
        
        if "error" in result:
            return result
        
        return {
            "success": True,
            "id": result.get("id"),
            "url": result.get("url"),
        }
    
    def query_database(
        self,
        database_id: str,
        filter_obj: Optional[Dict] = None,
        sorts: Optional[List[Dict]] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Query a Notion database.
        
        Args:
            database_id: Database ID
            filter_obj: Notion filter object
            sorts: Sort configuration
            limit: Max rows, over as many requests as needed
            
        Returns:
            List of database entries. Properties of a type without a simple
            value (relations, formulas) are returned as Notion sends them. A
            link column named "url" is returned as "userDefined:url", because
            "url" is the link of the row itself.
        """
        if not database_id:
            return [{"error": "database_id is required"}]
        
        data: Dict[str, Any] = {}
        if filter_obj:
            data["filter"] = filter_obj
        if sorts:
            data["sorts"] = sorts
        
        items: List[Dict[str, Any]] = []
        while len(items) < limit:
            # Notion returns at most 100 rows per request.
            data["page_size"] = min(limit - len(items), 100)
            result = self._request("POST", f"databases/{database_id}/query", data)
            if "error" in result:
                return [result]
            for item in result.get("results", []):
                extracted = {"id": item.get("id"), "url": item.get("url")}
                for name, prop in item.get("properties", {}).items():
                    if name in ("id", "url") and prop.get("type") not in _PLAIN_TYPES:
                        # Keep the row's own ID and link. Notion's own tools
                        # use this prefix for such columns too.
                        name = f"userDefined:{name}"
                    extracted[name] = _property_value(prop)
                items.append(extracted)
            cursor = result.get("next_cursor")
            if not result.get("has_more") or not cursor or cursor == data.get("start_cursor"):
                break
            data["start_cursor"] = cursor
        
        return items
    
    def get_database(self, database_id: str) -> Dict[str, Any]:
        """Get database schema/info.
        
        Args:
            database_id: Database ID
            
        Returns:
            Database info
        """
        if not database_id:
            return {"error": "database_id is required"}
        
        result = self._request("GET", f"databases/{database_id}")
        
        if "error" in result:
            return result
        
        title = _plain_text(result.get("title"))
        
        # Extract property schema
        props = {}
        for name, prop in result.get("properties", {}).items():
            props[name] = {"type": prop.get("type")}
        
        return {
            "id": result.get("id"),
            "title": title,
            "url": result.get("url"),
            "properties": props,
        }


def search_notion(query: str) -> List[Dict[str, Any]]:
    """Search Notion workspace."""
    return NotionTool().search(query=query)


def get_notion_page_content(
    page_id: str,
    include_nested: bool = True,
) -> Union[str, Dict[str, Any]]:
    """Read a Notion page and return its content as markdown.

    Args:
        page_id: Notion page ID, as returned by search_notion
        include_nested: When True (default), load toggles, sub-lists, and table rows.
    """
    return NotionTool().get_page_content(page_id=page_id, include_nested=include_nested)


def append_notion_blocks(block_id: str, content: str) -> Dict[str, Any]:
    """Append plain-text paragraphs under a Notion page or block."""
    return NotionTool().append_blocks(block_id=block_id, content=content)


def update_notion_block(
    block_id: str,
    text: Optional[str] = None,
    checked: Optional[bool] = None,
) -> Dict[str, Any]:
    """Update a Notion block's text or to-do checked state."""
    return NotionTool().update_block(block_id=block_id, text=text, checked=checked)


def create_notion_page(parent_id: str, title: str, content: Optional[str] = None) -> Dict[str, Any]:
    """Create a Notion page."""
    return NotionTool().create_page(parent_id=parent_id, title=title, content=content)
