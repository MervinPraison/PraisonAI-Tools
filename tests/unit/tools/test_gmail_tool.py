"""Unit tests for GmailTool search, reading and replies (fake Gmail service, no network)."""

import base64
import time
from email import message_from_bytes
from email.policy import default
from unittest.mock import MagicMock

import pytest

import praisonai_tools
from praisonai_tools.tools import gmail_tool
from praisonai_tools.tools.gmail_tool import GmailTool


@pytest.fixture
def gmail():
    tool = GmailTool()
    tool._service = MagicMock()
    return tool, tool._service.users.return_value


def _part(mime_type, text="", filename="", parts=()):
    data = base64.urlsafe_b64encode(text.encode()).decode()
    return {"mimeType": mime_type, "filename": filename, "body": {"data": data} if data else {}, "parts": list(parts)}


def _body(gmail, payload):
    tool, api = gmail
    api.messages.return_value.get.return_value.execute.return_value = {"threadId": "t1", "payload": payload}
    return tool.get_email("m1")["body"]


def _reply(gmail, headers, labels=("INBOX",), **kwargs):
    """Answer an email with these headers; return the result and the message Gmail was given."""
    tool, api = gmail
    api.messages.return_value.get.return_value.execute.return_value = {
        "threadId": "t1", "labelIds": list(labels),
        "payload": {"headers": [{"name": k, "value": v} for k, v in headers.items()]},
    }
    api.drafts.return_value.create.return_value.execute.return_value = {"id": "d1"}
    api.messages.return_value.send.return_value.execute.return_value = {"id": "s1"}
    result = tool.run(action="reply", message_id="m1", body="Thanks, Zoë", **kwargs)
    api.messages.return_value.get.assert_called_once_with(
        userId="me", id="m1", format="metadata",
        metadataHeaders=["From", "Reply-To", "To", "Subject", "Message-ID", "References"])
    if kwargs.get("draft") is False:
        request = api.messages.return_value.send.call_args.kwargs["body"]
        api.drafts.return_value.create.assert_not_called()
    else:
        request = api.drafts.return_value.create.call_args.kwargs["body"]["message"]
        api.messages.return_value.send.assert_not_called()
    assert request["threadId"] == result["thread_id"] == "t1"
    raw = base64.urlsafe_b64decode(request["raw"])
    message = message_from_bytes(raw, policy=default)
    assert message.get_content().strip() == "Thanks, Zoë"
    return result, message, raw


def test_search_action_passes_the_query_once(gmail):
    tool, api = gmail
    api.messages.return_value.list.return_value.execute.return_value = {"messages": []}
    assert tool.run(action="search", query="from:ann", max_results=5) == []
    api.messages.return_value.list.assert_called_once_with(userId="me", q="from:ann", maxResults=5)
    assert tool.run(action="search") == [{"error": "query is required"}]


def test_body_is_found_beside_an_attachment(gmail):
    text = _part("multipart/alternative", parts=[_part("text/plain", "Hi Zoë"), _part("text/html", "<p>Hi</p>")])
    note = _part("text/plain", "attached", filename="note.txt")
    assert _body(gmail, _part("multipart/mixed", parts=[note, text])) == "Hi Zoë"
    assert gmail[0].get_email("m1")["thread_id"] == "t1"


@pytest.mark.parametrize("other", [
    _part("text/plain", "attached", filename="note.txt"),
    _part("message/rfc822", parts=[_part("text/plain", "forwarded")]),
    _part("text/plain", " \r\n"),
])
def test_html_is_used_when_there_is_no_plain_text(gmail, other):
    html = _part("text/html", "<p>Hi</p>")
    assert _body(gmail, _part("multipart/mixed", parts=[other, html])) == "<p>Hi</p>"


@pytest.mark.parametrize("mime_type", ["text/plain", "text/html", "text/calendar"])
def test_body_of_an_email_without_parts(gmail, mime_type):
    assert _body(gmail, _part(mime_type, "Hello")) == "Hello"


def test_body_of_a_single_part_email_with_a_file_name(gmail):
    assert _body(gmail, _part("text/plain", "Hello", filename="note.txt")) == "Hello"


