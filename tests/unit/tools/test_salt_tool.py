"""Offline contract tests for reading Salt cards."""

from unittest.mock import MagicMock, patch

import pytest
import requests

from praisonai_tools import SaltTool, list_tools


def _response(status, payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = status
    response.iter_content.return_value = iter((payload,))
    return response


def test_reads_card_and_interactions():
    response = _response(200, b'{"id":42,"interactions":[{"action_id":"approve"}]}')
    with patch("requests.get", return_value=response) as get:
        result = SaltTool(api_key="fixture").run(card_id=42, after="10")
    assert result == {"id": 42, "interactions": [{"action_id": "approve"}]}
    get.assert_called_once_with(
        "https://saltapp.ai/api/v1/cards/42",
        headers={"api-key": "fixture"},
        params={"after": "10"},
        timeout=30,
        allow_redirects=False,
        stream=True,
    )


def test_requires_id_and_key(monkeypatch):
    monkeypatch.delenv("SALT_API_KEY", raising=False)
    assert SaltTool(api_key="fixture").run(card_id="") == {"error": "card_id is required"}
    assert SaltTool().run(card_id=42) == {"error": "SALT_API_KEY is required"}


@pytest.mark.parametrize("status", [302, 404])
def test_provider_errors_do_not_echo_response(status):
    with patch("requests.get", return_value=_response(status, b"provider detail")):
        assert SaltTool(api_key="fixture").read_card(42) == {
            "error": f"Salt API returned HTTP {status}"
        }


def test_bad_payload_and_network_error():
    tool = SaltTool(api_key="fixture")
    with patch("requests.get", return_value=_response(200, b"[{}]")):
        assert tool.read_card(42) == {"error": "Invalid Salt card response"}
    with patch("requests.get", side_effect=requests.Timeout):
        assert tool.read_card(42) == {"error": "Salt request failed"}


def test_response_is_bounded(monkeypatch):
    monkeypatch.setattr("praisonai_tools.tools.salt_tool.MAX_CARD_BYTES", 4)
    with patch("requests.get", return_value=_response(200, b'{"id":42}')):
        assert SaltTool(api_key="fixture").read_card(42) == {
            "error": "Salt card response exceeds the size limit"
        }


def test_optional_extra_is_discoverable():
    assert next(entry for entry in list_tools() if entry.name == "SaltTool").extras == ("salt",)
