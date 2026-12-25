"""What the LLM and vision recipe tools send to Anthropic and Google, with fake clients."""

import contextlib
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from praisonai_tools.recipe_tools.llm_tool import LLMMessage, LLMTool, llm_complete
from praisonai_tools.recipe_tools.vision_tool import VisionTool

HISTORY = [
    LLMMessage(role="system", content="Use short words"),
    LLMMessage(role="user", content="first"),
    LLMMessage(role="assistant", content="answer"),
]
PNG = b"\x89PNG\r\n\x1a\npixels"


class AnthropicMessages:
    """Takes the arguments that the current package takes: no temperature."""

    def create(self, *, model, max_tokens, messages, system=None):
        self.sent = {"model": model, "max_tokens": max_tokens, "messages": messages, "system": system}
        return NS(
            content=[NS(type="thinking", thinking=""), NS(type="text", text="o"), NS(type="text", text="k")],
            model="m-1", stop_reason="end_turn", usage=NS(input_tokens=3, output_tokens=2),
        )

    @contextlib.contextmanager
    def stream(self, *, model, max_tokens, messages, system=None):
        self.sent = {"model": model, "max_tokens": max_tokens, "messages": messages, "system": system}
        yield NS(text_stream=["o", "k"])


class GoogleModels:
    text = "ok"
    reason = "MAX_TOKENS"

    def generate_content(self, *, model, contents, config=None):
        self.sent = {"model": model, "contents": contents, "config": config}
        return NS(
            text=self.text,
            candidates=[NS(finish_reason=NS(name=self.reason))],
            usage_metadata=NS(prompt_token_count=3, candidates_token_count=2,
                              thoughts_token_count=4, total_token_count=9),
        )

    def generate_content_stream(self, *, model, contents, config=None):
        self.sent = {"model": model, "contents": contents, "config": config}
        last = [NS(finish_reason=NS(name="STOP"))]
        return iter([
            NS(text="o", candidates=[NS(finish_reason=None)]),
            NS(text=None, candidates=None, prompt_feedback=None),
            NS(text="k", candidates=last),
        ])


def _tool(cls, provider, **kwargs):
    tool = cls(provider=provider, model="m", api_key="k", **kwargs)
    api = AnthropicMessages() if provider == "anthropic" else GoogleModels()
    tool._client = NS(messages=api, models=api)
    return tool, api


def test_anthropic_complete():
    tool, api = _tool(LLMTool, "anthropic", max_tokens=50)
    response = tool.complete("hi", system="Be brief", messages=HISTORY, seed=7, temperature=0.1)
    assert api.sent == {
        "model": "m", "max_tokens": 50, "system": "Be brief\n\nUse short words",
        "messages": [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "hi"},
        ],
    }
    assert (response.content, response.finish_reason) == ("ok", "end_turn")
    assert response.usage == {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}


def test_anthropic_stream():
    tool, api = _tool(LLMTool, "anthropic", max_tokens=50)
    assert "".join(tool.stream("hi", system="Be brief")) == "ok"
    assert api.sent["system"] == "Be brief"
    assert api.sent["messages"] == [{"role": "user", "content": "hi"}]
    list(tool.stream("hi"))
    assert api.sent["system"] is None


def test_google_complete():
    tool, api = _tool(LLMTool, "google", max_tokens=50, temperature=0.2)
    response = tool.complete(
        "hi", system="Answer in French", messages=HISTORY, json_schema={"a": "string"}, seed=7)
    assert api.sent == {
        "model": "m",
        "contents": [
            {"role": "user", "parts": [{"text": "first"}]},
            {"role": "model", "parts": [{"text": "answer"}]},
            {"role": "user", "parts": [{"text": "hi"}]},
        ],
        "config": {
            "temperature": 0.2, "max_output_tokens": 50, "seed": 7,
            "system_instruction": "Answer in French\n\nUse short words",
            "response_mime_type": "application/json",
        },
    }
    assert (response.content, response.finish_reason) == ("ok", "max_tokens")
    assert response.usage == {"prompt_tokens": 3, "completion_tokens": 6, "total_tokens": 9}


def test_google_without_usage():
    tool, api = _tool(LLMTool, "google")
    api.generate_content = lambda **kwargs: NS(
        text="ok", candidates=[NS(finish_reason=None)], usage_metadata=None)
    response = tool.complete("hi")
    assert (response.content, response.finish_reason, response.usage) == ("ok", "", {})


