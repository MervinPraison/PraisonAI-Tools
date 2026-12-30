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

    # Create a database
    notion.create_database(parent_id="...", title="Tasks", columns={"Due": "date", "Stage": ["To do", "Done"]})

Environment Variables:
    NOTION_API_KEY: Notion Integration Token (Internal Integration)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools import notion_blocks
from praisonai_tools.tools._actions import accepted, given
from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools.notion_blocks import plain_text as _plain_text

logger = logging.getLogger(__name__)


# 100 blocks per request, and one more request for each block that holds others.
_MAX_CONTENT_REQUESTS = 50
_MAX_DEPTH = 8

# Columns of these types have always been returned under their own name.
_PLAIN_TYPES = ("title", "rich_text", "number", "select", "multi_select", "checkbox", "date")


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


def _column(kind: Any) -> Dict[str, Any]:
    """Return the Notion definition of a column from its type, its choices or its definition."""
    if isinstance(kind, str):
        return {kind: {}}
    if isinstance(kind, (list, tuple)):
        return {"select": {"options": [{"name": str(choice)} for choice in kind]}}
    return kind


class NotionTool(BaseTool):
    """Tool for interacting with Notion."""
    
    name = "notion"
    description = "Interact with Notion - search, read page content, create pages, add, change and delete blocks, create and query databases."
    approval_actions = {
        "create_page": "medium", "append_blocks": "medium", "update_block": "high",
        "delete_block": "high", "create_database": "medium",
        "search": None, "get_page": None, "get_page_content": None, "get_block_children": None,
        "query_database": None, "get_database": None,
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
            elif method == "DELETE":
                response = requests.delete(url, headers=headers, timeout=10)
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
        action: Literal[
            "search", "get_page", "get_page_content", "get_block_children", "create_page", "append_blocks",
            "update_block", "delete_block", "query_database", "get_database", "create_database",
        ] = "search",
        query: Optional[str] = None,
        page_id: Optional[str] = None,
        database_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        title: Optional[str] = None,
        content: Optional[str] = None,
        block_id: Optional[str] = None,
        checked: Optional[bool] = None,
        block_type: Optional[str] = None,
        include_nested: Optional[bool] = None,
        blocks: Optional[List[Dict[str, Any]]] = None,
        parent_type: Optional[Literal["page", "database"]] = None,
        filter_obj: Optional[Dict[str, Any]] = None,
        sorts: Optional[List[Dict[str, Any]]] = None,
        limit: Optional[int] = None,
        columns: Optional[Dict[str, Any]] = None,
        properties: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Execute Notion action.

        Args:
            action: What to do.
            query: Words to search for (search)
            page_id: Page ID (get_page, get_page_content)
            database_id: Database ID (query_database, get_database)
            parent_id: Page or database that gets the new page (create_page), or page that gets the new
                database (create_database)
            title: Title of the new page or database (create_page, create_database)
            content: Text of the new page (create_page), the text to append (append_blocks), or the new
                text of the block (update_block)
            block_id: Block to read, append to, update or delete. A page ID works too for reading and
                appending
            checked: Tick or untick a to-do (update_block)
            block_type: Type of the block, such as heading_2. It is looked up when left out (update_block)
            include_nested: False reads only the top level of a page (get_page_content)
            blocks: Notion block objects to append instead of content (append_blocks)
            parent_type: What parent_id is (create_page, default page)
            filter_obj: Notion filter object (query_database)
            sorts: Notion sort objects (query_database)
            limit: Most results (search default 10, query_database and get_block_children default 100)
            columns: Columns by name, each a type such as "date", a list of choices, or a Notion property
                definition (create_database)
            properties: Notion property values of the new row, for a page in a database (create_page)
        """
        action = action.lower().replace("-", "_")
        
        if action == "search":
            return self.search(**accepted(self.search, query=query, limit=limit, **kwargs))
        elif action == "get_page":
            return self.get_page(page_id=page_id)
        elif action == "get_page_content":
            return self.get_page_content(page_id=page_id, **given(include_nested=include_nested))
        elif action == "create_page":
            return self.create_page(
                parent_id=parent_id, title=title, content=content,
                **given(parent_type=parent_type, properties=properties)
            )
        elif action == "query_database":
            return self.query_database(
                database_id=database_id, **given(filter_obj=filter_obj, sorts=sorts, limit=limit), **kwargs
            )
        elif action == "get_database":
            return self.get_database(database_id=database_id)
        elif action == "get_block_children":
            return self.get_block_children(
                block_id or page_id, **accepted(self.get_block_children, limit=limit, **kwargs)
            )
        elif action == "append_blocks":
            return self.append_blocks(block_id or page_id, content=content, blocks=blocks)
        elif action == "update_block":
            return self.update_block(
                block_id=block_id, text=kwargs.get("text", content), checked=checked, block_type=block_type,
            )
        elif action == "delete_block":
            return self.delete_block(block_id=block_id)
        elif action == "create_database":
            return self.create_database(parent_id=parent_id, title=title, columns=columns)
        else:
            return {"error": f"Unknown action: {action}"}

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
            filter_type: Only ``"page"`` or only ``"database"``.
            page: When True, return one API page: ``{results, next_cursor, has_more}``.

        Returns:
            List of hits (default), or a single page dict when ``page=True``.
        """
        data: Dict[str, Any] = {"page_size": min(limit, 100)}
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
    
    def get_page_content(self, page_id: str, include_nested: bool = True) -> Union[str, Dict[str, Any]]:
        """Read a page and return its content as markdown.

        Child pages and databases are shown by title only. Content that was not
        read, because it is nested too deep or the page is very long, is named:
        "[nested ... content not shown]", or "[page content truncated]" at the end.

        Args:
            page_id: Page ID
            include_nested: Also read toggles, sub-lists, columns and table rows. Each
                block that holds others takes one more request.

        Returns:
            Markdown string, or an error dict
        """
        if not page_id:
            return {"error": "page_id is required"}
        text, error = notion_blocks.read_markdown(
            self._request, page_id, max_depth=_MAX_DEPTH if include_nested else 0, max_requests=_MAX_CONTENT_REQUESTS,
        )
        return {"error": error} if error else text

    def get_block_children(self, block_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return the blocks directly in a page or block as Notion sends them, with their IDs.

        Args:
            block_id: Page ID or block ID
            limit: Max blocks, over as many requests as needed
        """
        if not block_id:
            return [{"error": "block_id is required"}]
        blocks, _, error = notion_blocks.fetch_children(self._request, block_id, [_MAX_CONTENT_REQUESTS], limit)
        return [{"error": error}] if error else blocks

    def append_blocks(
        self,
        block_id: str,
        content: Optional[str] = None,
        blocks: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Add text, or blocks in Notion's own format, at the end of a page or block.

        Args:
            block_id: Page ID or block ID
            content: Plain text, added as paragraphs
            blocks: Notion block objects, at most 100, instead of content
        """
        if not block_id:
            return {"error": "block_id is required"}
        children = blocks or notion_blocks.paragraphs(content or "")
        if not children:
            return {"error": "content or blocks is required"}
        result = self._request("PATCH", f"blocks/{block_id}/children", {"children": children})
        if "error" in result:
            return result
        return {"success": True, "block_id": block_id, "children": [b.get("id") for b in result.get("results", [])]}

    def update_block(
        self,
        block_id: str,
        text: Optional[str] = None,
        checked: Optional[bool] = None,
        block_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Replace the text of a block, or tick or untick a to-do.

        Args:
            block_id: Block ID, as returned by get_block_children
            text: New plain text. Links and formatting of the old text are lost; "" clears it
            checked: True or False for a to-do
            block_type: Type of the block, such as paragraph. It is looked up when left out
        """
        if not block_id:
            return {"error": "block_id is required"}
        if text is None and checked is None:
            return {"error": "text or checked is required"}
        if block_type is None and checked is None:
            block = self._request("GET", f"blocks/{block_id}")
            if "error" in block:
                return block
            block_type = block.get("type")
        block_type = block_type or "to_do"
        if checked is not None and block_type != "to_do":
            return {"error": f"checked is for a to_do block, not {block_type}"}
        if block_type not in notion_blocks.TEXT_BLOCKS:
            return {"error": f"The text of a {block_type} block cannot be changed"}
        body = given(rich_text=None if text is None else notion_blocks.text_runs(text), checked=checked)
        result = self._request("PATCH", f"blocks/{block_id}", {block_type: body})
        if "error" in result:
            return result
        return {"success": True, "id": result.get("id"), "type": result.get("type")}

    def delete_block(self, block_id: str) -> Dict[str, Any]:
        """Move a block, and all blocks in it, to the trash of Notion.

        Notion also takes the ID of a page or a database here and moves all of
        it to the trash. It can be restored in Notion.
        """
        if not block_id:
            return {"error": "block_id is required"}
        result = self._request("DELETE", f"blocks/{block_id}")
        if "error" in result:
            return result
        return {"success": True, "id": result.get("id"), "type": result.get("type")}

    def create_page(
        self,
        parent_id: str,
        title: str,
        content: Optional[str] = None,
        parent_type: str = "page",
        properties: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a new page.
        
        Args:
            parent_id: Parent page or database ID
            title: Page title
            content: Page content (plain text)
            parent_type: "page" or "database"
            properties: More Notion property values, for a page in a database, for
                example {"Due": {"date": {"start": "2027-01-05"}}}
            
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
        else:
            parent = {"page_id": parent_id}
        
        values = dict(properties or {})
        if not any(isinstance(value, dict) and "title" in value for value in values.values()):
            # "title" is the ID of the title column, whatever the column is called.
            values["title"] = {"title": [{"text": {"content": title}}]}
        
        data = {
            "parent": parent,
            "properties": values,
        }
        
        # Add content as children blocks
        if content:
            data["children"] = notion_blocks.paragraphs(content)
        
        result = self._request("POST", "pages", data)
        
        if "error" in result:
            return result
        
        return {
            "success": True,
            "id": result.get("id"),
            "url": result.get("url"),
        }
    
    def create_database(
        self,
        parent_id: str,
        title: str,
        columns: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a database in a page.

        Args:
            parent_id: Page that gets the database
            title: Title of the database
            columns: Columns by name. Each is a type ("rich_text", "number", "date",
                "checkbox", "url", "people", ...), a list of choices, or a property
                definition as Notion writes it. Notion needs one title column, so
                "Name" is added when there is none. Give a title column yourself
                when "Name" has another type.

        Returns:
            Dict with id and url, or an error dict
        """
        if not parent_id:
            return {"error": "parent_id is required"}
        if not title:
            return {"error": "title is required"}

        properties = {name: _column(kind) for name, kind in (columns or {}).items()}
        if not any("title" in definition for definition in properties.values()):
            if "Name" in properties:
                return {"error": 'columns needs a title column, such as {"Task": "title"}, because "Name" has another type'}
            properties["Name"] = {"title": {}}
        result = self._request("POST", "databases", {
            "parent": {"type": "page_id", "page_id": parent_id},
            "title": notion_blocks.text_runs(title),
            "properties": properties,
        })
        if "error" in result:
            return result
        return {"success": True, "id": result.get("id"), "url": result.get("url")}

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


def delete_notion_block(block_id: str) -> Dict[str, Any]:
    """Move a Notion block, and all blocks in it, to the trash of Notion."""
    return NotionTool().delete_block(block_id=block_id)


def create_notion_database(
    parent_id: str, title: str, columns: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Create a Notion database in a page.

    Args:
        parent_id: Page that gets the database
        title: Title of the database
        columns: Columns by name, each a type such as "date" or a list of choices
    """
    return NotionTool().create_database(parent_id=parent_id, title=title, columns=columns)
