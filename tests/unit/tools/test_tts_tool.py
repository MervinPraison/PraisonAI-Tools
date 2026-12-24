"""Tests for TTSTool with the real OpenAI SDK on a fake transport."""

import base64
import functools
import json

import httpx
import openai
import pytest

from praisonai_tools.tools.tts_tool import TTSTool, text_to_speech


@pytest.fixture
def server(monkeypatch):
    """Stand in for the API: records requests as (url, body) and answers with audio."""
    calls = []
    choice = {
        "index": 0,
        "finish_reason": "stop",
        "message": {
            "role": "assistant",
            "content": None,
            "refusal": None,
            "audio": {
                "id": "a", "expires_at": 0, "transcript": "Hello",
                "data": base64.b64encode(b"chat-audio").decode(),
            },
        },
    }

    def handle(request):
        calls.append((str(request.url), json.loads(request.content)))
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(200, content=b"speech-audio")
        return httpx.Response(200, json={
            "id": "c", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [choice],
        })

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(openai, "OpenAI", functools.partial(openai.OpenAI, http_client=client))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    return type("Server", (), {"calls": calls, "choice": choice})


def test_default_uses_chat_completions(server, tmp_path):
    path = tmp_path / "new" / "out.mp3"
    result = text_to_speech("Hello", voice="nova", output_path=str(path))
    assert result["success"] and result["model"] == "gpt-audio-1.5"
    assert path.read_bytes() == b"chat-audio"
    (url, body), = server.calls
    assert url == "https://api.openai.com/v1/chat/completions"
    assert body["model"] == "gpt-audio-1.5"
    assert body["modalities"] == ["text", "audio"]
    assert body["audio"] == {"voice": "nova", "format": "mp3"}
    assert body["messages"][-1] == {"role": "user", "content": "<read>Hello</read>"}
    assert body["store"] is False


def test_speed_and_pcm_reach_the_chat_model(server, tmp_path):
    TTSTool().speak("Hi", output_path=str(tmp_path / "o"), speed=1.5, response_format="pcm")
    body = server.calls[0][1]
    assert body["audio"]["format"] == "pcm16"
    assert "1.5 times" in body["messages"][0]["content"]


def test_custom_server_keeps_tts_1(server, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    path = tmp_path / "out.mp3"
    result = TTSTool().speak("Hello", output_path=str(path))
    assert result["model"] == "tts-1"
    assert path.read_bytes() == b"speech-audio"
    assert server.calls[0][0] == "http://127.0.0.1:9/v1/audio/speech"


@pytest.mark.parametrize("model", ["tts-1", "tts-1-hd", "gpt-4o-mini-tts"])
def test_explicit_speech_model_is_honoured(server, tmp_path, model):
    path = str(tmp_path / "out.mp3")
    TTSTool(model=model).speak("Hello", output_path=path)
    TTSTool().run("Hello", output_path=path, model=model)
    assert [(url, body["model"]) for url, body in server.calls] == [
        ("https://api.openai.com/v1/audio/speech", model)
    ] * 2


def test_explicit_chat_audio_model_on_custom_server(server, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    TTSTool(model="gpt-audio-1.5").speak("Hello", output_path=str(tmp_path / "o"))
    assert server.calls[0][0] == "http://127.0.0.1:9/v1/chat/completions"


def test_no_audio_is_an_error(server, tmp_path):
    server.choice["message"].update(audio=None, content="Hello, as text")
    path = tmp_path / "out.mp3"
    result = TTSTool().speak("Hello", output_path=str(path))
    assert "no audio" in result["error"]
    assert "as text" not in result["error"]
    assert not path.exists()


def test_cut_short_speech_is_an_error(server, tmp_path):
    server.choice["finish_reason"] = "length"
    path = tmp_path / "out.mp3"
    result = TTSTool().speak("Hello", output_path=str(path))
    assert "cut short" in result["error"]
    assert not path.exists()


def test_elevenlabs_is_not_sent_an_openai_model(tmp_path, monkeypatch):
    requests = pytest.importorskip("requests")
    sent = {}

    class Reply:
        content = b"x"

        def raise_for_status(self):
            pass

    def post(url, json, **kwargs):
        sent.update(json)
        return Reply()

    monkeypatch.setattr(requests, "post", post)
    result = TTSTool(provider="elevenlabs", api_key="k").speak("Hi", output_path=str(tmp_path / "o"))
    assert sent["model_id"] == result["model"] == "eleven_monolingual_v1"
