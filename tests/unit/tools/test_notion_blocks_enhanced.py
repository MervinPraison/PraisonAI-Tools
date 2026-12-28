"""Notion nested read, search pagination, and block edits (#33)."""

import copy
from unittest.mock import MagicMock, patch

import pytest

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
    out = notion.update_block("b1", text="")
    assert out["success"] is True
    assert notion.sent[0]["paragraph"]["rich_text"] == []


def test_run_update_block_accepts_empty_content():
    tool = NotionTool(api_key="x")
    with patch.object(tool, "update_block", return_value={"success": True}) as m:
        assert tool.run(action="update_block", block_id="b", content="") == {"success": True}
    m.assert_called_once_with(block_id="b", text="", checked=None, block_type=None)


def test_table_rows_are_rendered():
    top = {
        "results": [
            {
                "id": "tbl",
                "type": "table",
                "table": {"table_width": 2},
                "has_children": True,
            },
        ],
        "has_more": False,
    }
    rows = {
        "results": [
            {
                "id": "r1",
                "type": "table_row",
                "table_row": {"cells": [[{"plain_text": "A"}], [{"plain_text": "B"}]]},
            },
        ],
        "has_more": False,
    }
    with patch("requests.get", side_effect=[_resp(top), _resp(rows)]):
        md = NotionTool(api_key="x").get_page_content("p")
    assert "| A | B |" in md
    assert "| --- | --- |" in md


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