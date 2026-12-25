"""Chat Completions parameters that differ between OpenAI models.

For code that calls the OpenAI SDK directly. Standard library only.
"""

import os
import re
from typing import Any, Dict, Optional

_LUNA = re.compile(r"gpt-6-luna(-\d{4}-\d{2}-\d{2})?")
_REASONING = re.compile(r"(o[134]|gpt-[56])([.-].*)?")


def _name(model: Optional[str]) -> str:
    return (model or "").strip().lower().removeprefix("openai/")


def is_gpt6_luna(model: Optional[str]) -> bool:
    """True for ``gpt-6-luna`` and its dated snapshots, with or without ``openai/``."""
    return _LUNA.fullmatch(_name(model)) is not None


def chat_params(
    model: Optional[str],
    *,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Dict[str, Any]:
    """Return the output limit and temperature in the form ``model`` accepts.

    Arguments that are None are left out of the result.

    - gpt-6-luna: ``max_completion_tokens`` and ``temperature``, plus
      ``reasoning_effort="none"``. It reasons by default, and then refuses
      ``temperature`` and spends the output limit on hidden reasoning.
    - Other OpenAI reasoning models (o1/o3/o4, gpt-5*, gpt-6*):
      ``max_completion_tokens`` only. They refuse ``max_tokens``; not all of them
      accept ``temperature`` or effort ``none``. If ``OPENAI_BASE_URL`` points the
      SDK at another server, they are treated as ordinary models.
    - Everything else: ``max_tokens`` and ``temperature`` unchanged.
    """
    limit_key = "max_tokens"
    params: Dict[str, Any] = {}
    if is_gpt6_luna(model):
        limit_key = "max_completion_tokens"
        params["reasoning_effort"] = "none"
    elif _REASONING.fullmatch(_name(model)) and not os.environ.get("OPENAI_BASE_URL"):
        limit_key = "max_completion_tokens"
        temperature = None

    if max_tokens is not None:
        params[limit_key] = max_tokens
    if temperature is not None:
        params["temperature"] = temperature
    return params
