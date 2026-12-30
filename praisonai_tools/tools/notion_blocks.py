"""Notion blocks as markdown, and the blocks that NotionTool writes."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

Block = Dict[str, Any]

# Notion takes at most 2,000 characters per text object and 100 of those per
# block. Half of that is safe however an emoji is counted.
_TEXT_CHARS = 1000

_MD_PREFIX = {
    "heading_1": "# ",
    "heading_2": "## ",
    "heading_3": "### ",
    "bulleted_list_item": "- ",
    "numbered_list_item": "1. ",
    "to_do": "- ",
    "quote": "> ",
    "callout": "> ",
}
_MEDIA = ("image", "video", "file", "pdf", "audio", "bookmark", "embed")
# Blocks whose text Notion lets a request replace.
TEXT_BLOCKS = ("paragraph", "toggle", "code", *_MD_PREFIX)


def plain_text(rich_text: Optional[Sequence[Dict[str, Any]]]) -> str:
    """Join rich text: Notion splits it wherever the formatting changes."""
    return "".join(part.get("plain_text") or (part.get("text") or {}).get("content") or "" for part in rich_text or [])


def _inline(rich_text: Optional[Sequence[Dict[str, Any]]]) -> str:
    """Rich text as markdown, with its links, code, bold, italic and strikethrough."""
    out = []
    for part in rich_text or []:
        text = plain_text([part])
        words = text.strip()
        if not words:
            out.append(text)
            continue
        style = part.get("annotations") or {}
        if style.get("code"):
            fence = "`" * (max(map(len, re.findall("`+", words)), default=0) + 1)
            pad = " " if words[0] == "`" or words[-1] == "`" else ""
            words = f"{fence}{pad}{words}{pad}{fence}"
        for name, mark in (("italic", "*"), ("bold", "**"), ("strikethrough", "~~")):
            if style.get(name):
                words = f"{mark}{words}{mark}"
        link = part.get("href") or ((part.get("text") or {}).get("link") or {}).get("url")
        if link:
            words = f"[{words}]({link.replace('(', '%28').replace(')', '%29')})"
        # Markdown takes no space between a mark and its word
        start = len(text) - len(text.lstrip())
        out.append(text[:start] + words + text[len(text.rstrip()):])
    return "".join(out)


def _inside(marker: str, text: str) -> str:
    """Prefix *text* so that its later lines stay inside the same block."""
    if marker == "> ":
        return marker + text.replace("\n", "\n> ")
    return marker + re.sub(r"\n(?=[^\n])", "\n" + " " * len(marker), text)


def _table(rows: Sequence[Block]) -> str:
    lines = []
    for row in rows:
        cells = (row.get("table_row") or {}).get("cells") or []
        lines.append("| " + " | ".join(_inline(cell).replace("|", "\\|").replace("\n", " ") for cell in cells) + " |")
        if len(lines) == 1:
            lines.append("| " + " | ".join("---" for _ in cells) + " |")
    return "\n".join(lines)


def to_markdown(block: Block, inside: str = "") -> str:
    """One block as markdown. *inside* is the markdown of the blocks in it."""
    btype = block.get("type", "")
    data = block.get(btype) or {}
    text = _inline(data.get("rich_text"))
    if btype == "code":
        text = plain_text(data.get("rich_text"))
        # Longer than any backtick run inside, so the code cannot end it.
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`{3,}", text))])
        text = f"{fence}{data.get('language', '')}\n{text}\n{fence}"
    elif btype == "equation":
        text = f"$$\n{data.get('expression', '')}\n$$"
    elif btype == "divider":
        text = "---"
    elif btype in ("child_page", "child_database"):
        return f"[{btype.replace('_', ' ')}: {data.get('title', '')}]"
    elif btype in _MEDIA:
        about = " ".join(filter(None, (_inline(data.get("caption")), data.get("url"))))
        text = f"[{btype}: {about}]" if about else f"[{btype}]"
    elif btype == "to_do":
        text = f"[{'x' if data.get('checked') else ' '}] {text}"
    elif btype == "callout":
        text = f"{(data.get('icon') or {}).get('emoji') or ''} {text}".strip()
    elif btype.startswith("heading"):
        # What a heading holds stands below it
        text = _MD_PREFIX.get(btype, "### ") + text.replace("\n", " ")
    body = "\n\n".join(filter(None, (text, inside)))
    marker = "" if btype.startswith("heading") else _MD_PREFIX.get(btype, "")
    return _inside(marker, body) if marker else body


def fetch_children(
    request: Callable[..., Dict[str, Any]], block_id: str, budget: List[int], limit: Optional[int] = None,
) -> Tuple[List[Block], bool, Optional[str]]:
    """The blocks in *block_id*, whether these are all, and an error. Each request takes one from ``budget[0]``."""
    blocks: List[Block] = []
    first = f"blocks/{block_id}/children?page_size=100"
    endpoint, seen = first, set()
    while budget[0] > 0:
        budget[0] -= 1
        result = request("GET", endpoint)
        if "error" in result:
            return blocks, False, result["error"]
        blocks.extend(result.get("results", []))
        if limit is not None and len(blocks) >= limit:
            return blocks[:limit], True, None
        cursor = result.get("next_cursor")
        if not result.get("has_more"):
            return blocks, True, None
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
        endpoint = f"{first}&start_cursor={cursor}"
    return blocks, False, None


def read_markdown(
    request: Callable[..., Dict[str, Any]], root_id: str, max_depth: int, max_requests: int,
) -> Tuple[str, Optional[str]]:
    """The content of a page as markdown, and an error if the page itself could not be read."""
    budget = [max_requests]
    complete = True

    def nested(block: Block, depth: int) -> str:
        nonlocal complete
        btype = block.get("type", "")
        if not block.get("has_children") or btype in ("child_page", "child_database"):
            return ""
        note = f"[nested {btype} content not shown]"
        if depth >= max_depth or budget[0] <= 0:
            return note
        children, whole, error = fetch_children(request, block["id"], budget)
        if error:
            return f"[nested {btype} content not shown: {error}]"
        complete = complete and whole
        if btype == "table":
            return _table(children)
        return "\n\n".join(filter(None, (to_markdown(child, nested(child, depth + 1)) for child in children)))

    blocks, whole, error = fetch_children(request, root_id, budget)
    if error:
        return "", error
    parts = [to_markdown(block, nested(block, 0)) for block in blocks]
    if not (whole and complete):
        parts.append("[page content truncated]")
    return "\n\n".join(filter(None, parts)), None


def text_runs(text: str) -> List[Dict[str, Any]]:
    return [{"type": "text", "text": {"content": text[i:i + _TEXT_CHARS]}} for i in range(0, len(text), _TEXT_CHARS)]


def paragraphs(text: str) -> List[Block]:
    """Split plain text into paragraph blocks that Notion accepts."""
    parts = text_runs(text)
    return [
        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": parts[i:i + 100]}}
        for i in range(0, len(parts), 100)
    ]
