"""Notion block helpers: markdown conversion, nested reads, append/update payloads."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence

RequestFn = Callable[[str, str, Optional[Dict[str, Any]]], Dict[str, Any]]

_MD_PREFIX = {
    "heading_1": "# ",
    "heading_2": "## ",
    "heading_3": "### ",
    "bulleted_list_item": "- ",
    "numbered_list_item": "1. ",
    "quote": "> ",
}

_TEXT_CHARS = 1000
_numbered_counters: Dict[int, int] = {}


def _plain_text(rich_text: Optional[List[Dict[str, Any]]]) -> str:
    return "".join(part.get("plain_text", "") for part in rich_text or [])


def _with_marker(marker: str, text: str) -> str:
    rest = marker if marker == "> " else " " * len(marker)
    return marker + text.replace("\n", "\n" + rest)


def _reset_list_state() -> None:
    _numbered_counters.clear()


def _numbered_prefix(list_depth: int) -> str:
    n = _numbered_counters.get(list_depth, 0) + 1
    _numbered_counters[list_depth] = n
    return f"{n}. "


def _indent_line(line: str, spaces: int) -> str:
    if spaces <= 0:
        return line
    pad = " " * spaces
    return "\n".join(pad + ln if ln else ln for ln in line.split("\n"))


def paragraphs_from_text(text: str) -> List[Dict[str, Any]]:
    parts = [
        {"type": "text", "text": {"content": text[i : i + _TEXT_CHARS]}}
        for i in range(0, len(text), _TEXT_CHARS)
    ]
    return [
        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": parts[i : i + 100]}}
        for i in range(0, len(parts), 100)
    ]


def _render_block_lines(
    block: Dict[str, Any],
    *,
    list_depth: int,
    nested: bool,
) -> List[str]:
    btype = block.get("type", "")
    data = block.get(btype) or {}
    text = _plain_text(data.get("rich_text"))
    lines: List[str] = []

    if btype == "table":
        width = data.get("table_width", 0)
        lines.append(f"[table: {width} columns]")
        return lines
    if btype == "table_row":
        cells = data.get("cells") or []
        row = " | ".join(_plain_text(cell) for cell in cells)
        lines.append(f"| {row} |" if row.strip() else "| |")
        return lines
    if btype == "to_do":
        box = f"[{'x' if data.get('checked') else ' '}] "
        lines.append(_with_marker("- ", box + text))
    elif btype == "code":
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`{3,}", text))])
        lines.append(f"{fence}{data.get('language', '')}\n{text}\n{fence}")
    elif btype == "equation":
        lines.append(f"$$\n{data.get('expression', '')}\n$$")
    elif btype == "divider":
        lines.append("---")
    elif btype in ("child_page", "child_database"):
        title = data.get("title", "")
        lines.append(f"[{btype.replace('_', ' ')}: {title}]")
        return lines
    elif btype == "toggle":
        lines.append(text or "(toggle)")
    elif btype in _MD_PREFIX:
        if btype == "numbered_list_item":
            marker = _numbered_prefix(list_depth) if nested else _MD_PREFIX["numbered_list_item"]
            lines.append(_with_marker(marker, text))
        elif btype.startswith("heading"):
            lines.append(_with_marker(_MD_PREFIX[btype], text.replace("\n", " ")))
        else:
            lines.append(_with_marker(_MD_PREFIX[btype], text))
    elif btype == "callout":
        icon = (data.get("icon") or {}).get("emoji", "")
        lines.append(_with_marker("> ", f"{icon} {text}".strip()))
    elif text:
        lines.append(text)
    elif btype and btype not in ("column_list", "column", "synced_block"):
        lines.append(f"[{btype}]")
    return lines


def blocks_to_markdown(
    blocks: Sequence[Dict[str, Any]],
    *,
    nested: bool = True,
    depth: int = 0,
    list_depth: int = 0,
) -> str:
    """Convert block dicts to markdown (no API calls)."""
    if depth == 0 and list_depth == 0:
        _reset_list_state()
    lines: List[str] = []
    for block in blocks:
        btype = block.get("type", "")
        block_lines = _render_block_lines(block, list_depth=list_depth, nested=nested)
        indent = 2 * depth if btype in ("bulleted_list_item", "to_do", "numbered_list_item", "toggle") else 0
        for ln in block_lines:
            lines.append(_indent_line(ln, indent))
        if block.get("has_children") and not nested and btype not in ("child_page", "child_database"):
            indent_n = {"numbered_list_item": 3, "bulleted_list_item": 2, "to_do": 2}.get(btype, 0)
            lines.append(" " * indent_n + f"[nested {btype} content not shown]")
    return "\n\n".join(lines)


def fetch_children_paginated(
    request: RequestFn,
    block_id: str,
    *,
    request_budget: List[int],
) -> tuple[List[Dict[str, Any]], Optional[str]]:
    blocks: List[Dict[str, Any]] = []
    endpoint = f"blocks/{block_id}/children?page_size=100"
    seen_cursors: set[str] = set()
    while request_budget[0] > 0:
        result = request("GET", endpoint, None)
        request_budget[0] -= 1
        if "error" in result:
            return blocks, result["error"]
        blocks.extend(result.get("results", []))
        if not result.get("has_more"):
            return blocks, None
        cursor = result.get("next_cursor")
        if not cursor or cursor in seen_cursors:
            return blocks, "truncated"
        seen_cursors.add(cursor)
        endpoint = f"blocks/{block_id}/children?page_size=100&start_cursor={cursor}"
    return blocks, "truncated"


def collect_blocks_markdown(
    request: RequestFn,
    root_id: str,
    *,
    max_depth: int = 8,
    max_requests: int = 50,
) -> tuple[str, Optional[str], Optional[str]]:
    """Depth-first block walk with pagination budget. Returns (markdown, truncation, api_error)."""
    budget = [max_requests]
    truncated = False
    api_error: Optional[str] = None

    def walk(parent_id: str, depth: int, list_depth: int) -> List[str]:
        nonlocal truncated, api_error
        if depth > max_depth:
            return ["[nested content: max depth reached]"]
        if budget[0] <= 0:
            truncated = True
            return ["[page content truncated]"]
        children, err = fetch_children_paginated(request, parent_id, request_budget=budget)
        if err == "truncated":
            truncated = True
        elif err:
            api_error = err if isinstance(err, str) else str(err)
            return []

        parts: List[str] = []
        for block in children:
            btype = block.get("type", "")
            if btype in ("child_page", "child_database"):
                parts.append(blocks_to_markdown([block], nested=True, depth=depth, list_depth=list_depth))
                continue
            head = blocks_to_markdown([block], nested=True, depth=depth, list_depth=list_depth)
            if head:
                parts.append(head)
            if block.get("has_children"):
                next_list_depth = list_depth + 1 if btype in (
                    "bulleted_list_item",
                    "numbered_list_item",
                    "to_do",
                ) else list_depth
                parts.extend(walk(block["id"], depth + 1, next_list_depth))
            if budget[0] <= 0:
                truncated = True
                parts.append("[page content truncated]")
                break
        return parts

    text = "\n\n".join(p for p in walk(root_id, 0, 0) if p)
    return text, ("truncated" if truncated else None), api_error


def append_children_payload(
    content: Optional[str] = None,
    blocks: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if blocks:
        return {"children": blocks}
    if content is None:
        return {"error": "content or blocks is required"}
    return {"children": paragraphs_from_text(content)}


def update_block_payload(
    *,
    text: Optional[str] = None,
    checked: Optional[bool] = None,
    block_type: Optional[str] = None,
) -> Dict[str, Any]:
    if block_type == "to_do" and checked is not None:
        body: Dict[str, Any] = {"to_do": {"checked": checked}}
        if text is not None:
            body["to_do"]["rich_text"] = [{"type": "text", "text": {"content": text}}]
        return body
    if text is not None and block_type in (None, "paragraph"):
        return {
            "paragraph": {
                "rich_text": [{"type": "text", "text": {"content": text}}],
            },
        }
    return {"error": "Provide text and/or supported block_type (e.g. to_do with checked)"}