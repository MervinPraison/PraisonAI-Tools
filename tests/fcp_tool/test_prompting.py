"""Tests for the request that generate_edit_intent sends."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from praisonai_tools.fcp_tool import cli, prompting


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    fake = MagicMock()
    fake.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))]
    )
    with patch.object(prompting, "_get_openai_client", return_value=fake):
        yield fake


def _request(client):
    client.chat.completions.create.assert_called_once()
    request = dict(client.chat.completions.create.call_args.kwargs)
    # JSON mode is refused unless a message mentions JSON.
    assert "JSON" in request.pop("messages")[0]["content"]
    return request


def test_default_model_request(client, tmp_path):
    clip = tmp_path / "a.mov"
    clip.touch()
    intent, _ = prompting.generate_edit_intent("join", [str(clip)])
    assert len(intent.assets) == 1
    assert _request(client) == {
        "model": "gpt-6-luna",
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
        "reasoning_effort": "none",
    }


def test_cli_default_model_request(client, tmp_path):
    clip = tmp_path / "a.mov"
    clip.touch()
    assert cli.main(["autoedit", "-i", "join", "-m", str(clip), "--dry-run"]) == 0
    assert _request(client)["model"] == "gpt-6-luna"


@pytest.mark.parametrize("model", ["gpt-4o", "gpt-5.4"])
def test_other_model_request_is_unchanged(client, tmp_path, model):
    clip = tmp_path / "a.mov"
    clip.touch()
    prompting.generate_edit_intent("join", [str(clip)], model=model)
    assert _request(client) == {
        "model": model,
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
    }
