"""Tests for the shared Chat Completions parameter helper."""

import pytest

from praisonai_tools._openai_params import chat_params


@pytest.fixture(autouse=True)
def _no_base_url(monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)


@pytest.mark.parametrize("model", ["gpt-6-luna", "openai/gpt-6-luna", "gpt-6-luna-2026-11-01"])
def test_luna(model):
    assert chat_params(model, max_tokens=10, temperature=0) == {
        "max_completion_tokens": 10, "temperature": 0, "reasoning_effort": "none",
    }
    assert chat_params(model) == {"reasoning_effort": "none"}


@pytest.mark.parametrize("model", [
    "gpt-4o-mini", "gpt-4.1", "llama3.2", "openai/gpt-oss-120b", "o1x", "gpt-50", None,
])
def test_ordinary_models_unchanged(model):
    assert chat_params(model, max_tokens=10, temperature=0.5) == {
        "max_tokens": 10, "temperature": 0.5,
    }
    assert chat_params(model) == {}


@pytest.mark.parametrize("model", ["o3-mini", "gpt-5", "openai/gpt-5.4-mini", "gpt-6.1-sol"])
def test_other_reasoning_models(model, monkeypatch):
    assert chat_params(model, max_tokens=10, temperature=0.5) == {"max_completion_tokens": 10}

    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8000/v1")
    assert chat_params(model, max_tokens=10, temperature=0.5) == {
        "max_tokens": 10, "temperature": 0.5,
    }
