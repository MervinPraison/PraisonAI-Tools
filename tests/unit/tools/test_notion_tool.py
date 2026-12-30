"""Unit tests for NotionTool.get_page_content."""

from unittest.mock import MagicMock, patch

from praisonaiagents import Agent

from praisonai_tools.tools import notion_tool
from praisonai_tools.tools.notion_tool import NotionTool, get_notion_page_content


def _resp(payload, status_code=200):
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status_code
    return resp


def _block(btype, text="", **extra):
    return {"type": btype, btype: {"rich_text": [{"plain_text": text}], **extra}}


def test_requires_page_id():
    assert NotionTool(api_key="x").get_page_content("") == {"error": "page_id is required"}


def _markdown(blocks):
    with patch("requests.get", return_value=_resp({"results": blocks, "has_more": False})):
        return NotionTool(api_key="x").get_page_content("p", include_nested=False)


def test_converts_blocks_to_markdown():
    payload = {
        "results": [
            _block("heading_1", "Title"),
            _block("paragraph", "body"),
            _block("bulleted_list_item", "a"),
            _block("numbered_list_item", "b"),
            _block("to_do", "done", checked=True),
            _block("code", "print(1)", language="python"),
            {"type": "divider", "divider": {}},
        ],
        "has_more": False,
    }
    with patch("requests.get", return_value=_resp(payload)) as get:
        md = NotionTool(api_key="x").get_page_content("page1", include_nested=False)
    assert md == "# Title\n\nbody\n\n- a\n\n1. b\n\n- [x] done\n\n```python\nprint(1)\n```\n\n---"
    assert get.call_args[0][0].endswith("/blocks/page1/children?page_size=100")


def test_follows_pagination():
    pages = [
        _resp({"results": [_block("paragraph", "one")], "has_more": True, "next_cursor": "c2"}),
        _resp({"results": [_block("paragraph", "two")], "has_more": False}),
    ]
    with patch("requests.get", side_effect=pages) as get:
        md = NotionTool(api_key="x").get_page_content("page1", include_nested=False)
    assert md == "one\n\ntwo"
    assert get.call_args_list[1][0][0].endswith("start_cursor=c2")


def test_returns_api_error():
    with patch("requests.get", return_value=_resp({"message": "Not found"}, 404)):
        assert NotionTool(api_key="x").get_page_content("p") == {"error": "Not found"}


def test_run_dispatches_get_page_content():
    tool = NotionTool(api_key="x")
    with patch.object(tool, "get_page_content", return_value="md") as m:
        assert tool.run(action="get_page_content", page_id="p") == "md"
    m.assert_called_once_with(page_id="p")


def test_stops_on_repeated_cursor():
    page = {"results": [_block("paragraph", "x")], "has_more": True, "next_cursor": "same"}
    # Two answers only: a third request would raise StopIteration into the result.
    with patch("requests.get", side_effect=[_resp(page), _resp(page)]) as get:
        md = NotionTool(api_key="x").get_page_content("p", include_nested=False)
    assert get.call_count == 2
    assert md == "x\n\nx\n\n[page content truncated]"


def test_number_of_requests_is_capped(monkeypatch):
    monkeypatch.setattr(notion_tool, "_MAX_CONTENT_REQUESTS", 3)
    pages = [
        _resp({"results": [_block("paragraph", str(i))], "has_more": True, "next_cursor": f"c{i}"})
        for i in range(5)
    ]
    with patch("requests.get", side_effect=pages) as get:
        md = NotionTool(api_key="x").get_page_content("p", include_nested=False)
    assert get.call_count == 3
    assert md == "0\n\n1\n\n2\n\n[page content truncated]"


def test_nested_blocks_are_marked_not_read():
    payload = {
        "results": [
            {**_block("toggle", "Details"), "has_children": True},
            {"type": "column_list", "column_list": {}, "has_children": True},
            _block("paragraph", "after"),
        ],
        "has_more": False,
    }
    with patch("requests.get", return_value=_resp(payload)) as get:
        md = NotionTool(api_key="x").get_page_content("p", include_nested=False)
    assert get.call_count == 1
    assert md == (
        "Details\n\n[nested toggle content not shown]\n\n"
        "[nested column_list content not shown]\n\nafter"
    )


def test_later_lines_stay_in_their_block():
    md = _markdown([
        _block("quote", "one\n\ntwo"),
        _block("bulleted_list_item", "one\ntwo"),
        _block("numbered_list_item", "one\ntwo"),
        _block("to_do", "one\ntwo", checked=True),
        _block("heading_1", "one\ntwo"),
    ])
    assert md == (
        "> one\n> \n> two\n\n- one\n  two\n\n1. one\n   two\n\n- [x] one\n  two\n\n# one two"
    )


def test_code_fence_is_longer_than_fences_inside():
    md = _markdown([_block("code", "```\nx\n```", language="markdown")])
    assert md == "````markdown\n```\nx\n```\n````"


def test_equation_text_is_kept():
    md = _markdown([
        {"type": "equation", "equation": {"expression": "E = mc^2"}},
    ])
    assert md == "$$\nE = mc^2\n$$"


def test_nested_notice_stays_in_its_list_item():
    md = _markdown([
        {**_block("numbered_list_item", "one"), "has_children": True},
        _block("numbered_list_item", "two"),
        {**_block("to_do", "three"), "has_children": True},
    ])
    assert md == (
        "1. one\n\n   [nested numbered_list_item content not shown]\n\n1. two\n\n"
        "- [ ] three\n\n  [nested to_do content not shown]"
    )


def test_child_pages_are_named():
    md = _markdown([
        {"type": "child_page", "child_page": {"title": "Plans"}, "has_children": True},
        {"type": "child_database", "child_database": {"title": "Tasks"}},
    ])
    assert md == "[child page: Plans]\n\n[child database: Tasks]"


def test_helper_reads_page(monkeypatch):
    monkeypatch.setenv("NOTION_API_KEY", "x")
    payload = {"results": [_block("paragraph", "body")], "has_more": False}
    with patch("requests.get", return_value=_resp(payload)):
        assert get_notion_page_content("p") == "body"


def test_helper_schema_through_agent():
    agent = Agent(instructions="Read notes", tools=[get_notion_page_content])
    (tool,) = agent._format_tools_for_completion()
    assert tool["function"]["name"] == "get_notion_page_content"
    params = tool["function"]["parameters"]
    assert {"page_id", "include_nested"} <= set(params["properties"])
    assert params["properties"]["page_id"]["type"] == "string"
    assert params["required"] == ["page_id"]