BLOCKED_ANSWER = NS(text=None, candidates=[NS(finish_reason=NS(name="SAFETY"))], usage_metadata=None)
BLOCKED_PROMPT = NS(
    text=None, candidates=None, usage_metadata=None,
    prompt_feedback=NS(block_reason=NS(name="PROHIBITED_CONTENT")),
)


@pytest.mark.parametrize("blocked,reason", [
    (BLOCKED_ANSWER, "safety"), (BLOCKED_PROMPT, "prohibited_content"),
])
def test_google_blocked_is_an_error(monkeypatch, blocked, reason):
    tool, api = _tool(LLMTool, "google")
    api.generate_content = lambda **kwargs: blocked
    api.generate_content_stream = lambda **kwargs: iter([blocked])
    monkeypatch.setattr(LLMTool, "_get_client", lambda self: tool._client)
    for call in (
        lambda: tool.complete("hi"),
        lambda: list(tool.stream("hi")),
        lambda: llm_complete("hi", provider="google"),
    ):
        with pytest.raises(ValueError, match=reason):
            call()


def test_anthropic_refusal_is_an_error(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(PNG)
    refused = NS(content=[], model="m-1", stop_reason="refusal", usage=NS(input_tokens=3, output_tokens=0))
    for cls, call in (
        (LLMTool, lambda tool: tool.complete("hi")),
        (VisionTool, lambda tool: tool.ask(str(image), "What is this?")),
    ):
        tool, api = _tool(cls, "anthropic")
        api.create = lambda **kwargs: refused
        with pytest.raises(ValueError, match="refusal"):
            call(tool)


@pytest.mark.parametrize("provider", ["anthropic", "google"])
def test_settings_of_one_call_win(provider):
    tool, api = _tool(LLMTool, provider, max_tokens=50)
    for call in (tool.complete, lambda *a, **k: list(tool.stream(*a, **k))):
        call("hi", max_tokens=9, temperature=0)
        sent = api.sent if provider == "anthropic" else api.sent["config"]
        assert sent.get("max_tokens", sent.get("max_output_tokens")) == 9
        assert sent.get("temperature", 0) == 0


def test_google_stream():
    tool, api = _tool(LLMTool, "google")
    assert list(tool.stream("hi", system="Be brief")) == ["o", "k"]
    assert api.sent["config"]["system_instruction"] == "Be brief"


def test_openai_stream_skips_chunk_without_choices():
    tool = LLMTool(api_key="k")
    tool._client = MagicMock()
    tool._client.chat.completions.create.return_value = iter([
        NS(choices=[NS(delta=NS(content="ok"))]), NS(choices=[]),
    ])
    assert list(tool.stream("hi")) == ["ok"]


@pytest.mark.parametrize("name,mime,data", [
    ("a.png", "image/png", PNG),
    ("a.jpg", "image/jpeg", b"\xff\xd8\xff\xe0"),
    ("a.gif", "image/gif", b"GIF89a"),
    ("a.webp", "image/webp", b"RIFF\x04\x00\x00\x00WEBP"),
    ("a.bmp", "image/bmp", b"BM\x00"),
])
def test_google_vision(tmp_path, name, mime, data):
    image = tmp_path / name
    image.write_bytes(data)
    tool, api = _tool(VisionTool, "google", redact_pii=False)
    assert tool.ask(str(image), "What is this?") == "ok"
    assert api.sent["model"] == "m"
    assert api.sent["contents"] == [{"role": "user", "parts": [
        {"text": "What is this?"},
        {"inline_data": {"mime_type": mime, "data": data}},
    ]}]


@pytest.mark.parametrize("data", [b"", b"TOKEN=secret", b"RIFF\x04\x00\x00\x00WAVE"])
def test_google_vision_does_not_send_other_files(tmp_path, data):
    image = tmp_path / "a.png"
    image.write_bytes(data)
    tool, api = _tool(VisionTool, "google")
    with pytest.raises(ValueError, match="Not an image"):
        tool.ask(str(image), "What is this?")
    assert not hasattr(api, "sent")


def test_google_vision_without_text_is_an_error(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(PNG)
    tool, api = _tool(VisionTool, "google")
    api.text = None
    with pytest.raises(ValueError, match="no text"):
        tool.ask(str(image), "What is this?")


def test_anthropic_vision_skips_thinking(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(PNG)
    tool, _ = _tool(VisionTool, "anthropic")
    assert tool.ask(str(image), "What is this?") == "ok"
