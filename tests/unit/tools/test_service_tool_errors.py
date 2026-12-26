"""A request that a service refused is an error, not an empty result. No network is used."""

import json

import pytest
import requests

from praisonai_tools import (
    AirflowTool,
    BitbucketTool,
    CalComTool,
    ClickUpTool,
    ConfluenceTool,
    HackerNewsTool,
    LinearTool,
    ShopifyTool,
    SignalTool,
    TrelloTool,
    WebexTool,
)


@pytest.fixture
def answer(monkeypatch):
    """Let requests get these replies, the last one for all further requests. Returns the requests."""
    sent = []

    def set_replies(*replies):
        waiting = list(replies)

        def send(self, request, **kwargs):
            sent.append(request)
            status, body = waiting.pop(0) if len(waiting) > 1 else waiting[0]
            reply = requests.Response()
            reply.status_code = status
            reply._content = body if isinstance(body, bytes) else json.dumps(body).encode()
            return reply

        monkeypatch.setattr(requests.Session, "send", send)
        return sent

    return set_replies


linear = LinearTool(api_key="k")
shopify = ShopifyTool(shop_url="shop.example", access_token="k")
webex = WebexTool(access_token="k")
clickup = ClickUpTool(api_key="k")
airflow = AirflowTool(host="http://airflow.example", username="u", password="p")
calcom = CalComTool(api_key="KEY")
confluence = ConfluenceTool(url="https://wiki.example", username="u", api_token="k")
bitbucket = BitbucketTool(username="u", app_password="k")
trello = TrelloTool(api_key="KEY", token="TOKEN")
hackernews = HackerNewsTool()
signal = SignalTool(base_url="http://signal.example", account="+4912345")

LISTS = {
    "linear-issues": lambda: linear.list_issues(),
    "linear-teams": lambda: linear.list_teams(),
    "linear-cycles": lambda: linear.list_cycles("1"),
    "linear-states": lambda: linear.list_issue_states("1"),
    "shopify-products": lambda: shopify.list_products(),
    "shopify-orders": lambda: shopify.list_orders(),
    "webex-rooms": lambda: webex.list_rooms(),
    "webex-meetings": lambda: webex.list_meetings(),
    "clickup-tasks": lambda: clickup.list_tasks("1"),
    "clickup-spaces": lambda: clickup.list_spaces("1"),
    "airflow-dags": lambda: airflow.list_dags(),
    "calcom-bookings": lambda: calcom.list_bookings(),
    "calcom-event-types": lambda: calcom.list_event_types(),
    "confluence-search": lambda: confluence.search("x"),
    "confluence-spaces": lambda: confluence.list_spaces(),
    "bitbucket-repos": lambda: bitbucket.list_repos("w"),
    "bitbucket-prs": lambda: bitbucket.list_prs("w", "r"),
    "trello-boards": lambda: trello.list_boards(),
    "trello-lists": lambda: trello.list_lists("1"),
    "trello-cards": lambda: trello.list_cards("1"),
    "hackernews-top": lambda: hackernews.get_top_stories(),
    "hackernews-new": lambda: hackernews.get_new_stories(),
    "hackernews-best": lambda: hackernews.get_best_stories(),
    "hackernews-comments": lambda: hackernews.get_comments(1),
    "signal-groups": lambda: signal.list_groups(),
}
SINGLE = {
    "linear-get": lambda: linear.get_issue("1"),
    "linear-create": lambda: linear.create_issue("t", team_id="1"),
    "linear-update": lambda: linear.update_issue("1", title="t"),
    "linear-comment": lambda: linear.add_comment("1", "b"),
    "shopify-product": lambda: shopify.get_product("1"),
    "shopify-order": lambda: shopify.get_order("1"),
    "webex-send": lambda: webex.send_message(room_id="1", text="t"),
    "webex-meeting": lambda: webex.create_meeting("t", "a", "b"),
    "clickup-create": lambda: clickup.create_task("1", "n"),
    "clickup-get": lambda: clickup.get_task("1"),
    "airflow-get": lambda: airflow.get_dag("1"),
    "airflow-trigger": lambda: airflow.trigger_dag("1"),
    "airflow-pause": lambda: airflow.pause_dag("1"),
    "calcom-availability": lambda: calcom.get_availability("u", "a", "b"),
    "confluence-get": lambda: confluence.get_page("1"),
    "confluence-create": lambda: confluence.create_page("S", "t", "c"),
    "bitbucket-repo": lambda: bitbucket.get_repo("w", "r"),
    "trello-board": lambda: trello.get_board("1"),
    "trello-create": lambda: trello.create_card("1", "n"),
    "trello-card": lambda: trello.get_card("1"),
    "hackernews-story": lambda: hackernews.get_story(1),
    "signal-send": lambda: signal.send_message("+49", "hi"),
    "signal-typing": lambda: signal.send_typing("+49"),
}


