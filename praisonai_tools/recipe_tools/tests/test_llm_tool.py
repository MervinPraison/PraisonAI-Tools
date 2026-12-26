"""Tests for LLM Tool."""

import os
import pytest

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from types import SimpleNamespace
from unittest.mock import MagicMock

from llm_tool import LLMTool, LLMResponse, llm_complete


def _mock_client(tool, content="ok"):
    """Give the tool a fake OpenAI client and return its ``create`` mock."""
    client = MagicMock()
    chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content))])
    client.chat.completions.create.side_effect = lambda **kw: (
        iter([chunk]) if kw.get("stream") else MagicMock(
            choices=[MagicMock(message=MagicMock(content=content))]
        )
    )
    tool._client = client
    return client.chat.completions.create


class TestOpenAIRequest:
    """The parameters sent to the Chat Completions API."""

    LUNA = {"temperature": 0.2, "max_completion_tokens": 50, "reasoning_effort": "none"}
    CLASSIC = {"temperature": 0.2, "max_tokens": 50}

    @pytest.fixture(autouse=True)
    def _no_base_url(self, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)

    @pytest.mark.parametrize("kwargs,expected", [
        ({}, LUNA),
        ({"model": "openai/gpt-6-luna", "base_url": "http://gateway/v1"}, LUNA),
        ({"model": "gpt-4o-mini"}, CLASSIC),
        ({"model": "gpt-5.4"}, {"max_completion_tokens": 50}),
        ({"model": "gpt-5.4", "base_url": "http://localhost:8000/v1"}, CLASSIC),
        ({"model": "my-model", "base_url": "http://localhost:8000/v1"}, CLASSIC),
        ({"provider": "ollama"}, CLASSIC),
    ])
    def test_complete_and_stream(self, kwargs, expected):
        tool = LLMTool(api_key="fake", temperature=0.2, max_tokens=50, **kwargs)
        create = _mock_client(tool)

        assert tool.complete("hi").content == "ok"
        assert create.call_args.kwargs == {
            "model": tool.model, "messages": [{"role": "user", "content": "hi"}], **expected,
        }

        assert list(tool.stream("hi")) == ["ok"]
        assert create.call_args.kwargs == {
            "model": tool.model, "messages": [{"role": "user", "content": "hi"}],
            "stream": True, **expected,
        }

    def test_json_mode_and_seed(self):
        tool = LLMTool(api_key="fake", temperature=0.2, max_tokens=50)
        create = _mock_client(tool, content='{"a": 1}')

        assert tool.extract_json("x", {"a": "number"}) == {"a": 1}
        sent = create.call_args.kwargs
        assert sent["response_format"] == {"type": "json_object"}
        assert self.LUNA.items() <= sent.items()

        tool.complete("x", seed=7)
        assert create.call_args.kwargs["seed"] == 7


class TestLLMTool:
    """Test LLMTool class."""
    
    def test_init_default(self):
        """Test default initialization."""
        tool = LLMTool()
        assert tool.provider == "openai"
        assert tool.model == "gpt-6-luna"
        assert tool.temperature == 0.7
        assert tool.max_tokens == 4096
    
    def test_init_custom(self):
        """Test custom initialization."""
        tool = LLMTool(
            provider="anthropic",
            model="claude-3-haiku",
            temperature=0.5,
            max_tokens=2048,
        )
        assert tool.provider == "anthropic"
        assert tool.model == "claude-3-haiku"
        assert tool.temperature == 0.5
        assert tool.max_tokens == 2048
    
    def test_default_model(self):
        """Test default model selection."""
        openai_tool = LLMTool(provider="openai")
        assert openai_tool.model == "gpt-6-luna"
        
        anthropic_tool = LLMTool(provider="anthropic")
        assert anthropic_tool.model == "claude-haiku-4-5-20251001"
        
        google_tool = LLMTool(provider="google")
        assert google_tool.model == "gemini-3.8-flash"
    
    def test_check_dependencies_openai(self):
        """Test dependency check for OpenAI."""
        tool = LLMTool(provider="openai")
        deps = tool.check_dependencies()
        assert "openai" in deps
        assert "api_key" in deps
    
    @pytest.mark.live
    @pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
    def test_complete_openai(self):
        """Test completion with OpenAI."""
        tool = LLMTool(provider="openai")
        response = tool.complete("Say 'test' and nothing else", max_tokens=10)
        
        assert response.success
        assert response.content
        assert response.model
        assert response.provider == "openai"
        assert response.usage
    
    @pytest.mark.live
    @pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
    def test_complete_with_system(self):
        """Test completion with system message."""
        tool = LLMTool(provider="openai")
        response = tool.complete(
            "What are you?",
            system="You are a helpful robot. Always respond with 'I am a robot.'",
            max_tokens=20,
        )
        
        assert response.success
        assert "robot" in response.content.lower()
    
    @pytest.mark.live
    @pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
    def test_extract_json(self):
        """Test JSON extraction."""
        tool = LLMTool(provider="openai")
        schema = {"name": "string", "age": "number"}
        
        result = tool.extract_json(
            "Extract: John is 30 years old",
            schema=schema,
        )
        
        assert isinstance(result, dict)
        assert "name" in result or "age" in result


class TestLLMResponse:
    """Test LLMResponse dataclass."""
    
    def test_response_creation(self):
        """Test response creation."""
        response = LLMResponse(
            success=True,
            content="Hello",
            model="gpt-4o-mini",
            provider="openai",
            usage={"total_tokens": 10},
            finish_reason="stop",
        )
        
        assert response.success
        assert response.content == "Hello"
        assert response.model == "gpt-4o-mini"
        assert response.provider == "openai"
        assert response.usage["total_tokens"] == 10


class TestConvenienceFunctions:
    """Test convenience functions."""
    
    @pytest.mark.live
    @pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
    def test_llm_complete(self):
        """Test llm_complete function."""
        result = llm_complete("Say 'hello'", max_tokens=10)
        assert isinstance(result, str)
        assert len(result) > 0
