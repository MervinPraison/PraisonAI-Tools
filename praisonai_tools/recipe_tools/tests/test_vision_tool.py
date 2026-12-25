"""Tests for Vision Tool: the request sent to OpenAI."""

from unittest.mock import MagicMock

import pytest

from praisonai_tools.recipe_tools.vision_tool import VisionTool


@pytest.mark.parametrize("model,expected", [
    (None, {"model": "gpt-6-luna", "max_completion_tokens": 1000, "reasoning_effort": "none"}),
    ("gpt-4o-mini", {"model": "gpt-4o-mini", "max_tokens": 1000}),
])
def test_openai_request(tmp_path, model, expected):
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    tool = VisionTool(model=model, api_key="fake")
    tool._client = MagicMock()
    create = tool._client.chat.completions.create
    create.return_value.choices = [MagicMock(message=MagicMock(content="a cat"))]

    assert tool.caption(str(image)) == "a cat"

    sent = dict(create.call_args.kwargs)
    content = sent.pop("messages")[0]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert sent == expected


@pytest.mark.parametrize("provider,model", [
    ("anthropic", "claude-haiku-4-5-20251001"),
    ("google", "gemini-3.8-flash"),
])
def test_other_provider_defaults(provider, model):
    assert VisionTool(provider=provider, api_key="fake").model == model
