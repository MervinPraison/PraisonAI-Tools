"""Which transcription request is sent, before and after OpenAI stops whisper-1.

The real OpenAI client runs against a fake HTTP server, so these check the bytes
on the wire. Nothing leaves the machine.
"""

import json
import logging
import re
import sys
from types import ModuleType, SimpleNamespace

import pytest

from praisonai_tools import _transcription
from praisonai_tools._transcription import is_model_retired, is_openai_url
from praisonai_tools.recipe_tools.whisper_tool import WhisperTool
from praisonai_tools.video import __main__ as video_cli
from praisonai_tools.video import pipeline
from praisonai_tools.video import transcribe as video

httpx = pytest.importorskip("httpx")
openai = pytest.importorskip("openai")

GONE = {
    "error": {
        "message": "The model `whisper-1` has been deprecated, learn more here: https://x",
        "type": "invalid_request_error",
        "param": None,
        "code": "model_not_found",
    }
}
VERBOSE = {
    "text": "hello world",
    "language": "english",
    "duration": 2.0,
    "words": [
        {"word": "hello", "start": 0.0, "end": 0.5},
        {"word": "world", "start": 0.5, "end": 1.0},
    ],
    "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "hello world"}],
}


class Server:
    """Fake transcription endpoint that records the form fields it gets."""

    def __init__(self):
        self.requests = []
        self.whisper_gone = False

    def __call__(self, request):
        body = request.read().decode("latin-1")
        fields = {}
        for name, value in re.findall(r'name="([^"]+)"\r\n\r\n(.*?)\r\n--', body, re.S):
            fields.setdefault(name, []).append(value)
        self.requests.append(fields)
        if fields["model"] == ["whisper-1"] and self.whisper_gone:
            return httpx.Response(404, json=GONE)
        if fields["model"] == ["gpt-transcribe"]:
            return httpx.Response(
                200, json={"text": "hello world", "languages": [{"code": "en"}]}
            )
        if fields["response_format"][0] in ("text", "srt", "vtt"):
            return httpx.Response(200, text="plain", headers={"content-type": "text/plain"})
        return httpx.Response(200, json=VERBOSE)

    @property
    def models(self):
        return [r["model"][0] for r in self.requests]


@pytest.fixture
def server(monkeypatch):
    fake = Server()
    real = openai.OpenAI

    def client(**kwargs):
        transport = httpx.MockTransport(fake)
        return real(max_retries=0, http_client=httpx.Client(transport=transport), **kwargs)

    monkeypatch.setattr(openai, "OpenAI", client)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setattr(_transcription, "has_local_whisper", lambda: False)
    monkeypatch.setattr(video, "_extract_audio", lambda src, dst: None)
    return fake


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "in.mp4"
    path.write_bytes(b"data")
    return path


@pytest.fixture
def local_whisper(monkeypatch):
    """A stand-in for faster-whisper; returns the calls made to it."""
    calls = []

    class WhisperModel:
        def __init__(self, name, **_):
            calls.append({"model": name})

        def transcribe(self, path, **options):
            calls[-1].update(options)
            word = SimpleNamespace(word=" hi", start=0.0, end=0.5, probability=0.9)
            segment = SimpleNamespace(start=0.0, end=0.5, text=" hi", words=[word])
            return iter([segment]), SimpleNamespace(language="en", duration=0.5)

    module = ModuleType("faster_whisper")
    module.WhisperModel = WhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    monkeypatch.setattr(_transcription, "has_local_whisper", lambda: True)
    return calls


# -- is_model_retired -------------------------------------------------------


def _error(status, message="", code=None):
    exc = Exception(message)
    exc.status_code = status
    exc.code = code
    return exc


@pytest.mark.parametrize("exc", [
    _error(404, code="model_not_found"),
    _error(400, code="model_not_found"),
    _error(404, "The model `whisper-1` does not exist or you do not have access to it."),
    _error(404, "The model `gpt-4.1` has been deprecated, learn more here"),
    _error(400, "This model has been shut down."),
    _error(400, "The model 'whisper-1' was shutdown"),
])
def test_model_retired(exc):
    assert is_model_retired(exc)


