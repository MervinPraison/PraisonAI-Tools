"""Tools package for PraisonAI Tools.

This module provides base classes and ready-to-use tools for AI agents.

Base classes for custom tools:
- BaseTool, @tool decorator, FunctionTool

Ready-to-use tools:
- EmailTool: Send/read emails via SMTP/IMAP
- SlackTool: Send messages to Slack
- DiscordTool: Send messages to Discord
- GitHubTool: Interact with GitHub repos/issues
- ImageTool: Generate and edit images with GPT-Image models
- WeatherTool: Get weather data
- YouTubeTool: Search YouTube, get transcripts
- TTSTool: Text-to-speech conversion

Tools are discovered automatically: adding a module under
``praisonai_tools/tools/`` exposes its public top-level classes and functions
without any manual registration. Imports remain lazy - a tool module (and its
optional dependencies) is only imported the first time one of its symbols is
accessed.
"""

import os
from importlib.util import find_spec

from praisonai_tools.tools.base import BaseTool, ToolResult, ToolValidationError, validate_tool
from praisonai_tools.tools.decorator import tool, FunctionTool, is_tool, get_tool_schema
from praisonai_tools.tools._discovery import build_manifest

# Symbols exported eagerly above (base classes + decorator helpers).
_BASE_EXPORTS = [
    "BaseTool",
    "ToolResult",
    "ToolValidationError",
    "validate_tool",
    "tool",
    "FunctionTool",
    "is_tool",
    "get_tool_schema",
]

# Build the discovery manifest once at import time. This only reads/parses
# source files (via AST) - it does NOT import any tool module, so lazy loading
# of heavy optional dependencies is preserved.
_TOOL_MANIFEST, _COLLISIONS = build_manifest(os.path.dirname(__file__))

# Backward-compatible alias. The catalogue/discovery contract in
# ``praisonai_tools.catalogue`` enumerates shipped tools via ``_TOOL_MAP``
# (name -> module). It is now derived from the auto-discovered manifest so the
# two can never drift apart.
_TOOL_MAP = _TOOL_MANIFEST



def __getattr__(name):
    """Lazily import a discovered tool symbol on first access."""
    module_name = _TOOL_MANIFEST.get(name)
    if module_name is not None:
        from importlib import import_module

        if module_name.startswith("praisonai_tools."):
            module = import_module(module_name)
        else:
            module = import_module(f".{module_name}", __package__)
        return getattr(module, name)

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(_BASE_EXPORTS) | set(_TOOL_MANIFEST))


# The functions of these modules exist only when their optional packages are installed.
# ``import *`` must work without them, so ``__all__`` leaves out what cannot be used.
# Asked for by name, such a function still says what to install.
_FUNCTIONS_NEED = {
    "arxiv_tools": ("arxiv",),
    "calculator_tools": ("sympy", "pint"),
    "newspaper_tools": ("newspaper", "lxml_html_clean"),
    "pandas_tools": ("pandas",),
    "wikipedia_tools": ("wikipedia",),
    "yaml_tools": ("yaml", "jsonschema"),
}


def _installed(package):
    try:
        return find_spec(package) is not None
    except ValueError:  # a stand-in without __spec__, as tests put into sys.modules
        return False


_UNUSABLE = {module for module, packages in _FUNCTIONS_NEED.items() if not all(map(_installed, packages))}

# ``__all__`` is derived from the same manifest as ``__getattr__`` so the two
# can never drift apart.
__all__ = sorted(set(_BASE_EXPORTS) | {
    name for name, module in _TOOL_MANIFEST.items() if module not in _UNUSABLE or name[0].isupper()
})