@pytest.mark.parametrize("call", LISTS.values(), ids=LISTS.keys())
def test_a_refused_list_is_an_error(answer, call):
    answer((401, {"message": "Unauthorized"}))
    [result] = call()
    assert result["status_code"] == 401
    assert result["error"].endswith("request failed (HTTP 401): Unauthorized")

    answer((500, b"<html></html>"))
    [result] = call()
    assert result["status_code"] == 500


@pytest.mark.parametrize("call", SINGLE.values(), ids=SINGLE.keys())
def test_a_refused_request_is_an_error(answer, call):
    answer((401, {"message": "Unauthorized"}))
    result = call()
    assert result["status_code"] == 401
    assert "success" not in result

    answer((500, b"<html></html>"))
    assert call()["status_code"] == 500


@pytest.mark.parametrize("call", [
    lambda: TrelloTool(api_key="LONG-KEY", token="t0").get_card("1"),
    lambda: CalComTool(api_key="LONG-KEY").get_availability("u", "a", "b"),
    lambda: LinearTool(api_key="LONG-KEY").get_issue("1"),
    lambda: ShopifyTool(shop_url="shop.example", access_token="LONG-KEY").get_order("1"),
], ids=["trello", "calcom", "linear", "shopify"])
def test_a_long_reason_is_cleaned_before_it_is_shortened(answer, call):
    answer((404, {"message": "x" * 297 + "LONG-KEY"}))
    assert call()["error"].endswith("x***")


@pytest.mark.parametrize("call, body", [
    (LISTS["linear-issues"], {"data": {"issues": {"nodes": []}}}),
    (LISTS["shopify-orders"], {"orders": []}),
    (LISTS["webex-rooms"], {"items": []}),
    (LISTS["clickup-tasks"], {"tasks": []}),
    (LISTS["airflow-dags"], {"dags": []}),
    (LISTS["calcom-bookings"], {"bookings": []}),
    (LISTS["confluence-search"], {"results": []}),
    (LISTS["bitbucket-repos"], {"values": []}),
    (LISTS["trello-boards"], []),
    (LISTS["hackernews-top"], []),
    (LISTS["signal-groups"], {"jsonrpc": "2.0", "result": []}),
])
def test_an_empty_list_stays_an_empty_list(answer, call, body):
    answer((200, body))
    assert call() == []


def test_linear_reports_a_failed_query(answer):
    """GraphQL answers 200 with "errors", and "data" is null."""
    answer((200, {"errors": [{"message": "Entity not found"}], "data": None}))
    assert linear.get_issue("1") == {"error": "Linear: Entity not found"}
    assert linear.list_issues() == [{"error": "Linear: Entity not found"}]


    answer((200, {"errors": [{"message": "a"}, {"extensions": {}}], "data": {"issue": None}}))
    assert linear.get_issue("1") == {"error": "Linear: a; unknown error"}


def test_linear_keeps_a_partial_answer(answer):
    """An issue that was created must not look like a failure, or an agent creates it again."""
    failed_field = {"errors": [{"message": "Internal"}]}
    answer((200, {**failed_field, "data": {"issueCreate": {"success": True, "issue": None}}}))
    assert linear.create_issue("t", team_id="1") == {"success": True, "id": None}
    answer((200, {**failed_field, "data": {"issues": {"nodes": [{"id": "1", "title": "t", "state": None}]}}}))
    [issue] = linear.list_issues()
    assert (issue["id"], issue["state"]) == ("1", None)
    answer((200, {"data": {"issue": None}}))
    assert linear.get_issue("1") == {"error": "Issue 1 not found"}


