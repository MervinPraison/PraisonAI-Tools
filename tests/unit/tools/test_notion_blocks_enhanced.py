"""Notion nested read, search pagination, and block edits (#33)."""

import copy
from unittest.mock import MagicMock, patch

import pytest
from praisonaiagents import Agent
from praisonaiagents.approval import ApprovalDecision

from praisonai_tools.tools import notion_tool
from praisonai_tools.tools.notion_tool import NotionTool


def _resp(payload, status_code=200):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status_code
    return resp


def _block(btype, text="", block_id="b1", **extra):
    payload = {"id": block_id, "type": btype, btype: {"rich_text": [{"plain_text": text}]}}
    payload.update(extra)
    return payload


def test_nested_toggle_children_are_included():
    top = {"results": [_block("toggle", "Section", block_id="t1", has_children=True)], "has_more": False}
    nested = {"results": [_block("paragraph", "inside")], "has_more": False}

    with patch("requests.get", side_effect=[_resp(top), _resp(nested)]):
        md = NotionTool(api_key="x").get_page_content("page1")
    assert "Section" in md and "inside" in md
    assert "not shown" not in md


def test_update_block_checked_without_block_type(notion):
    notion.replies = [{"id": "b1", "type": "to_do"}]
    out = notion.update_block("b1", checked=True)
    assert out["success"] is True
    assert notion.sent[0]["to_do"]["checked"] is True


def test_update_block_clears_paragraph_text(notion):
    notion.replies = [{"id": "b1", "type": "paragraph"}]
    out = notion.update_block("b1", text="", block_type="paragraph")
    assert out["success"] is True
    assert notion.sent[0]["paragraph"]["rich_text"] == []


def test_run_update_block_accepts_empty_content():
    tool = NotionTool(api_key="x")
    with patch.object(tool, "update_block", return_value={"success": True}) as m:
        assert tool.run(action="update_block", block_id="b", content="") == {"success": True}
    m.assert_called_once_with(block_id="b", text="", checked=None, block_type=None)


def _read(pages, **options):
    """Read the page "root", where *pages* gives the blocks in each block, or an error."""
    def get(url, **_):
        found = pages[url.split("/blocks/")[1].split("/")[0]]
        if isinstance(found, str):
            return _resp({"message": found}, 404)
        return _resp({"results": found, "has_more": False})

    with patch("requests.get", side_effect=get):
        return NotionTool(api_key="x").get_page_content("root", **options)


def _holder(btype, text, block_id):
    return _block(btype, text, block_id, has_children=True)


def test_nested_lists_keep_their_levels():
    md = _read({
        "root": [_holder("numbered_list_item", "one", "a"), _block("numbered_list_item", "two")],
        "a": [_holder("bulleted_list_item", "one.a", "b"), _block("heading_2", "in the item")],
        "b": [_block("paragraph", "deep\nline"), _block("code", "x = 1\n\ny = 2")],
    })
    assert md == (
        "1. one\n\n   - one.a\n\n     deep\n     line\n\n     ```\n     x = 1\n\n     y = 2\n     ```\n\n"
        "   ## in the item\n\n1. two"
    )


def test_blocks_in_a_toggle_or_column_are_not_indented():
    md = _read({
        "root": [_holder("toggle", "More", "t"), {"id": "cl", "type": "column_list", "column_list": {}, "has_children": True}],
        "t": [_holder("toggle", "Inner", "u")], "u": [_block("paragraph", "text")],
        "cl": [{"id": "c", "type": "column", "column": {}, "has_children": True}], "c": [_block("heading_1", "Left")],
    })
    assert md == "More\n\nInner\n\ntext\n\n# Left"


def test_quote_keeps_what_it_holds():
    assert _read({"root": [_holder("quote", "said", "q")], "q": [_block("paragraph", "more")]}) == "> said\n> \n> more"


def test_table_is_a_markdown_table():
    def row(*cells):
        return {"type": "table_row", "table_row": {"cells": [[{"plain_text": cell}] for cell in cells]}}

    table = {"id": "t", "type": "table", "table": {"table_width": 2}, "has_children": True}
    md = _read({"root": [table], "t": [row("a|b", "C:\\temp"), row("1\n2", "3")]})
    assert md == "| a\\|b | C:\\temp |\n| --- | --- |\n| 1 2 | 3 |"


