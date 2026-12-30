"""NotionTool database queries and page creation (requests is faked)."""

import copy
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools.tools.notion_tool import NotionTool

SPLIT = [{"plain_text": "Launch "}, {"plain_text": "plan"}]  # "plan" is bold


@pytest.fixture
def notion():
    """A tool plus ``replies`` to serve and the ``sent`` request bodies."""
    tool = NotionTool(api_key="x")
    tool.replies, tool.sent = [], []

    def post(url, json, **_):
        tool.sent.append(copy.deepcopy(json))
        reply = MagicMock(status_code=200)
        reply.json.return_value = tool.replies.pop(0)
        return reply

    with patch("requests.post", side_effect=post):
        yield tool


def _rows(start, count, **page):
    return {"results": [{"id": str(i), "properties": {}} for i in range(start, start + count)], **page}


def test_query_reads_past_the_first_100_rows(notion):
    notion.replies = [_rows(0, 100, has_more=True, next_cursor="c1"), _rows(100, 50, has_more=True, next_cursor="c2")]
    rows = notion.query_database("db", filter_obj={"f": 1}, limit=150)
    assert [r["id"] for r in rows] == [str(i) for i in range(150)]
    assert notion.sent == [
        {"filter": {"f": 1}, "page_size": 100},
        {"filter": {"f": 1}, "page_size": 50, "start_cursor": "c1"},
    ]


def test_create_database_takes_types_choices_and_definitions(notion):
    notion.replies = [{"id": "db1", "url": "u"}]
    relation = {"relation": {"database_id": "other", "single_property": {}}}
    out = notion.run(action="create_database", parent_id="p1", title="Tasks",
                     columns={"Due": "date", "Stage": ["To do", "Done"], "Project": relation})
    assert out == {"success": True, "id": "db1", "url": "u"}
    sent = notion.sent[0]
    assert sent["parent"] == {"type": "page_id", "page_id": "p1"}
    assert sent["title"][0]["text"]["content"] == "Tasks"
    assert sent["properties"] == {
        "Due": {"date": {}},
        "Stage": {"select": {"options": [{"name": "To do"}, {"name": "Done"}]}},
        "Project": relation,
        "Name": {"title": {}},
    }


def test_create_database_keeps_the_given_title_column(notion):
    notion.replies = [{"id": "db1"}]
    notion.create_database("p1", "Tasks", {"Task": "title"})
    assert notion.sent[0]["properties"] == {"Task": {"title": {}}}


def test_create_database_does_not_change_the_type_of_a_name_column(notion):
    assert "title column" in notion.create_database("p1", "Tasks", {"Name": "rich_text"})["error"]
    assert notion.sent == []
    notion.replies = [{"id": "db1"}]
    notion.create_database("p1", "Tasks", {"Name": "rich_text", "Task": "title"})
    assert notion.sent[0]["properties"] == {"Name": {"rich_text": {}}, "Task": {"title": {}}}


def test_create_database_needs_a_page_and_a_title(notion):
    assert "parent_id" in notion.create_database("", "Tasks")["error"]
    assert "title" in notion.create_database("p1", "")["error"]
    assert notion.sent == []


def test_a_new_row_takes_property_values(notion):
    notion.replies = [{"id": "r1"}]
    due = {"date": {"start": "2027-01-05"}}
    notion.run(action="create_page", parent_id="db1", parent_type="database", title="Ship", properties={"Due": due})
    properties = notion.sent[0]["properties"]
    assert properties == {"Due": due, "title": {"title": [{"text": {"content": "Ship"}}]}}


def test_a_title_given_by_column_name_is_sent_once(notion):
    notion.replies = [{"id": "r1"}]
    task = {"title": [{"text": {"content": "Ship it"}}]}
    notion.create_page("db1", "Ship", parent_type="database", properties={"Task": task})
    assert notion.sent[0]["properties"] == {"Task": task}


@pytest.mark.parametrize("cursor", [None, "same"])
def test_query_stops_when_the_cursor_does_not_move(notion, cursor):
    notion.replies = [_rows(0, 1, has_more=True, next_cursor=cursor) for _ in range(3)]
    assert len(notion.query_database("db", limit=500)) == (1 if cursor is None else 2)


def test_query_returns_whole_text_and_every_property(notion):
    props = {
        "Name": {"type": "title", "title": SPLIT},
        "Stage": {"type": "status", "status": {"name": "Done"}},
        "Tags": {"type": "multi_select", "multi_select": [{"name": "a"}, {"name": "b"}]},
        "Owner": {"type": "people", "people": [{"name": "Ann"}]},
        "Link": {"type": "url", "url": "https://example.com"},
        "Due": {"type": "date", "date": {"start": "2026-12-25"}},
        "Empty": {"type": "select", "select": None},
    }
    notion.replies = [{"results": [{"id": "r", "url": "u", "properties": props}]}]
    assert notion.query_database("db") == [{
        "id": "r", "url": "u", "Name": "Launch plan", "Stage": "Done", "Tags": ["a", "b"],
        "Owner": ["Ann"], "Link": "https://example.com", "Due": "2026-12-25", "Empty": None,
    }]


def test_a_link_column_named_url_does_not_hide_the_row_link(notion):
    props = {"url": {"type": "url", "url": "https://example.com"}, "id": {"type": "number", "number": 7}}
    notion.replies = [{"results": [{"id": "r", "url": "row", "properties": props}]}]
    assert notion.query_database("db") == [{"id": 7, "url": "row", "userDefined:url": "https://example.com"}]


def test_people_without_a_visible_name_keep_their_id(notion):
    props = {"Owner": {"type": "people", "people": [{"object": "user", "id": "u1"}]}}
    notion.replies = [{"results": [{"id": "r", "url": "u", "properties": props}]}]
    assert notion.query_database("db")[0]["Owner"] == ["u1"]


def test_search_follows_cursor_until_limit(notion):
    notion.replies = [
        {
            "results": [{"object": "page", "id": str(i), "properties": {}} for i in range(100)],
            "has_more": True,
            "next_cursor": "c1",
        },
        {"results": [{"object": "page", "id": "x", "properties": {}}], "has_more": False},
    ]
    hits = notion.search(limit=150)
    assert len(hits) == 101
    assert notion.sent[1]["start_cursor"] == "c1"


def test_search_returns_the_whole_title(notion):
    notion.replies = [{"results": [
        {"object": "page", "id": "p", "properties": {"title": {"type": "title", "title": SPLIT}}},
        {"object": "database", "id": "d", "title": SPLIT},
    ]}]
    assert [r["title"] for r in notion.search("plan")] == ["Launch plan", "Launch plan"]


def test_create_page_splits_long_text(notion):
    # One text object of more than 2,000 characters makes Notion refuse the page.
    notion.replies = [{"id": "new", "url": "u"}]
    content = "word " * 30000
    assert notion.create_page("parent", "Title", content)["success"] is True
    blocks = notion.sent[0]["children"]
    texts = [[part["text"]["content"] for part in b["paragraph"]["rich_text"]] for b in blocks]
    assert "".join("".join(t) for t in texts) == content
    assert max(len(t) for t in texts) <= 100
    assert max(len(part) for t in texts for part in t) <= 2000
