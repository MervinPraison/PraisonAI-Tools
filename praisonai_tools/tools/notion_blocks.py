"""Notion block helpers: markdown conversion, nested reads, append/update payloads."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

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


def _rich_text_piece_text(part: Dict[str, Any]) -> str:
    """Plain string for one Notion rich_text object (API may omit ``plain_text``)."""
    if not part:
        return ""
    text = part.get("plain_text")
    if text is None:
        text = (part.get("text") or {}).get("content")
    return text or ""


def _plain_text(rich_text: Optional[Any]) -> str:
    if rich_text is None:
        return ""
    if isinstance(rich_text, dict):
        return _rich_text_piece_text(rich_text)
    return "".join(_rich_text_piece_text(part) for part in rich_text)


def _inline_code_markdown(text: str) -> str:
    tick = 1
    while f"{'`' * tick}" in text:
        tick += 1
    fence = "`" * tick
    return f"{fence}{text}{fence}"


def _markdown_link(label: str, url: str) -> str:
    """CommonMark-safe link; ``)`` in URL must not close the destination early."""
    if any(c in url for c in ("(", ")")):
        safe = url.replace(")", "%29").replace("(", "%28")
        return f"[{label}]({safe})"
    return f"[{label}]({url})"


def _rich_text_to_markdown(rich_text: Optional[Any]) -> str:
    """Rich text → markdown (inline code/bold/links preserved)."""
    if rich_text is None:
        return ""
    if isinstance(rich_text, dict):
        rich_text = [rich_text]
    out: List[str] = []
    for part in rich_text or []:
        if not isinstance(part, dict):
            continue
        text = _rich_text_piece_text(part)
        if not text:
            continue
        ann = part.get("annotations") or {}
        if ann.get("code"):
            text = _inline_code_markdown(text)
        elif ann.get("bold"):
            text = f"**{text.rstrip()}**"
        if not ann.get("code") and ann.get("italic"):
            text = f"*{text}*"
        if ann.get("strikethrough"):
            text = f"~~{text}~~"
        url = (part.get("text") or {}).get("link", {}) or {}
        if isinstance(url, dict) and url.get("url") and not ann.get("code"):
            text = _markdown_link(text, str(url["url"]))
        out.append(text)
    return "".join(out)


def _escape_table_cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").strip()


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


def rich_text_runs(text: str) -> List[Dict[str, Any]]:
    """Notion rich_text array; chunks long text to stay under API limits."""
    if text == "":
        return []
    parts = [
        {"type": "text", "text": {"content": text[i : i + _TEXT_CHARS]}}
        for i in range(0, len(text), _TEXT_CHARS)
    ]
    return parts[:100]


def paragraphs_from_text(text: str) -> List[Dict[str, Any]]:
    parts = [
        {"type": "text", "text": {"content": text[i : i + _TEXT_CHARS]}}
        for i in range(0, max(len(text), 1), _TEXT_CHARS)
    ] if text != "" else [{"type": "text", "text": {"content": " "}}]
    return [
        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": parts[i : i + 100]}}
        for i in range(0, len(parts), 100)
    ]


def _nested_indent(depth: int, parent_list: bool) -> int:
    """Markdown list nesting: ordered lists need a 3-space continuation indent."""
    if depth <= 0:
        return 0
    indent = 3 * depth if parent_list else 2 * depth
    return min(indent, 3)


def _block_content_indent(btype: str, *, depth: int, under_list: bool) -> int:
    """Avoid 4-space indents that render as fenced code blocks in CommonMark."""
    if btype.startswith("heading"):
        return 0
    if btype == "paragraph":
        return 2 if under_list and depth > 0 else 0
    if depth <= 0:
        return 0
    return _nested_indent(depth, parent_list=under_list or btype == "numbered_list_item")


def _render_block_lines(
    block: Dict[str, Any],
    *,
    list_depth: int,
    nested: bool,
) -> List[str]:
    btype = block.get("type", "")
    data = block.get(btype) or {}
    rich = data.get("rich_text")
    if rich is None and btype in ("image", "video", "file", "pdf"):
        rich = data.get("caption")
    text = _rich_text_to_markdown(rich)
    lines: List[str] = []

    if btype == "table":
        width = data.get("table_width", 0)
        lines.append(f"[table: {width} columns]")
        return lines
    if btype == "table_row":
        cells = data.get("cells") or []
        row = " | ".join(_rich_text_to_markdown(cell) for cell in cells)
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
    elif btype == "paragraph":
        lines.append(text)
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
    under_list: bool = False,
) -> str:
    """Convert block dicts to markdown (no API calls)."""
    if depth == 0 and list_depth == 0:
        _reset_list_state()
    lines: List[str] = []
    for block in blocks:
        btype = block.get("type", "")
        block_lines = _render_block_lines(block, list_depth=list_depth, nested=nested)
        is_list = btype in ("bulleted_list_item", "to_do", "numbered_list_item", "toggle")
        indent = _block_content_indent(
            btype, depth=depth, under_list=under_list or btype == "numbered_list_item"
        )
        for ln in block_lines:
            lines.append(_indent_line(ln, indent) if indent else ln)
        if block.get("has_children") and not nested and btype not in ("child_page", "child_database"):
            indent_n = {"numbered_list_item": 3, "bulleted_list_item": 2, "to_do": 2}.get(btype, 0)
            lines.append(" " * indent_n + f"[nested {btype} content not shown]")
    return "\n\n".join(lines)


def table_rows_to_markdown(rows: Sequence[Dict[str, Any]]) -> str:
    """Render Notion table_row blocks as a GitHub-style markdown table."""
    md_rows: List[str] = []
    width = 0
    for row in rows:
        if row.get("type") != "table_row":
            continue
        cells = row.get("table_row", {}).get("cells") or []
        width = max(width, len(cells))
        text = " | ".join(_escape_table_cell(_rich_text_to_markdown(cell)) for cell in cells)
        md_rows.append(f"| {text} |")
    if not md_rows:
        return ""
    sep = "| " + " | ".join("---" for _ in range(width or md_rows[0].count("|") - 1)) + " |"
    return "\n".join([md_rows[0], sep, *md_rows[1:]])


def fetch_children_paginated(
    request: RequestFn,
    block_id: str,
    *,
    request_budget: List[int],
    max_blocks: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    blocks: List[Dict[str, Any]] = []
    endpoint = f"blocks/{block_id}/children?page_size=100"
    seen_cursors: set[str] = set()
    while request_budget[0] > 0:
        result = request("GET", endpoint, None)
        request_budget[0] -= 1
        if "error" in result:
            return blocks, result["error"]
        blocks.extend(result.get("results", []))
        if max_blocks is not None and len(blocks) >= max_blocks:
            return blocks[:max_blocks], None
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
    budget = [max_requests]
    truncated = False
    api_error: Optional[str] = None

    def walk(parent_id: str, depth: int, list_depth: int, under_list: bool) -> List[str]:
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
            api_error = err
            if children:
                truncated = True
            elif not children:
                return ["[page content unavailable]"]

        parts: List[str] = []
        for block in children:
            btype = block.get("type", "")
            if btype == "table" and block.get("has_children"):
                rows, row_err = fetch_children_paginated(request, block["id"], request_budget=budget)
                if row_err and row_err != "truncated":
                    api_error = row_err
                if row_err == "truncated":
                    truncated = True
                table_md = table_rows_to_markdown(rows)
                if table_md:
                    parts.append(table_md)
                else:
                    width = (block.get("table") or {}).get("table_width") or len(rows)
                    parts.append(f"[table: {width} columns, rows unavailable]")
                continue
            if btype in ("child_page", "child_database"):
                parts.append(
                    blocks_to_markdown(
                        [block], nested=True, depth=depth, list_depth=list_depth, under_list=under_list
                    )
                )
                continue
            head = blocks_to_markdown(
                [block], nested=True, depth=depth, list_depth=list_depth, under_list=under_list
            )
            if head:
                parts.append(head)
            elif block.get("has_children"):
                pass
            elif btype not in ("column_list", "column", "synced_block"):
                fallback = _render_block_lines(block, list_depth=list_depth, nested=True)
                if fallback:
                    parts.append("\n\n".join(fallback))
            if block.get("has_children") and btype not in ("table", "code"):
                if budget[0] <= 0:
                    truncated = True
                    parts.append("[nested content truncated]")
                    continue
                is_list = btype in ("bulleted_list_item", "numbered_list_item", "to_do")
                next_list_depth = list_depth + 1 if is_list else list_depth
                next_depth = depth
                if btype not in ("column_list", "column", "synced_block"):
                    next_depth = depth + 1
                parts.extend(
                    walk(
                        block["id"],
                        next_depth,
                        next_list_depth,
                        under_list or is_list or btype == "numbered_list_item",
                    )
                )
        return parts

    text = "\n\n".join(p for p in walk(root_id, 0, 0, False) if p)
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
    if checked is not None and block_type is None:
        block_type = "to_do"
    if block_type == "to_do" or checked is not None:
        body: Dict[str, Any] = {"to_do": {}}
        if checked is not None:
            body["to_do"]["checked"] = checked
        if text is not None:
            body["to_do"]["rich_text"] = rich_text_runs(text)
        if body["to_do"]:
            return body
    if text is not None:
        return {"paragraph": {"rich_text": rich_text_runs(text)}}
    if checked is not None:
        return {"to_do": {"checked": checked}}
    return {"error": "Provide text and/or checked to update a block"}