def test_formatting_and_links_are_kept():
    runs = [
        {"plain_text": "Important ", "annotations": {"bold": True}}, {"plain_text": "note "},
        {"plain_text": "a`b", "annotations": {"code": True}}, {"plain_text": " "},
        {"plain_text": "`", "annotations": {"code": True}}, {"plain_text": " "},
        {"plain_text": "site", "href": "https://example.com/a)b"},
    ]
    md = _read({"root": [{"type": "paragraph", "paragraph": {"rich_text": runs}}]})
    assert md == "**Important** note ``a`b`` `` ` `` [site](https://example.com/a%29b)"


def test_media_is_named():
    image = {"type": "image", "image": {"caption": [{"plain_text": "Plan"}]}}
    bookmark = {"type": "bookmark", "bookmark": {"url": "https://example.com", "caption": []}}
    assert _read({"root": [image, bookmark]}) == "[image: Plan]\n\n[bookmark: https://example.com]"


def test_what_was_not_read_is_named(monkeypatch):
    pages = {
        "root": [_holder("toggle", "A", "a"), _holder("toggle", "B", "b"), _block("paragraph", "last")],
        "a": "Not shared", "b": [_block("paragraph", "b text")],
    }
    assert _read(pages) == "A\n\n[nested toggle content not shown: Not shared]\n\nB\n\nb text\n\nlast"
    monkeypatch.setattr(notion_tool, "_MAX_CONTENT_REQUESTS", 2)
    assert _read(pages).endswith("B\n\n[nested toggle content not shown]\n\nlast")
    monkeypatch.setattr(notion_tool, "_MAX_CONTENT_REQUESTS", 50)
    monkeypatch.setattr(notion_tool, "_MAX_DEPTH", 1)
    assert _read({"root": [_holder("toggle", "A", "a")], "a": [_holder("toggle", "In", "c")]}) == (
        "A\n\nIn\n\n[nested toggle content not shown]"
    )


def test_error_of_the_page_itself_is_returned():
    assert _read({"root": "Not shared"}) == {"error": "Not shared"}


def test_block_children_follow_pages_and_stop_at_the_limit():
    first = {"results": [_block("paragraph", str(i)) for i in range(40)], "has_more": True, "next_cursor": "c"}
    with patch("requests.get", side_effect=[_resp(first), _resp(first)]) as get:
        assert len(NotionTool(api_key="x").get_block_children("p", limit=60)) == 60
    assert get.call_count == 2
    with patch("requests.get", side_effect=[_resp(first), _resp({"message": "slow down"}, 429)]):
        assert NotionTool(api_key="x").run(action="get_block_children", page_id="p") == [{"error": "slow down"}]


def test_search_aggregates_past_100():
    first = {
        "results": [{"object": "page", "id": str(i), "properties": {}} for i in range(100)],
        "has_more": True,
        "next_cursor": "c2",
    }
    second = {"results": [{"object": "page", "id": "100", "properties": {}}], "has_more": False}

    with patch("requests.post", side_effect=[_resp(first), _resp(second)]) as post:
        hits = NotionTool(api_key="x").search(limit=101)
    assert len(hits) == 101
    assert post.call_count == 2


def test_search_page_mode_returns_cursor():
    payload = {
        "results": [{"object": "database", "id": "d1", "title": [{"plain_text": "DB"}]}],
        "has_more": True,
        "next_cursor": "cur",
    }
    with patch("requests.post", return_value=_resp(payload)):
        page = NotionTool(api_key="x").search(page=True, limit=50)
    assert page["has_more"] is True
    assert page["next_cursor"] == "cur"
    assert page["results"][0]["type"] == "database"


@pytest.fixture
def notion():
    tool = NotionTool(api_key="x")
    tool.replies, tool.sent = [], []

    def patch_call(url, json=None, **_):
        tool.sent.append(copy.deepcopy(json))
        reply = MagicMock(status_code=200)
        reply.json.return_value = tool.replies.pop(0)
        return reply

    with patch("requests.patch", side_effect=patch_call):
        yield tool