def test_calcom_sends_the_key_as_a_parameter_of_its_own(answer):
    sent = answer((200, {"busy": []}))
    assert calcom.get_availability("ada", "2026-01-01", "2026-01-02") == {"busy": []}
    assert sent[0].url.endswith("/availability?username=ada&dateFrom=2026-01-01&dateTo=2026-01-02&apiKey=KEY")


STORY = {"id": 1, "title": "T", "url": "u", "score": 5, "by": "ada", "type": "story"}
ROW = {"id": 1, "title": "T", "url": "u", "score": 5, "by": "ada"}


def test_hackernews_stories(answer):
    answer((200, [1]), (200, STORY))
    assert hackernews.get_top_stories() == [{**ROW, "descendants": 0}]
    answer((200, [1]), (200, STORY))
    assert hackernews.get_new_stories() == [ROW]
    answer((200, [1]), (200, STORY))
    assert hackernews.get_best_stories() == [ROW]


def test_hackernews_limit_and_address(answer):
    for read, name in [
        (hackernews.get_top_stories, "topstories"),
        (hackernews.get_new_stories, "newstories"),
        (hackernews.get_best_stories, "beststories"),
    ]:
        sent = answer((200, [1, 2, 3]), (200, STORY))
        sent.clear()
        assert len(read(limit=2)) == 2
        assert len(sent) == 3 and sent[0].url.endswith(f"/{name}.json")


def test_hackernews_unusual_lists(answer):
    answer((200, {"x": 1}))
    assert hackernews.get_new_stories() == [{"error": "Hacker News sent an unexpected reply"}]
    answer((200, None))
    assert hackernews.get_new_stories() == []


def test_hackernews_comments(answer):
    comment = {"id": 2, "type": "comment", "by": "ada", "text": "Hi", "time": 5}
    row = {"id": 2, "by": "ada", "text": "Hi", "time": 5}
    story = (200, {**STORY, "kids": [2, 3]})
    answer(story, (200, comment), (500, b""))
    assert hackernews.get_comments(1) == [row]
    answer(story, (429, b""))
    [result] = hackernews.get_comments(1)
    assert result["status_code"] == 429
    answer(story, (200, {"id": 2, "type": "comment", "deleted": True}))
    assert hackernews.get_comments(1) == []


@pytest.mark.parametrize("read", ["get_top_stories", "get_new_stories", "get_best_stories"])
def test_hackernews_leaves_out_a_story_it_cannot_read(answer, read):
    deleted = {"id": 9, "type": "story", "deleted": True}
    answer((200, [7, 9, 8, 1]), (200, None), (200, deleted), (500, b""), (200, STORY))
    [story] = getattr(hackernews, read)()
    assert story["id"] == 1

    answer((200, [7, 8]), (500, b""))
    [result] = getattr(hackernews, read)()
    assert result["status_code"] == 500


def test_hackernews_story_that_does_not_exist(answer):
    answer((200, None))
    assert hackernews.get_story(7) == {"error": "Story 7 not found"}
    assert hackernews.get_comments(7) == [{"error": "Story 7 not found"}]
    answer((200, {"id": 7, "type": "story", "deleted": True}))
    assert hackernews.get_story(7) == {"error": "Story 7 not found"}


def test_signal_success_without_a_body(answer):
    answer((201, b""))
    assert signal.send_message("+49", "hi")["success"] is True
    answer((200, b""))
    assert signal.check_connection() == {"ok": True, "status": "connected"}
    answer((200, {"jsonrpc": "2.0", "result": None}))
    assert signal.send_typing("+49") == {"success": True}


def test_signal_check_reports_a_refusal(answer):
    answer((401, {"message": "Unauthorized"}))
    assert signal.check_connection() == {"ok": False, "error": "Signal request failed (HTTP 401): Unauthorized"}


def test_signal_reports_an_rpc_error(answer):
    answer((200, {"jsonrpc": "2.0", "error": {"code": -1, "message": "Unknown group"}}))
    assert signal.send_message("group:x", "hi") == {"error": "Signal RPC -1: Unknown group"}
