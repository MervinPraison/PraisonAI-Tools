"""What DiscordTool sends: the bot token with API calls only, and webhook messages to Discord's hosts."""

from unittest.mock import MagicMock

import pytest
import requests

from praisonai_tools import DiscordTool, send_discord_webhook

TOKEN = "made-up-bot-token"
WEBHOOK = "https://discord.com/api/webhooks/1/made-up-key"


@pytest.fixture
def sent(monkeypatch):
    """The requests the tool makes, as (method, url, headers)."""
    calls = []

    def request(method, url, json=None, headers=None, timeout=None):
        calls.append((method, url, headers))
        return MagicMock(status_code=204)

    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    return calls


@pytest.mark.parametrize("url", [
    WEBHOOK,
    "https://discord.com/api/v10/webhooks/1/made-up-key?wait=true",
    "https://discordapp.com/api/webhooks/1/made-up-key",
    "https://ptb.discord.com/api/webhooks/1/made-up-key",
    "https://canary.discord.com/api/webhooks/1/made-up-key",
    "HTTPS://Discord.com:443/api/webhooks/1/made-up-key",
])
def test_a_webhook_call_has_no_token(sent, url):
    assert DiscordTool().send_webhook("a", webhook_url=url)["success"]
    assert sent == [("POST", url, {"Content-Type": "application/json"})]


@pytest.mark.parametrize("url", [
    "http://discord.com/api/webhooks/1/made-up-key",
    "https://example.com/api/webhooks/1/made-up-key",
    "https://discord.com.example.com/api/webhooks/1/made-up-key",
    "https://examplediscord.com/api/webhooks/1/made-up-key",
    "https://example.discord.com/api/webhooks/1/made-up-key",
    "https://discord.com@example.com/api/webhooks/1/made-up-key",
    "https://example.com\\@discord.com/api/webhooks/1/made-up-key",
    "https://example.com/https://discord.com/api/webhooks/1/made-up-key",
    "https://d\u0131scord.com/api/webhooks/1/made-up-key",
    "https://di\u017fcord.com/api/webhooks/1/made-up-key",
    "https://discord.com:8443/api/webhooks/1/made-up-key",
    "discord.com/api/webhooks/1/made-up-key",
    "http://127.0.0.1:8080/hook",
])
def test_an_address_named_in_a_call_is_on_discord(sent, url):
    for result in (
        DiscordTool().send_webhook("a", webhook_url=url),
        DiscordTool().run(action="send_webhook", content="a", webhook_url=url),
        DiscordTool(webhook_url=WEBHOOK).send_webhook("a", webhook_url=url),
        send_discord_webhook("a", webhook_url=url),
    ):
        assert "https address on discord.com" in result["error"]
        assert "made-up-key" not in result["error"]
    assert sent == []


@pytest.mark.parametrize("configured_by", ["argument", "environment"])
def test_the_configured_address_is_used_as_written(sent, monkeypatch, configured_by):
    relay = "http://relay.internal/discord"
    if configured_by == "environment":
        monkeypatch.setenv("DISCORD_WEBHOOK_URL", relay)
        tool = DiscordTool()
        assert send_discord_webhook("a")["success"]
    else:
        tool = DiscordTool(webhook_url=relay)
        assert tool.send_webhook("a")["success"]
    assert tool.send_webhook("a", webhook_url=relay)["success"]
    assert sent == [("POST", relay, {"Content-Type": "application/json"})] * 2


@pytest.mark.parametrize("call", [
    lambda tool: tool.send_message("1", "a"),
    lambda tool: tool.get_channel("1"),
    lambda tool: tool.list_guilds(),
    lambda tool: tool.get_messages("1"),
], ids=["send_message", "get_channel", "list_guilds", "get_messages"])
def test_api_calls_keep_the_token(sent, call):
    call(DiscordTool())
    ((_, url, headers),) = sent
    assert url.startswith("https://discord.com/api/v10/")
    assert headers["Authorization"] == f"Bot {TOKEN}"
