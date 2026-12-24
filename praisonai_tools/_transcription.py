"""What the OpenAI speech-to-text models can do, shared by the tools that use them.

``whisper-1`` stops on Feb 26, 2027. It is the only hosted model with word and
segment timestamps, ``srt`` and ``vtt``; its replacement ``gpt-transcribe``
returns text only.
"""

import importlib.util
import re
from typing import Any, Dict, Optional
from urllib.parse import urlparse

WHISPER_MODEL = "whisper-1"
TEXT_MODEL = "gpt-transcribe"

_MODEL_GONE = re.compile(
    r"\bmodel:?\s+(?:[`'\"]?[\w.:/-]+[`'\"]?\s+)?"
    r"(?:does not exist|is no longer (?:available|supported)"
    r"|(?:has been|was|is|is now)\s+(?:deprecated|retired|discontinued|shut ?down))",
    re.IGNORECASE,
)


def is_model_retired(exc: BaseException) -> bool:
    """True if an OpenAI error says that the requested model is gone.

    Only a 400, 404 or 410 counts, and only if its code is ``model_not_found``
    or its message says so about the model: a missing file or a wrong URL is
    also a 404.
    """
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status not in (400, 404, 410):
        return False

    # The SDK unwraps {"error": {...}} into body; other clients may not.
    body = getattr(exc, "body", None)
    error = body if isinstance(body, dict) else {}
    if isinstance(error.get("error"), dict):
        error = error["error"]
    if "model_not_found" in (getattr(exc, "code", None), error.get("code")):
        return True
    return bool(_MODEL_GONE.search(f"{error.get('message') or ''}\n{exc}"))


def is_openai_url(base_url: Optional[str]) -> bool:
    """True if requests go to OpenAI itself, not to a compatible server."""
    if not base_url:
        return True
    host = (urlparse(base_url).hostname or "").lower()
    return host == "api.openai.com" or host.endswith(".api.openai.com")


def is_text_only_model(model: str, base_url: Optional[str] = None) -> bool:
    """True if ``model`` returns text only and accepts only ``response_format=json``.

    A compatible server can serve anything under an older name, so there only
    ``gpt-transcribe`` is recognised.
    """
    name = model.rsplit("/", 1)[-1]
    if name.startswith(TEXT_MODEL):
        return True
    if "diarize" in name:  # returns speaker labels and times as diarized_json
        return False
    return is_openai_url(base_url) and name.startswith(
        ("gpt-4o-transcribe", "gpt-4o-mini-transcribe")
    )


def text_request(model: str, language: Optional[str] = None) -> Dict[str, Any]:
    """Request parameters for a model for which :func:`is_text_only_model` is true."""
    request: Dict[str, Any] = {"model": model, "response_format": "json"}
    if language:
        if model.rsplit("/", 1)[-1].startswith(TEXT_MODEL):
            # A list instead of `language`; extra_body because older SDKs lack it.
            request["extra_body"] = {"languages": [language]}
        else:
            request["language"] = language
    return request


def detected_language(response: Any, default: str) -> str:
    """Language of a ``json`` response; ``gpt-transcribe`` returns a list of codes."""
    languages = getattr(response, "languages", None)
    if isinstance(languages, (list, tuple)) and languages:
        first = languages[0]
        code = first.get("code") if isinstance(first, dict) else getattr(first, "code", None)
        if code:
            return code
    return getattr(response, "language", None) or default


def has_local_whisper() -> bool:
    """True if faster-whisper is installed."""
    return importlib.util.find_spec("faster_whisper") is not None


def no_timestamps_error(model: str) -> ValueError:
    """Error for timestamps asked of a model that has none."""
    return ValueError(
        f"{model} returns text only: no timestamps, srt or vtt. Leave model unset or "
        "use a Whisper model for timestamps, or ask for text only."
    )


def whisper_retired_error() -> RuntimeError:
    """Error for a request that only ``whisper-1`` could serve."""
    return RuntimeError(
        "OpenAI no longer serves whisper-1, and its replacement gpt-transcribe returns "
        "text only: no timestamps, srt or vtt. For timestamps, either run "
        "`pip install faster-whisper` to transcribe on this machine (used automatically "
        "once installed; transcribe_video(use_local=True) or --local asks for it "
        "directly), or set base_url (OPENAI_BASE_URL) to an OpenAI-compatible server "
        "that serves Whisper. For plain text, leave model unset and ask for text."
    )
