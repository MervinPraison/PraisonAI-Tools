"""Whiteboards and sheets of one session or workspace, kept in memory.

Ports logic from PraisonAI #6771; the text matches the ```sheet and ```whiteboard blocks of PraisonAIUI.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

_lock = threading.Lock()
# scope -> {"boards": {}, "books": {}}, the scope used last at the end
_stores: "OrderedDict[str, Dict[str, Dict[str, Any]]]" = OrderedDict()

_CELL = re.compile(r"^([A-Z]+)(\d+)$")
# A quoted text, or a cell with an optional range end
_REFS = re.compile(r'"[^"]*"?|([A-Za-z]+\d+)(?::([A-Za-z]+\d+))?')

MAX_GRID_ROWS = 200
MAX_GRID_COLS = 50
MAX_FORMULA_CHARS = 256
MAX_ITEMS_PER_BOARD = 100
MAX_TABS = 20
MAX_SCOPES = 500
MAX_DOCUMENTS = 50  # of each kind in one scope; the oldest goes first
MAX_CELLS_PER_SET = 500
MAX_FORMULA_READS = 500_000  # cells that the formulas of one tab may read


def resolve_scope(*, session_id: Optional[str] = None, workspace_id: Optional[str] = None) -> str:
    """The scope of one tool. Without an ID the tool gets a scope of its own, which no other tool can read."""
    for value in (session_id, workspace_id, os.getenv("PRAISONAI_STUDIO_SCOPE"), os.getenv("PRAISONAI_SESSION_ID")):
        if value and value.strip():
            return value.strip()
    return _id("own_")


def clear_studio(scope: Optional[str] = None) -> None:
    with _lock:
        if scope is None:
            _stores.clear()
        else:
            _stores.pop(scope, None)


def _bucket(scope: str) -> Dict[str, Dict[str, Any]]:
    with _lock:
        store = _stores.setdefault(scope, {"boards": {}, "books": {}})
        _stores.move_to_end(scope)
        while len(_stores) > MAX_SCOPES:
            _stores.popitem(last=False)
        return store


def _keep(documents: Dict[str, Any], doc: Dict[str, Any]) -> None:
    while len(documents) >= MAX_DOCUMENTS:
        documents.pop(next(iter(documents)))
    documents[doc["id"]] = doc


def _id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:10]


def studio_fence(lang: str, doc: Dict[str, Any]) -> str:
    """Markdown fence for PraisonAIUI fenceRegistry (JSON body only)."""
    body = json.dumps(doc, ensure_ascii=False)
    return f"```{lang}\n{body}\n```"


def _public(kind: str, doc: Dict[str, Any], summary: str) -> Dict[str, Any]:
    return {
        "id": doc["id"],
        "kind": kind,
        "title": doc.get("title") or doc["id"],
        "summary": summary,
        "document": doc,
        "markdown": studio_fence(kind, doc),
        "note": "Include the markdown field verbatim in the assistant reply so the UI renders the studio view.",
    }


# ── whiteboard ────────────────────────────────────────────────────────


def whiteboard_create(
    title: str,
    items: Optional[List[Dict[str, Any]]] = None,
    *,
    scope: str,
) -> Dict[str, Any]:
    raw_items = items or []
    if len(raw_items) > MAX_ITEMS_PER_BOARD:
        raise ValueError(f"whiteboard item limit ({MAX_ITEMS_PER_BOARD}) exceeded")
    normalized = [_normalize_item(raw) for raw in raw_items if isinstance(raw, dict)]
    _check_ids(normalized)
    store = _bucket(scope)
    board = {
        "id": _id("wb_"),
        "title": (title or "Whiteboard").strip() or "Whiteboard",
        "items": normalized,
    }
    with _lock:
        _keep(store["boards"], board)
        doc = json.loads(json.dumps(board))
    return _public("whiteboard", doc, f"{len(doc['items'])} items on '{doc['title']}'")


def whiteboard_add(board_id: str, items: List[Dict[str, Any]], *, scope: str) -> Dict[str, Any]:
    store = _bucket(scope)
    with _lock:
        board = store["boards"].get(board_id)
        if board is None:
            raise KeyError(f"whiteboard not found: {board_id}")
        if len(board["items"]) + len(items or []) > MAX_ITEMS_PER_BOARD:
            raise ValueError(f"whiteboard item limit ({MAX_ITEMS_PER_BOARD}) exceeded")
        new = []
        for raw in items or []:
            if isinstance(raw, dict):
                new.append(_normalize_item(raw))
        _check_ids(board["items"] + new)
        board["items"] += new
        doc = json.loads(json.dumps(board))
    return _public("whiteboard", doc, f"{len(doc['items'])} items on '{doc['title']}'")


def whiteboard_update(board_id: str, item_id: str, *, scope: str, **fields: Any) -> Dict[str, Any]:
    store = _bucket(scope)
    with _lock:
        board = store["boards"].get(board_id)
        if board is None:
            raise KeyError(f"whiteboard not found: {board_id}")
        item = next((i for i in board["items"] if i.get("id") == item_id), None)
        if item is None:
            raise KeyError(f"item not found: {item_id}")
        changed = {name: value for name, value in fields.items() if value is not None}
        if item["type"] == "arrow" and "text" in changed:
            changed["label"] = changed.pop("text")
            item.pop("label", None)
        item_index = board["items"].index(item)
        board["items"][item_index] = _normalize_item({**item, **changed})
        doc = json.loads(json.dumps(board))
    return _public("whiteboard", doc, f"updated {item_id}")


def whiteboard_remove(board_id: str, item_id: str, *, scope: str) -> Dict[str, Any]:
    store = _bucket(scope)
    with _lock:
        board = store["boards"].get(board_id)
        if board is None:
            raise KeyError(f"whiteboard not found: {board_id}")
        board["items"] = [i for i in board["items"] if i.get("id") != item_id]
        doc = json.loads(json.dumps(board))
    return _public("whiteboard", doc, f"removed {item_id}")


def whiteboard_get(board_id: str, *, scope: str) -> Dict[str, Any]:
    store = _bucket(scope)
    with _lock:
        board = store["boards"].get(board_id)
        if board is None:
            raise KeyError(f"whiteboard not found: {board_id}")
        doc = json.loads(json.dumps(board))
    return _public("whiteboard", doc, f"{len(doc['items'])} items")


def _check_ids(items: List[Dict[str, Any]]) -> None:
    ids = [item["id"] for item in items]
    for one in ids:
        if ids.count(one) > 1:
            raise ValueError(f"two items have the id {one}")


def _normalize_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    kind = str(raw.get("type") or raw.get("kind") or "sticky").lower()
    if kind not in {"sticky", "shape", "text", "group", "arrow"}:
        kind = "sticky"
    item: Dict[str, Any] = {
        "id": str(raw.get("id") or _id("it_")),
        "type": kind,
        "text": str(raw.get("text") or raw.get("label") or "")[:2000],
        "x": _num(raw.get("x"), 40),
        "y": _num(raw.get("y"), 40),
        "w": _num(raw.get("w"), 180 if kind != "arrow" else 0),
        "h": _num(raw.get("h"), 110 if kind != "arrow" else 0),
    }
    if raw.get("color"):
        item["color"] = str(raw["color"])[:64]
    if kind == "shape":
        item["shape"] = str(raw.get("shape") or "rect")
    if kind == "arrow":
        item["from"] = str(raw.get("from") or raw.get("from_id") or "")
        item["to"] = str(raw.get("to") or raw.get("to_id") or "")
        label = str(raw.get("label") or raw.get("text") or "").strip()
        if label:
            item["label"] = label[:500]
        item.pop("text", None)
        item.pop("w", None)
        item.pop("h", None)
    return item


def _num(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


# ── sheets ────────────────────────────────────────────────────────────


def sheet_create(title: str, tabs: Optional[List[Dict[str, Any]]] = None, *, scope: str) -> Dict[str, Any]:
    if not tabs:
        tabs = [{"name": "Sheet1", "headers": ["A", "B"], "rows": []}]
    if len(tabs) > MAX_TABS:
        raise ValueError(f"tab limit ({MAX_TABS}) exceeded")
    prepared: List[Tuple[str, List[List[str]]]] = []
    for tab in tabs:
        label = (tab.get("name") or tab.get("title") or "Sheet").strip() or "Sheet"
        grid = _grid_from_spec(tab)
        _validate_grid(grid)
        prepared.append((label, grid))
    store = _bucket(scope)
    book = {"id": _id("sh_"), "title": (title or "Sheet").strip() or "Sheet", "tabs": []}
    with _lock:
        for label, grid in prepared:
            book["tabs"] = [t for t in book["tabs"] if t["name"] != label]
            book["tabs"].append({"name": label, "grid": grid})
        _keep(store["books"], book)
        doc = _display_book(book)
    return _public("sheet", doc, f"{len(doc['tabs'])} tabs")


def sheet_add_tab(book_id: str, name: str, spec: Optional[Dict[str, Any]] = None, *, scope: str) -> Dict[str, Any]:
    spec = spec or {}
    grid = _grid_from_spec(spec)
    _validate_grid(grid)
    store = _bucket(scope)
    with _lock:
        book = store["books"].get(book_id)
        if book is None:
            raise KeyError(f"sheet not found: {book_id}")
        if len(book["tabs"]) >= MAX_TABS and not any(t["name"] == name for t in book["tabs"]):
            raise ValueError(f"tab limit ({MAX_TABS}) exceeded")
        label = (name or "Sheet").strip() or "Sheet"
        book["tabs"] = [t for t in book["tabs"] if t["name"] != label]
        book["tabs"].append({"name": label, "grid": grid})
        doc = _display_book(book)
    return _public("sheet", doc, f"tab '{label}' on '{doc['title']}'")


def sheet_set_cells(book_id: str, tab: str, cells: Dict[str, Any], *, scope: str) -> Dict[str, Any]:
    if len(cells or {}) > MAX_CELLS_PER_SET:
        raise ValueError(f"cell batch limit ({MAX_CELLS_PER_SET}) exceeded")
    store = _bucket(scope)
    with _lock:
        book = store["books"].get(book_id)
        if book is None:
            raise KeyError(f"sheet not found: {book_id}")
        found = next((t for t in book["tabs"] if t["name"] == tab), None)
        if found is None:
            raise KeyError(f"tab not found: {tab}")
        grid: List[List[str]] = found["grid"]
        pending: List[Tuple[int, int, str]] = []
        for addr, value in (cells or {}).items():
            text = "" if value is None else str(value)
            if text.startswith("=") and len(text) > MAX_FORMULA_CHARS:
                raise ValueError(f"formula exceeds {MAX_FORMULA_CHARS} characters")
            col, row = _addr(str(addr))
            pending.append((row, col, text))
        trial = json.loads(json.dumps(grid))
        for row, col, text in pending:
            _ensure(trial, row, col)
            trial[row][col] = text
        _validate_grid(trial)
        for row, col, text in pending:
            _ensure(grid, row, col)
            grid[row][col] = text
        doc = _display_book(book)
    return _public("sheet", doc, f"updated {len(cells or {})} cells on '{tab}'")


def sheet_get(book_id: str, *, scope: str) -> Dict[str, Any]:
    store = _bucket(scope)
    with _lock:
        book = store["books"].get(book_id)
        if book is None:
            raise KeyError(f"sheet not found: {book_id}")
        doc = _display_book(book)
    return _public("sheet", doc, f"{len(doc['tabs'])} tabs")


def _validate_grid(grid: List[List[str]]) -> None:
    if len(grid) > MAX_GRID_ROWS:
        raise ValueError(f"grid exceeds {MAX_GRID_ROWS} rows")
    width = max((len(r) for r in grid), default=0)
    if width > MAX_GRID_COLS:
        raise ValueError(f"grid exceeds {MAX_GRID_COLS} columns")


def _grid_from_spec(spec: Dict[str, Any]) -> List[List[str]]:
    if isinstance(spec.get("cells"), dict):
        grid: List[List[str]] = []
        for addr, value in spec["cells"].items():
            text = "" if value is None else str(value)
            if text.startswith("=") and len(text) > MAX_FORMULA_CHARS:
                raise ValueError(f"formula exceeds {MAX_FORMULA_CHARS} characters")
            col, row = _addr(str(addr))
            _ensure(grid, row, col)
            grid[row][col] = text
        return grid
    headers = [str(h) for h in (spec.get("headers") or spec.get("columns") or [])]
    rows = spec.get("rows") or []
    grid = []
    if headers:
        grid.append(headers)
    for row in rows:
        grid.append(["" if c is None else str(c) for c in row])
    width = max((len(r) for r in grid), default=0)
    for row in grid:
        row.extend([""] * (width - len(row)))
    return grid or [[]]


def _ensure(grid: List[List[str]], row: int, col: int) -> None:
    if row >= MAX_GRID_ROWS or col >= MAX_GRID_COLS:
        raise ValueError("cell address out of bounds")
    while len(grid) <= row:
        width = len(grid[0]) if grid else 0
        grid.append([""] * width)
    width = max(col + 1, max((len(r) for r in grid), default=0))
    for r in grid:
        r.extend([""] * (width - len(r)))


def _addr(addr: str) -> Tuple[int, int]:
    match = _CELL.match(addr.strip().upper())
    if not match:
        raise ValueError(f"not a cell address: {addr}")
    col = 0
    for ch in match.group(1):
        col = col * 26 + (ord(ch) - 64)
    row_num = int(match.group(2))
    if row_num < 1:
        raise ValueError(f"not a cell address: {addr}")
    row = row_num - 1
    if row >= MAX_GRID_ROWS:
        raise ValueError("row out of bounds")
    return col - 1, row


def _display_book(book: Dict[str, Any]) -> Dict[str, Any]:
    tabs = []
    for tab in book["tabs"]:
        grid = json.loads(json.dumps(tab["grid"]))
        values = _evaluate(grid)
        tabs.append({"name": tab["name"], "grid": grid, "values": values})
    return {"id": book["id"], "title": book["title"], "tabs": tabs}


def _evaluate(grid: List[List[str]]) -> List[List[Any]]:
    cache: Dict[Tuple[int, int], Any] = {}
    stack: set[Tuple[int, int]] = set()
    path: List[Tuple[Tuple[int, int], str, Any]] = []
    reads = 0

    def enter(key: Tuple[int, int]) -> None:
        """Store a plain cell, or put a formula on the path with the cells it needs."""
        nonlocal reads
        col, row = key
        raw = grid[row][col] if row < len(grid) and col < len(grid[row]) else ""
        if not isinstance(raw, str) or not raw.startswith("="):
            cache[key] = _literal(raw)
            return
        needed: List[Tuple[int, int]] = []
        try:
            if len(raw) > MAX_FORMULA_CHARS or reads > MAX_FORMULA_READS:
                raise ValueError("formula limit exceeded")
            for start, end in _REFS.findall(raw):
                if start:
                    needed += _range_keys(start, end or start)
            reads += len(needed)
            if reads > MAX_FORMULA_READS:
                raise ValueError("formula limit exceeded")
        except ValueError:
            cache[key] = "#ERR"
            return
        stack.add(key)
        path.append((key, raw, iter(needed)))

    def cell(col: int, row: int) -> Any:
        key = (col, row)
        if key in cache:
            return cache[key]
        if key in stack:
            return "#CYCLE"
        # The needed cells come first, so a long chain of formulas does not nest calls
        enter(key)
        while path:
            current, raw, needed = path[-1]
            missing = next((k for k in needed if k not in cache and k not in stack), None)
            if missing is not None:
                enter(missing)
                continue
            try:
                value = _parse(raw[1:].strip(), cell)
                if isinstance(value, float) and not math.isfinite(value):
                    value = "#ERR"
            except Exception:
                value = "#ERR"
            path.pop()
            stack.discard(current)
            cache[current] = value
        return cache[key]

    height = len(grid)
    width = max((len(r) for r in grid), default=0)
    return [[cell(c, r) for c in range(width)] for r in range(height)]


def _literal(raw: Any) -> Any:
    if raw is None:
        return ""
    text = str(raw)
    if text == "":
        return ""
    try:
        number = float(text) if "." in text else int(text)
        return number if math.isfinite(number) else text
    except (ValueError, OverflowError):
        return text


def _parse(expr: str, cell) -> Any:
    if len(expr) > MAX_FORMULA_CHARS:
        raise ValueError("formula too long")
    pos = 0

    def peek() -> str:
        return expr[pos : pos + 1]

    def skip() -> None:
        nonlocal pos
        while peek() == " ":
            pos += 1

    def parse_expr() -> Any:
        nonlocal pos
        skip()
        value = parse_term()
        while True:
            skip()
            op = peek()
            if op not in {"+", "-"}:
                break
            pos += 1
            right = parse_term()
            value = _arith(value, op, right)
        return value

    def parse_term() -> Any:
        nonlocal pos
        skip()
        value = parse_unary()
        while True:
            skip()
            op = peek()
            if op not in {"*", "/"}:
                break
            pos += 1
            right = parse_unary()
            value = _arith(value, op, right)
        return value

    def parse_unary() -> Any:
        nonlocal pos
        skip()
        if peek() == "-":
            pos += 1
            return _arith(0, "-", parse_unary())
        return parse_primary()

    def parse_primary() -> Any:
        nonlocal pos
        skip()
        if peek() == "(":
            pos += 1
            value = parse_expr()
            skip()
            if peek() != ")":
                raise ValueError("missing )")
            pos += 1
            return value
        if peek() == '"':
            pos += 1
            start = pos
            while pos < len(expr) and expr[pos] != '"':
                pos += 1
            text = expr[start:pos]
            if peek() != '"':
                raise ValueError('missing "')
            pos += 1
            return text
        match = re.match(r"[A-Za-z_][A-Za-z0-9_]*", expr[pos:])
        if match and pos + match.end() < len(expr) and expr[pos + match.end()] == "(":
            name = match.group(0).upper()
            pos += match.end() + 1
            args: List[Any] = []
            skip()
            if peek() != ")":
                while True:
                    args.append(parse_arg())
                    skip()
                    if peek() == ",":
                        pos += 1
                        continue
                    break
            if peek() != ")":
                raise ValueError("missing )")
            pos += 1
            return _call(name, args)
        ref = re.match(r"[A-Za-z]+\d+", expr[pos:])
        if ref:
            pos += ref.end()
            col, row = _addr(ref.group(0))
            return cell(col, row)
        num = re.match(r"\d+(?:\.\d+)?", expr[pos:])
        if num:
            pos += num.end()
            token = num.group(0)
            return float(token) if "." in token else int(token)
        raise ValueError(expr[pos:] or "empty")

    def parse_arg() -> Any:
        nonlocal pos
        skip()
        rng = re.match(r"[A-Za-z]+\d+:[A-Za-z]+\d+", expr[pos:])
        if rng:
            pos += rng.end()
            return _range_values(rng.group(0), cell)
        return parse_expr()

    value = parse_expr()
    skip()
    if pos != len(expr):
        raise ValueError("trailing tokens")
    return value


def _range_keys(start: str, end: str) -> List[Tuple[int, int]]:
    c1, r1 = _addr(start)
    c2, r2 = _addr(end)
    span = (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1)
    if span > MAX_GRID_ROWS * MAX_GRID_COLS:
        raise ValueError("range too large")
    return [
        (col, row)
        for row in range(min(r1, r2), max(r1, r2) + 1)
        for col in range(min(c1, c2), max(c1, c2) + 1)
    ]


def _range_values(token: str, cell) -> List[Any]:
    return [cell(col, row) for col, row in _range_keys(*token.split(":"))]


_SHEET_ERROR_TOKENS = frozenset(
    {"#ERR", "#CYCLE", "#DIV/0", "#VALUE", "#NAME", "#REF"}
)


def _call(name: str, args: List[Any]) -> Any:
    flat: List[Any] = []
    for arg in args:
        if isinstance(arg, list):
            flat.extend(arg)
        else:
            flat.append(arg)
    for value in flat:
        if isinstance(value, str) and value in _SHEET_ERROR_TOKENS:
            return value
    nums = [n for n in (_as_num(v) for v in flat) if n is not None]
    if name == "SUM":
        return sum(nums) if nums else 0
    if name == "AVERAGE":
        return sum(nums) / len(nums) if nums else "#DIV/0"
    if name == "MIN":
        return min(nums) if nums else "#ERR"
    if name == "MAX":
        return max(nums) if nums else "#ERR"
    if name == "COUNT":
        return len(nums)
    return "#NAME"


def _as_num(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        if value.startswith("#"):
            return None
        try:
            number = float(value)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _arith(left: Any, op: str, right: Any) -> Any:
    a = _as_num(left)
    b = _as_num(right)
    if a is None or b is None:
        return "#VALUE"
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        return "#DIV/0" if b == 0 else a / b
    return "#ERR"