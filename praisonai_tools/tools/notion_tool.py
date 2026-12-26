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
import re
import logging
from typing import Any, Dict, List, Optional, Union

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


# 100 blocks per request, so at most 5,000 top-level blocks per page.
_MAX_CONTENT_REQUESTS = 50

_MD_PREFIX = {
    "heading_1": "# ",
    "heading_2": "## ",
    "heading_3": "### ",
    "bulleted_list_item": "- ",
    "numbered_list_item": "1. ",
    "quote": "> ",
}


# Notion takes at most 2,000 characters per text object and 100 of those per
# block. Half of that is safe however an emoji is counted.
_TEXT_CHARS = 1000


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
    parts = [
        {"type": "text", "text": {"content": text[i:i + _TEXT_CHARS]}}
        for i in range(0, len(text), _TEXT_CHARS)
    ]
    return [
        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": parts[i:i + 100]}}
        for i in range(0, len(parts), 100)
    ]


def _with_marker(marker: str, text: str) -> str:
    """Prefix *text* so that its later lines stay inside the same block."""
    rest = marker if marker == "> " else " " * len(marker)
    return marker + text.replace("\n", "\n" + rest)


def _blocks_to_markdown(blocks: List[Dict[str, Any]]) -> str:
    """Convert Notion block dicts to a markdown string."""
    lines: List[str] = []
    for block in blocks:
        btype = block.get("type", "")
        data = block.get(btype) or {}
        text = _plain_text(data.get("rich_text"))
        if btype == "to_do":
            box = f"[{'x' if data.get('checked') else ' '}] "
            lines.append(_with_marker("- ", box + text))
        elif btype == "code":
            # Longer than any backtick run inside, so the code cannot end it.
            fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`{3,}", text))])
            lines.append(f"{fence}{data.get('language', '')}\n{text}\n{fence}")
        elif btype == "equation":
            lines.append(f"$$\n{data.get('expression', '')}\n$$")
        elif btype == "divider":
            lines.append("---")
        elif btype in ("child_page", "child_database"):
            lines.append(f"[{btype.replace('_', ' ')}: {data.get('title', '')}]")
            continue
        elif btype in _MD_PREFIX:
            if btype.startswith("heading"):
                text = text.replace("\n", " ")
            lines.append(_with_marker(_MD_PREFIX[btype], text))
        elif text:
            lines.append(text)
        if block.get("has_children"):
            # Indented under a list item, so a numbered list keeps counting.
            indent = {"numbered_list_item": 3, "bulleted_list_item": 2, "to_do": 2}.get(btype, 0)
            lines.append(" " * indent + f"[nested {btype} content not shown]")
    return "\n\n".join(lines)


class NotionTool(BaseTool):
    """Tool for interacting with Notion."""
    
    name = "notion"
    description = "Interact with Notion - search, read page content, create pages, query databases."
    approval_actions = {
        "create_page": "medium",
        "search": None, "get_page": None, "get_page_content": None, "query_database": None,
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
        else:
            return {"error": f"Unknown action: {action}"}
    
    def search(self, query: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
        """Search Notion workspace.
        
        Args:
            query: Search query
            limit: Max results
            
        Returns:
            List of search results
        """
        data = {"page_size": limit}
        if query:
            data["query"] = query
        
        result = self._request("POST", "search", data)
        
        if "error" in result:
            return [result]
        
        items = []
        for item in result.get("results", []):
            obj_type = item.get("object")
            
            if obj_type == "page":
                title = ""
                props = item.get("properties", {})
                for prop in props.values():
                    if prop.get("type") == "title":
                        title = _plain_text(prop.get("title"))
                        break
                
                items.append({
                    "id": item.get("id"),
                    "type": "page",
                    "title": title,
                    "url": item.get("url"),
                    "created_time": item.get("created_time"),
                })
            elif obj_type == "database":
                title = _plain_text(item.get("title"))
                
                items.append({
                    "id": item.get("id"),
                    "type": "database",
                    "title": title,
                    "url": item.get("url"),
                })
        
        return items
    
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
    
    def get_page_content(self, page_id: str) -> Union[str, Dict[str, Any]]:
        """Read a page's top-level blocks and return them as markdown.

        Nested blocks (toggle contents, sub-lists, columns, table rows) are
        not read: a block that has them is followed by a
        "[nested ... content not shown]" line. Child pages and databases are
        shown by title only. Blocks without text, such as images, are left
        out. Very long pages end with a "[page content truncated]" line.

        Args:
            page_id: Page ID

        Returns:
            Markdown string, or an error dict
        """
        if not page_id:
            return {"error": "page_id is required"}

        blocks: List[Dict[str, Any]] = []
        first_page = f"blocks/{page_id}/children?page_size=100"
        endpoint = first_page
        seen_cursors = set()
        while len(seen_cursors) < _MAX_CONTENT_REQUESTS:
            result = self._request("GET", endpoint)
            if "error" in result:
                return result
            blocks.extend(result.get("results", []))
            if not result.get("has_more"):
                return _blocks_to_markdown(blocks)
            cursor = result.get("next_cursor")
            if not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
            endpoint = f"{first_page}&start_cursor={cursor}"

        return f"{_blocks_to_markdown(blocks)}\n\n[page content truncated]"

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


def get_notion_page_content(page_id: str) -> Union[str, Dict[str, Any]]:
    """Read a Notion page and return its top-level content as markdown.

    Nested content (toggles, sub-lists, columns, child pages) is marked but not included.

    Args:
        page_id: Notion page ID, as returned by search_notion
    """
    return NotionTool().get_page_content(page_id=page_id)


def create_notion_page(parent_id: str, title: str, content: Optional[str] = None) -> Dict[str, Any]:
    """Create a Notion page."""
    return NotionTool().create_page(parent_id=parent_id, title=title, content=content)
