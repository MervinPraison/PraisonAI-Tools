"""Provider set-up of the LLM and vision recipe tools, with fake SDKs."""

import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from praisonai_tools.recipe_tools.llm_tool import LLMTool
from praisonai_tools.recipe_tools.vision_tool import VisionTool

TOOLS = [LLMTool, VisionTool]
KEY_VARS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GOOGLE_API_KEY",
}


@pytest.fixture(autouse=True)
def _no_keys(monkeypatch):
    for var in KEY_VARS.values():
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def sdks(monkeypatch):
    """Replace the three SDKs with fakes and return them by provider."""
    openai, anthropic = ModuleType("openai"), ModuleType("anthropic")
    google, genai = ModuleType("google"), ModuleType("google.generativeai")
    openai.OpenAI = MagicMock()
    anthropic.Anthropic = MagicMock()
    genai.configure, genai.GenerativeModel = MagicMock(), MagicMock()
    google.generativeai = genai
    for module in (openai, anthropic, google, genai):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return {"openai": openai, "anthropic": anthropic, "google": genai}


@pytest.mark.parametrize("tool_class,provider,model", [
    (LLMTool, "openai", "gpt-6-luna"),
    (LLMTool, "anthropic", "claude-haiku-4-5-20251001"),
    (LLMTool, "google", "gemini-3.8-flash"),
    (LLMTool, "ollama", "llama3.2"),
    (LLMTool, "other", "gpt-6-luna"),
    (VisionTool, "openai", "gpt-6-luna"),
    (VisionTool, "anthropic", "claude-haiku-4-5-20251001"),
    (VisionTool, "google", "gemini-3.8-flash"),
    (VisionTool, "ollama", "gpt-6-luna"),
    (VisionTool, "other", "gpt-6-luna"),
])
def test_default_model(tool_class, provider, model):
    assert tool_class(provider=provider.upper()).model == model
    assert tool_class(provider=provider, model="mine").model == "mine"


@pytest.mark.parametrize("tool_class", TOOLS)
@pytest.mark.parametrize("provider,var", KEY_VARS.items())
def test_api_key(monkeypatch, tool_class, provider, var):
    assert tool_class(provider=provider).api_key is None
    monkeypatch.setenv(var, "from-env")
    assert tool_class(provider=provider).api_key == "from-env"
    assert tool_class(provider=provider, api_key="given").api_key == "given"
    assert tool_class(provider="ollama").api_key is None


@pytest.mark.parametrize("tool_class", TOOLS)
@pytest.mark.parametrize("provider,module,dependency", [
    ("openai", "openai", "openai"),
    ("anthropic", "anthropic", "anthropic"),
    ("google", "google.generativeai", "google-generativeai"),
])
def test_check_dependencies(monkeypatch, sdks, tool_class, provider, module, dependency):
    assert tool_class(provider=provider).check_dependencies() == {dependency: True, "api_key": False}
    monkeypatch.setitem(sys.modules, module, None)
    assert tool_class(provider=provider, api_key="k").check_dependencies() == {
        dependency: False, "api_key": True,
    }


def test_check_dependencies_without_an_sdk():
    assert LLMTool(provider="ollama").check_dependencies() == {"api_key": True}
    assert VisionTool(provider="ollama").check_dependencies() == {"api_key": False}
    for tool_class in TOOLS:
        assert tool_class(provider="other").check_dependencies() == {"api_key": False}


@pytest.mark.parametrize("tool_class", TOOLS)
def test_client(sdks, tool_class):
    tool = tool_class(provider="openai", api_key="k")
    client = tool._get_client()
    assert client is sdks["openai"].OpenAI.return_value
    assert tool._get_client() is client
    sdks["openai"].OpenAI.assert_called_once()
    sent = sdks["openai"].OpenAI.call_args.kwargs
    assert sent["api_key"] == "k" and sent.get("base_url") is None

    tool = tool_class(provider="anthropic", api_key="k")
    assert tool._get_client() is sdks["anthropic"].Anthropic.return_value
    sdks["anthropic"].Anthropic.assert_called_once_with(api_key="k")

    tool = tool_class(provider="google", model="m", api_key="k")
    assert tool._get_client() is sdks["google"].GenerativeModel.return_value
    sdks["google"].configure.assert_called_once_with(api_key="k")
    sdks["google"].GenerativeModel.assert_called_once_with("m")

    assert tool_class(provider="other")._get_client() is None


def test_llm_servers(sdks):
    create = sdks["openai"].OpenAI
    LLMTool(api_key="k", base_url="http://gateway/v1")._get_client()
    create.assert_called_once_with(api_key="k", base_url="http://gateway/v1")

    for given, used in ((None, "http://localhost:11434/v1"), ("http://box/v1", "http://box/v1")):
        create.reset_mock()
        tool = LLMTool(provider="ollama", api_key="k", base_url=given)
        assert tool._get_client() is tool._get_client() is create.return_value
        create.assert_called_once_with(api_key="ollama", base_url=used)

    assert VisionTool(provider="ollama")._get_client() is None