def test_append_blocks_patches_children(notion):
    notion.replies = [{"results": [{"id": "new"}]}]
    out = notion.append_blocks("parent", content="hello")
    assert out["success"] is True
    assert notion.sent[0]["children"][0]["type"] == "paragraph"


def test_update_block_patches_todo(notion):
    notion.replies = [{"id": "b1", "type": "to_do"}]
    out = notion.update_block("b1", checked=True, block_type="to_do")
    assert out["success"] is True
    assert notion.sent[0]["to_do"]["checked"] is True


def test_append_blocks_needs_something(notion):
    assert "error" in notion.append_blocks("parent", content="")
    assert notion.sent == []


def test_update_looks_up_the_type(notion):
    notion.replies = [{"id": "b1", "type": "heading_2"}]
    with patch("requests.get", return_value=_resp({"id": "b1", "type": "heading_2"})):
        assert notion.run(action="update_block", block_id="b1", content="x" * 1500)["success"]
    runs = notion.sent[0]["heading_2"]["rich_text"]
    assert [len(run["text"]["content"]) for run in runs] == [1000, 500]


def test_update_refuses_what_notion_cannot_do(notion):
    with patch("requests.get", return_value=_resp({"id": "b1", "type": "image"})):
        assert "image" in notion.update_block("b1", text="x")["error"]
    assert "to_do" in notion.update_block("b1", checked=True, block_type="paragraph")["error"]
    assert "error" in notion.update_block("b1")
    assert notion.sent == []


def test_update_changes_the_text_of_code(notion):
    notion.replies = [{"id": "b1", "type": "code"}]
    with patch("requests.get", return_value=_resp({"id": "b1", "type": "code"})):
        assert notion.update_block("b1", text="x = 1")["success"]
    # Without a language in the request, Notion keeps the one of the block.
    assert notion.sent == [{"code": {"rich_text": [{"type": "text", "text": {"content": "x = 1"}}]}}]


@pytest.mark.parametrize("name, arguments, level", [
    ("append_notion_blocks", {"block_id": "b", "content": "x"}, "medium"),
    ("update_notion_block", {"block_id": "b", "text": "x"}, "high"),
])
def test_write_helpers_ask_like_the_tool(monkeypatch, name, arguments, level):
    monkeypatch.delenv("PRAISONAI_AUTO_APPROVE", raising=False)
    asked = []

    class Person:
        def request_approval_sync(self, request):
            asked.append(request.risk_level)
            return ApprovalDecision(approved=False, reason="test")

        async def request_approval(self, request):
            return self.request_approval_sync(request)

    agent = Agent(name="a", instructions="x", tools=[getattr(notion_tool, name)], approval=Person())
    with patch.object(NotionTool, "_request") as request:
        assert "denied" in str(agent.execute_tool(name, arguments))
    assert asked == [level]
    request.assert_not_called()


def test_the_model_sees_the_search_and_append_options():
    agent = Agent(name="a", instructions="x", tools=[NotionTool(api_key="x")])
    (tool,) = agent._format_tools_for_completion()
    options = {"limit", "filter_type", "page", "start_cursor", "blocks"}
    assert options <= set(tool["function"]["parameters"]["properties"])


def test_run_hands_the_options_on(notion):
    empty = _resp({"results": [], "has_more": False})
    with patch("requests.post", return_value=empty) as post:
        page = notion.run(action="search", query="q", limit=5, filter_type="page", page=True, start_cursor="c")
        notion.run(action="query_database", database_id="d", limit=7, sorts=[{"property": "Name"}])
    assert page == {"results": [], "next_cursor": None, "has_more": False}
    assert [call.kwargs["json"] for call in post.call_args_list] == [
        {"page_size": 5, "query": "q", "start_cursor": "c", "filter": {"value": "page", "property": "object"}},
        {"page_size": 7, "sorts": [{"property": "Name"}]},
    ]
    found = _resp({"results": [_block("paragraph", str(i)) for i in range(3)], "has_more": False})
    with patch("requests.get", return_value=found):
        assert len(notion.run(action="get_block_children", block_id="b", limit=2)) == 2
    notion.replies = [{"results": []}]
    divider = {"type": "divider", "divider": {}}
    assert notion.run(action="append_blocks", block_id="b", blocks=[divider])["success"]
    assert notion.sent == [{"children": [divider]}]