@pytest.mark.parametrize("exc", [
    FileNotFoundError("The model whisper-1 does not exist"),
    _error(404, "404 page not found"),
    _error(404, "The file 'file-abc' does not exist"),
    _error(400, "Audio file model.wav does not exist"),
    _error(400, "The model `x` does not support verbose_json; language is deprecated"),
    _error(401, "The model `whisper-1` does not exist"),
    _error(500, code="model_not_found"),
])
def test_model_not_retired(exc):
    assert not is_model_retired(exc)


def test_openai_url():
    assert is_openai_url(None) and is_openai_url("https://api.openai.com/v1")
    assert is_openai_url("https://eu.api.openai.com/v1")
    assert not is_openai_url("http://localhost:8000/v1")
    assert not is_openai_url("https://api.openai.com.example.org/v1")


# -- WhisperTool ------------------------------------------------------------


def test_default_call_keeps_whisper_and_its_segments(server, media):
    result = WhisperTool().transcribe(media, language="en")
    assert server.requests[0] == {
        "model": ["whisper-1"],
        "response_format": ["verbose_json"],
        "timestamp_granularities[]": ["word", "segment"],
        "language": ["en"],
    }
    assert len(result.segments) == 1


@pytest.mark.parametrize("response_format", ["json", "text"])
def test_text_uses_gpt_transcribe(server, media, response_format):
    result = WhisperTool().transcribe(
        media, language="en", prompt="names", response_format=response_format
    )
    assert server.requests == [{
        "model": ["gpt-transcribe"],
        "response_format": ["json"],
        "languages[]": ["en"],
        "prompt": ["names"],
    }]
    assert (result.text, result.language) == ("hello world", "en")


@pytest.mark.parametrize("response_format", ["json", "text", "srt", None])
def test_other_server_gets_the_same_request_as_before(server, media, response_format):
    WhisperTool(base_url="http://localhost:9/v1").transcribe(
        media, language="en", response_format=response_format
    )
    sent = server.requests[0]
    assert sent["model"] == ["whisper-1"] and sent["language"] == ["en"]
    assert sent["response_format"] == [response_format or "verbose_json"]


def test_other_server_error_is_passed_on(server, media, local_whisper):
    server.whisper_gone = True
    with pytest.raises(openai.NotFoundError):
        WhisperTool(base_url="http://localhost:9/v1").transcribe(media)
    assert server.models == ["whisper-1"] and not local_whisper


def test_named_model_is_sent(server, media):
    WhisperTool(model="whisper-1").transcribe(media, response_format="json")
    WhisperTool(model="my-model").transcribe(media)
    WhisperTool(model="gpt-4o-transcribe").transcribe(media, language="en")
    assert server.requests == [
        {"model": ["whisper-1"], "response_format": ["json"]},
        {
            "model": ["my-model"],
            "response_format": ["verbose_json"],
            "timestamp_granularities[]": ["word", "segment"],
        },
        {"model": ["gpt-4o-transcribe"], "response_format": ["json"], "language": ["en"]},
    ]


def test_diarize_model_keeps_its_format(server, media):
    WhisperTool(model="gpt-4o-transcribe-diarize").transcribe(media, response_format="json")
    assert not _transcription.is_text_only_model("gpt-4o-transcribe-diarize")
    assert server.requests[0]["response_format"] == ["json"]


def test_named_text_model_refuses_timestamps(server, media):
    tool = WhisperTool(model="gpt-transcribe")
    assert tool.transcribe(media).text == "hello world"
    with pytest.raises(ValueError, match="text only"):
        tool.transcribe(media, response_format="srt")
    assert server.models == ["gpt-transcribe"]


def test_gone_default_call_returns_text_with_a_warning(server, media, caplog):
    server.whisper_gone = True
    with caplog.at_level(logging.WARNING):
        result = WhisperTool().transcribe(media)
    assert server.models == ["whisper-1", "gpt-transcribe"]
    assert (result.text, result.segments) == ("hello world", [])
    assert "no longer serves whisper-1" in caplog.text


@pytest.mark.parametrize("options", [
    {"response_format": "srt"},
    {"response_format": "vtt"},
    {"response_format": "verbose_json"},
    {"timestamp_granularities": ["word"]},
])
def test_gone_timestamps_raise(server, media, options):
    server.whisper_gone = True
    with pytest.raises(RuntimeError, match="pip install faster-whisper.*base_url"):
        WhisperTool().transcribe(media, **options)
    assert server.models == ["whisper-1"]