def test_body_without_padding_or_valid_utf8_is_still_read(gmail):
    payload = _part("text/plain")
    payload["body"]["data"] = base64.urlsafe_b64encode(b"caf\xe9").decode().rstrip("=")
    assert _body(gmail, payload) == "caf\ufffd"


def test_reply_is_a_draft_in_the_thread_to_reply_to(gmail):
    result, message, _ = _reply(gmail, {
        "From": "Ann <ann@example.com>", "reply-to": "help@example.com",
        "Subject": "Plan", "Message-Id": "<b@x>", "References": "<0@x>\r\n <a@x>",
    })
    assert result == {"success": True, "thread_id": "t1", "to": "help@example.com", "draft_id": "d1"}
    assert (message["To"], message["Subject"]) == ("help@example.com", "Re: Plan")
    assert (message["In-Reply-To"], message["References"]) == ("<b@x>", "<0@x> <a@x> <b@x>")


def test_reply_is_sent_only_with_draft_false(gmail):
    result, message, _ = _reply(gmail, {"From": "ann@example.com", "Subject": "RE: Plan"}, draft=False)
    assert result == {"success": True, "thread_id": "t1", "to": "ann@example.com", "id": "s1"}
    assert message["Subject"] == "RE: Plan"
    # The original has no Message-ID to point at.
    assert message["In-Reply-To"] is None and message["References"] is None


@pytest.mark.parametrize("draft", [None, 0, "false"])
def test_an_unclear_draft_value_never_sends(gmail, draft):
    assert _reply(gmail, {"From": "ann@example.com"}, draft=draft)[0]["draft_id"] == "d1"


def test_reply_to_an_own_sent_email_goes_to_its_recipient(gmail):
    headers = {"From": "me@example.com", "Reply-To": "me@example.com", "To": "ann@example.com"}
    assert _reply(gmail, headers, labels=["SENT"])[1]["To"] == "ann@example.com"


def test_reply_keeps_the_address_and_long_ids_readable(gmail):
    long_id = f"<{'a' * 120}@example.com>"
    _, message, raw = _reply(gmail, {
        "From": '"Müller, Zoë" <zoe@example.com>', "Subject": "Grüße", "Message-ID": long_id,
        "References": f"{long_id} {long_id}",
    })
    assert message["To"].addresses[0].addr_spec == "zoe@example.com"
    assert message["To"].addresses[0].display_name == "Müller, Zoë"
    assert message["Subject"] == "Re: Grüße"
    assert raw.count(long_id.encode()) == 4  # In-Reply-To, and three in References


@pytest.mark.parametrize("name", ["=?utf-8?q?Al=2C_x=40other.com=2C?=", '"Al, x@other.com,"'])
def test_reply_does_not_take_a_recipient_from_a_display_name(gmail, name):
    result, message, _ = _reply(gmail, {"From": f"{name} <al@example.com>"})
    assert [a.addr_spec for a in message["To"].addresses] == ["al@example.com"]
    assert result["to"] == '"Al, x@other.com," <al@example.com>'


@pytest.mark.parametrize("name", [
    "al@example.com", "x@other.com", "Al x@other.com", "Al: x@other.com", "Al; x@other.com", "[Al]",
    '"' + "Al Very Long Name " * 5 + ', x@other.com, B"',
    "=?utf-8?q?Al=07?=", "=?utf-8?q?Zo=FF?=", "=?utf-8?q?=3D=3Futf-8=3Fq=3FAl=3F=3D?=",
])
def test_reply_uses_the_address_after_an_unusual_name(gmail, name):
    result, message, raw = _reply(gmail, {"From": f"{name} <al@example.com>"}, draft=False)
    assert raw.count(b"To: al@example.com\n") == 1
    assert [a.addr_spec for a in message["To"].addresses] == ["al@example.com"]
    assert result["to"] == str(message["To"]) == "al@example.com"


