"""Messaging tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "SignalTool": [
        "send -> send_message(to, message, media_url, text_mode)",
        "send_typing -> send_typing(to, stop)",
        "send_receipt -> send_read_receipt(to, target_timestamp, receipt_type)",
        "check -> check_connection()",
        "list_groups -> list_groups()",
        "send_reaction -> send_reaction(to, emoji, target_author, target_timestamp, remove)",
    ],
    "TelegramTool": [
        "send_message -> send_message(text, chat_id, parse_mode, disable_notification, reply_to_message_id)",
        "send_photo -> send_photo(photo, chat_id, caption)",
        "get_me -> get_me()",
        "get_updates -> get_updates(limit, offset)",
    ],
    "WhatsAppTool": [
        "send -> send_message(to, message)",
        "send_template -> send_template(to, template, language)",
    ],
    "DiscordTool": [
        "send_webhook -> send_webhook(content, webhook_url, username, embed)",
        "send_message -> send_message(channel_id, content, embed, reply_to)",
        "get_channel -> get_channel(channel_id)",
        "list_guilds -> list_guilds()",
    ],
    "SlackTool": [
        "send -> send_message(channel, text)",
        "reply -> reply_to_thread(channel, text, thread_ts)",
        "list_channels -> list_channels()",
        "history -> get_history(channel, limit, oldest, latest)",
        "users -> list_users()",
    ],
    "iMessageTool": [
        "send -> send_message(to, message, service)",
        "check -> check_availability()",
        "list_chats -> list_chats(limit)",
    ],
    "TwilioTool": [
        "send_sms -> send_sms(to, body)",
        "send_whatsapp -> send_whatsapp(to, body)",
        "make_call -> make_call(to, twiml, url)",
        "get_messages -> get_messages(limit)",
    ],
    "EmailTool": [
        "send -> send(to, subject, body, html, cc, bcc, attachments)",
        "read -> read(folder, limit, unread_only)",
        "search -> search(query, folder, limit)",
    ],
    "ResendTool": [
        "send -> send_email(to, subject, body, from_email)",
    ],
    "AWSSESTool": [
        "send -> send_email(to, subject, body, from_email)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