def test_gone_uses_local_whisper(server, media, local_whisper):
    server.whisper_gone = True
    result = WhisperTool().transcribe(media, language="en", prompt="names")
    assert (result.text, result.segments[0].words[0].end) == ("hi", 0.5)
    assert local_whisper == [{
        "model": "base", "language": "en", "word_timestamps": True, "initial_prompt": "names",
    }]
    srt = WhisperTool(model="whisper-1").transcribe(media, response_format="srt")
    assert srt.text.startswith("1\n00:00:00,000 --> 00:00:00,500\nhi")


def test_transcribe_to_file(server, media, tmp_path):
    for name in ("txt", "srt", "json"):
        WhisperTool().transcribe_to_file(media, tmp_path / f"out.{name}", format=name)
    assert server.models == ["gpt-transcribe", "whisper-1", "whisper-1"]

    server.whisper_gone = True
    with pytest.raises(RuntimeError, match="no longer serves"):
        WhisperTool().transcribe_to_file(media, tmp_path / "gone.srt", format="srt")
    assert not (tmp_path / "gone.srt").exists()

    # gpt-transcribe reports neither, so the file must not claim zero.
    WhisperTool().transcribe_to_file(media, tmp_path / "gone.json", format="json")
    saved = json.loads((tmp_path / "gone.json").read_text())
    assert saved["text"] == "hello world"
    assert saved["duration"] is None and saved["segment_count"] is None
    assert json.loads((tmp_path / "out.json").read_text())["segment_count"] == 1


# -- video ------------------------------------------------------------------


def test_video_default_keeps_word_timestamps(server, media):
    result = video.transcribe_video(str(media))
    assert server.requests == [{
        "model": ["whisper-1"],
        "response_format": ["verbose_json"],
        "timestamp_granularities[]": ["word"],
    }]
    assert [w.text for w in result.words] == ["hello", "world"]


@pytest.mark.parametrize("args, model", [
    (["--format", "txt"], "gpt-transcribe"),
    (["--format", "srt"], "whisper-1"),
    (["--format", "json"], "whisper-1"),
])
def test_video_cli_transcribe(server, media, monkeypatch, capsys, args, model):
    monkeypatch.setattr(sys, "argv", ["video", "transcribe", str(media), *args])
    assert video_cli.main() == 0
    assert server.models == [model]
    assert "hello world" in capsys.readouterr().out


def test_video_text_on_other_server_is_unchanged(server, media, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:9/v1")
    video.transcribe_video(str(media), timestamps=False)
    assert server.requests[0]["model"] == ["whisper-1"]
    assert server.requests[0]["response_format"] == ["verbose_json"]


def test_video_text_model_needs_timestamps_off(server, media):
    with pytest.raises(ValueError, match="text only"):
        video.transcribe_video(str(media), model="gpt-transcribe")
    result = video.transcribe_video(
        str(media), model="gpt-transcribe", language="en", timestamps=False
    )
    assert result.text == "hello world"
    assert server.requests == [{
        "model": ["gpt-transcribe"], "response_format": ["json"], "languages[]": ["en"],
    }]


def test_editor_fails_clearly_when_whisper_is_gone(server, media, monkeypatch):
    server.whisper_gone = True
    probe = SimpleNamespace(duration=2.0, to_dict=lambda: {})
    monkeypatch.setattr(pipeline, "probe_video", lambda path: probe)
    monkeypatch.setattr(pipeline, "render_video", lambda **_: pytest.fail("rendered"))
    result = pipeline.edit_video(str(media))
    assert not result.success and "pip install faster-whisper" in result.error


def test_video_gone_uses_local_whisper(server, media, local_whisper):
    server.whisper_gone = True
    result = video.transcribe_video(str(media))
    assert [(w.text, w.end) for w in result.words] == [(" hi", 0.5)]
    assert local_whisper[0]["model"] == "base"


def test_use_local_default_is_a_faster_whisper_model(server, media, local_whisper):
    video.transcribe_video(str(media), use_local=True)
    video.transcribe_video(str(media), use_local=True, model="large-v3")
    assert [call["model"] for call in local_whisper] == ["base", "large-v3"]
    assert not server.requests


def test_errors_other_than_retirement_are_passed_on(server, media, monkeypatch):
    def refuse(self, request):
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    monkeypatch.setattr(Server, "__call__", refuse)
    with pytest.raises(openai.AuthenticationError):
        video.transcribe_video(str(media))