@pytest.mark.parametrize("to, expected", [
    ("ann@x.com <ann@example.com>, bo@example.com", "ann@example.com, bo@example.com"),
    ("ann@example.com, Bo <bo@example.com>", "ann@example.com, Bo <bo@example.com>"),
    ("<@relay.example:ann@example.com>", "ann@example.com"),
    ("=?utf-8?q?Zo=C3=AB=C2=A0_M?= <zoe@example.com>", "Zoë M <zoe@example.com>"),
    ('Team: Ann <ann@example.com>, "Bo, B" <bo@example.com>;', 'Ann <ann@example.com>, "Bo, B" <bo@example.com>'),
    ('"=?utf-8?q?Zo=C3=AB?=" <zoe@example.com>, Al B. Co. <al@example.com>',
     'Zoë <zoe@example.com>, "Al B. Co." <al@example.com>'),
])
def test_reply_keeps_every_recipient_of_a_list(gmail, to, expected):
    result, message, _ = _reply(gmail, {"To": to}, labels=["SENT"])
    assert result["to"] == str(message["To"]) == expected


def test_reply_to_a_long_list_is_quick_and_has_short_lines(gmail):
    people = [f"p{i}@example.com" for i in range(22)]
    to = ", ".join(f"Al P <{address}>" for address in people)
    start = time.process_time()
    _, message, raw = _reply(gmail, {"To": f"{to}, Bo (Sales) <bo@example.com>"}, labels=["SENT"])
    assert time.process_time() - start < 2
    assert [a.addr_spec for a in message["To"].addresses] == [*people, "bo@example.com"]
    assert max(len(line) for line in raw.splitlines()) <= 78


def test_reply_folds_a_long_subject_even_with_a_long_id(gmail):
    subject = "プロジェクト進捗会議の日程変更についてのお知らせ" * 3
    _, message, raw = _reply(gmail, {
        "From": "ann@example.com", "Subject": subject, "Message-ID": f"<{'a' * 120}@x>"})
    assert message["Subject"] == f"Re: {subject}"
    assert max(len(line) for line in raw.splitlines() if b"=?" in line) <= 78


@pytest.mark.parametrize("subject, expected", [
    ("=?utf-8?q?Re=3A_Gr=C3=BC=C3=9Fe?=", "Re: Grüße"),
    ("=?utf-8?b?UmU6IEdyw7zDn2U=?=", "Re: Grüße"),
    ("=?utf-8?q?Gr=C3=BC=C3=9Fe?=", "Re: Grüße"),
    ("=?utf-8?q?Plan=0D=0ABcc=3A_x=40other.com?=", "Re: Plan Bcc: x@other.com"),
])
def test_reply_decodes_the_subject_before_adding_the_prefix(gmail, subject, expected):
    _, message, _ = _reply(gmail, {"From": "ann@example.com", "Subject": subject})
    assert message["Subject"] == expected
    assert message["Bcc"] is None


def test_reply_errors_are_returned(gmail):
    tool, api = gmail
    assert tool.run(action="reply", message_id="m1") == {"error": "message_id and body are required"}
    assert "error" in tool.reply_email("", "Hi")
    api.messages.return_value.get.assert_not_called()
    get = api.messages.return_value.get.return_value.execute
    for sender in (
        "undisclosed-recipients:;", "", "ann@bücher.example", "Ann", "Al <x@other.com> <al@example.com>",
        "<al@example.com> x@other.com", "al@=?utf-8?q?example.com=2C_x=40other.com?=",
        "ann@example.com, al@=?utf-8?q?example.com=2C_x=40other.com?=",
        "al@example.com=?utf-8?q?=2C?=", "al@example.com\x7f",
        "ann@example.com; Bo <bo@example.com>", "ann@example.com ; Bo <bo@example.com>",
        "cy@example.com, ann@example.com; Bo <bo@example.com>",
    ):
        get.return_value = {"threadId": "t1", "payload": {"headers": [{"name": "From", "value": sender}]}}
        assert "no usable address" in tool.reply_email("m1", "Hi")["error"]
    get.side_effect = RuntimeError("not found")
    assert tool.reply_email("m1", "Hi") == {"error": "not found"}
    api.drafts.return_value.create.assert_not_called()


def test_draft_reply_function_is_exported_and_only_drafts(gmail, monkeypatch):
    tool, api = gmail
    monkeypatch.setattr(gmail_tool, "GmailTool", lambda: tool)
    api.messages.return_value.get.return_value.execute.return_value = {
        "threadId": "t1", "payload": {"headers": [{"name": "From", "value": "ann@example.com"}]}}
    assert praisonai_tools.gmail_draft_reply("m1", "Hi")["success"] is True
    api.drafts.return_value.create.assert_called_once()
    api.messages.return_value.send.assert_not_called()
