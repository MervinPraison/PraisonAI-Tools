"""
Reference Documentation Generator for PraisonAI.

Generates Mintlify-compatible MDX documentation from Python and TypeScript source code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import ast
import bisect
import re
import json
import uuid


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class ParamInfo:
    name: str
    type: str = "Any"
    default: Optional[str] = None
    description: str = ""
    required: bool = True


@dataclass
class MethodInfo:
    name: str
    signature: str = ""
    return_type: str = "None"
    return_description: str = ""
    docstring: str = ""
    params: List[ParamInfo] = field(default_factory=list)
    raises: List[Tuple[str, str]] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)
    notes: str = ""  # Notes/More Information section
    see_also: List[Tuple[str, str]] = field(default_factory=list)  # (name, description)
    calls: List[str] = field(default_factory=list)  # Functions this method calls (Uses)
    source_file: str = ""  # Relative path to source file
    source_line: int = 0  # Line number in source
    is_async: bool = False
    is_static: bool = False
    is_classmethod: bool = False


@dataclass
class ClassInfo:
    name: str
    docstring: str = ""
    bases: List[str] = field(default_factory=list)
    init_params: List[ParamInfo] = field(default_factory=list)
    methods: List[MethodInfo] = field(default_factory=list)
    class_methods: List[MethodInfo] = field(default_factory=list)
    properties: List[ParamInfo] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)
    notes: str = ""  # Notes/More Information section
    see_also: List[Tuple[str, str]] = field(default_factory=list)  # (name, description)
    source_file: str = ""  # Relative path to source file
    source_line: int = 0  # Line number in source


@dataclass
class FunctionInfo:
    name: str
    signature: str = ""
    return_type: str = "None"
    return_description: str = ""
    docstring: str = ""
    params: List[ParamInfo] = field(default_factory=list)
    raises: List[Tuple[str, str]] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)
    notes: str = ""  # Notes/More Information section
    see_also: List[Tuple[str, str]] = field(default_factory=list)  # (name, description)
    calls: List[str] = field(default_factory=list)  # Functions this function calls (Uses)
    source_file: str = ""  # Relative path to source file
    source_line: int = 0  # Line number in source
    is_async: bool = False


@dataclass
class ModuleInfo:
    name: str  # fully qualified, e.g., praisonaiagents.agent.agent
    short_name: str  # e.g., agent
    docstring: Optional[str] = None
    classes: List[ClassInfo] = field(default_factory=list)
    functions: List[FunctionInfo] = field(default_factory=list)
    constants: List[Tuple[str, str]] = field(default_factory=list)
    is_init: bool = False
    package: str = "python"
    source_file: str = ""  # For GitHub source links
    
    @property
    def display_name(self) -> str:
        # For __init__.py files, show the package name, not __init__
        if self.name.endswith(".__init__"):
            return self.name.rsplit(".", 1)[0]
        return self.name


class LayoutType(Enum):
    LEGACY = "legacy"        # Consistently in one file per module
    GRANULAR = "granular"    # Three Pillars (Modules, Classes, Functions)


# =============================================================================
# UTILS
# =============================================================================

# Generic containers whose *simple* single-level form is safe to keep as-is
# (e.g. ``Optional[str]``, ``Union[str, int]``, ``Dict[str, Any]``). When these
# wrap complex/nested types they are collapsed to just the container name.
_SIMPLE_KEEP_CONTAINERS = ("Optional", "Union", "Dict", "List", "Tuple", "Sequence", "Set")

# Containers that should always collapse to just their name because their inner
# contents commonly contain nested brackets or quoted literals that break MDX.
_ALWAYS_COLLAPSE_CONTAINERS = ("Callable", "Literal", "Coroutine", "Awaitable", "Generator", "AsyncGenerator")


def sanitize_type_for_mdx(type_str: Optional[str]) -> Optional[str]:
    """Sanitize complex type annotations for MDX compatibility.

    Rules:
        - Simple types pass through unchanged (``str`` -> ``str``).
        - Forward references have their quotes removed
          (``Optional['Agent']`` -> ``Optional[Agent]``).
        - Containers known to hold nested brackets are collapsed to their bare
          name (``Callable[[X], Y]`` -> ``Callable``, ``Literal['a']`` ->
          ``Literal``, ``Coroutine[...]`` -> ``Coroutine``).
        - A container wrapping another complex/nested type is collapsed to just
          its name (``Optional[Union[str, int]]`` -> ``Optional``).
        - A container wrapping only simple types is preserved
          (``Optional[str]`` -> ``Optional[str]``,
          ``Union[str, int]`` -> ``Union[str, int]``).
    """
    if not type_str:
        return type_str

    result = type_str.strip()

    # Remove quotes from forward references, e.g. 'Agent' -> Agent
    result = re.sub(r"'([A-Za-z_][a-zA-Z0-9_.]*)'", r"\1", result)

    # No subscription -> nothing more to simplify.
    if "[" not in result:
        return result

    container = result.split("[", 1)[0].strip()

    # Containers that always collapse (Callable, Literal, Coroutine, ...).
    if container in _ALWAYS_COLLAPSE_CONTAINERS:
        return container

    # For keep-able containers, inspect the inner content. If it contains nested
    # brackets (another generic) collapse to the bare container name; otherwise
    # keep the single-level form intact.
    if container in _SIMPLE_KEEP_CONTAINERS:
        inner = result[len(container) + 1:]
        if inner.endswith("]"):
            inner = inner[:-1]
        if "[" in inner:
            return container
        # A bare ``Any`` member makes the type uninformative for the table, so
        # collapse ``Union``/``Optional`` to just the container name.
        members = [m.strip() for m in inner.split(",")]
        if container in ("Union", "Optional") and "Any" in members:
            return container
        return result

    # Unknown container with nested brackets -> keep the base name to stay safe.
    if "[[" in result:
        return container

    return result


# Plain HTML tags. HTML is case-insensitive, so ``<div>`` and ``<DIV>`` are the
# same element and both must be preserved (never escaped) by escape_mdx.
_HTML_TAGS = {
    'div', 'span', 'p', 'a', 'br', 'hr', 'img', 'ul', 'ol', 'li',
    'table', 'tr', 'td', 'th', 'thead', 'tbody', 'code', 'pre',
    'strong', 'em', 'b', 'i', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
}

# Mintlify JSX components. Unlike HTML, JSX component names are CASE-SENSITIVE:
# ``<Badge>`` is a valid component but ``<badge>`` is not and must be escaped as
# prose. These are therefore matched exactly (no case folding).
_MDX_COMPONENTS = {
    'Card', 'CardGroup', 'Note', 'Warning', 'Info', 'Tip', 'Check',
    'Danger', 'Accordion', 'AccordionGroup', 'Tab', 'Tabs', 'Step',
    'Steps', 'Frame', 'Icon', 'Badge', 'Tooltip', 'CodeGroup',
    'Expandable', 'ParamField', 'ResponseField', 'Columns', 'Column',
    'RequestExample', 'ResponseExample', 'Banner', 'Update', 'View',
    'Tree', 'Tile', 'Tiles', 'Panel', 'Color',
}

# Combined allowlist of tags that must NOT be escaped by escape_mdx.
VALID_MDX_TAGS = _HTML_TAGS | _MDX_COMPONENTS

# Lower-cased view of the HTML tags only, so ``<DIV>``/``<Div>`` resolve
# case-insensitively while JSX components stay case-sensitive.
_HTML_TAGS_LOWER = {t.lower() for t in _HTML_TAGS}


def _is_valid_mdx_tag(tag: str) -> bool:
    """Return True if ``tag`` is a tag that must be preserved (not escaped).

    HTML tags are matched case-insensitively (HTML is case-insensitive) while
    Mintlify JSX components must match exactly, so a mis-cased component such as
    ``badge`` is treated as prose and escaped rather than emitted as a broken
    component.
    """
    return tag in _MDX_COMPONENTS or tag.lower() in _HTML_TAGS_LOWER

# Docstring section headers whose indented body is source code and should be
# wrapped in a fenced code block so MDX/Mintlify renders it verbatim.
_CODE_SECTION_HEADERS = ("usage", "example", "examples")


def _wrap_docstring_code_examples(text: str) -> str:
    """Wrap indented code under Usage/Example sections in fenced code blocks.

    Detects a header line like ``Usage:`` followed by an indented block and
    converts that block into a ```python fenced code block so it survives MDX
    escaping untouched.

    Existing fenced blocks are passed through verbatim, but any indented
    Usage/Example sections that appear *outside* of a fence (including ones
    that follow an unrelated fenced block earlier in the docstring) are still
    wrapped.
    """
    lines = text.split('\n')
    out: List[str] = []
    i = 0
    n = len(lines)
    in_fence = False
    while i < n:
        line = lines[i]

        # Pass through content inside an existing fenced code block untouched.
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            i += 1
            continue
        if in_fence:
            out.append(line)
            i += 1
            continue

        header = line.strip().rstrip(':').lower()
        is_header = (
            line.strip().endswith(':')
            and header in _CODE_SECTION_HEADERS
            and not line.startswith((' ', '\t'))
        )
        if is_header:
            # Collect the following indented block.
            block: List[str] = []
            j = i + 1
            # Skip a single blank separator line if present.
            while j < n and not lines[j].strip():
                block.append(lines[j])
                j += 1
            code_lines: List[str] = []
            while j < n and (lines[j].startswith((' ', '\t')) or not lines[j].strip()):
                code_lines.append(lines[j])
                j += 1
            # Trim trailing blank lines from the captured code.
            while code_lines and not code_lines[-1].strip():
                code_lines.pop()
            if code_lines:
                out.append(line)
                out.extend(block)
                import textwrap
                dedented = textwrap.dedent('\n'.join(code_lines))
                out.append("```python")
                out.extend(dedented.split('\n'))
                out.append("```")
                i = j
                continue
        out.append(line)
        i += 1
    return '\n'.join(out)


def escape_mdx(text: str) -> str:
    """Escape text for MDX compatibility.

    Escapes stray ``{...}`` expressions and unknown ``<tag>`` patterns that
    would break Mintlify's MDX parser, and a leading ``import``/``export``
    that it would run as JavaScript, while:
        - Preserving content inside inline/fenced code blocks.
        - Preserving valid Mintlify component tags (see ``VALID_MDX_TAGS``).
        - Wrapping indented code under ``Usage:``/``Example:`` docstring
          sections in fenced code blocks.
    """
    if not text:
        return text

    text = _wrap_docstring_code_examples(text)

    # Use a per-call random sentinel so literal documentation text such as
    # ``__CODE_BLOCK_0__`` or ``__MDX_TAG_0__`` cannot be mistaken for one of
    # our internal placeholders during the restore phase below.
    token = uuid.uuid4().hex
    code_marker = f"\x00CB{token}"
    tag_marker = f"\x00MT{token}"

    code_blocks = []
    def save_code_block(match):
        code_blocks.append(match.group(0))
        return f"{code_marker}{len(code_blocks) - 1}\x00"

    text = re.sub(r"```.*?```", save_code_block, text, flags=re.DOTALL)
    text = re.sub(r"`.*?`", save_code_block, text)

    text = text.replace('{', '&#123;').replace('}', '&#125;')

    # Protect valid Mintlify/HTML component tags so they survive the blanket
    # angle-bracket escaping below.
    preserved_tags = []

    def preserve_valid_tag(match):
        full = match.group(0)
        tag = match.group(1)
        if _is_valid_mdx_tag(tag):
            preserved_tags.append(full)
            return f"{tag_marker}{len(preserved_tags) - 1}\x00"
        return full

    # Match opening tags <Tag ...>, closing tags </Tag>, and self-contained <tag>.
    text = re.sub(r"</?([A-Za-z][A-Za-z0-9]*)(?:\s[^<>]*?)?/?>", preserve_valid_tag, text)

    # MDX reads a line that starts with ``import`` or ``export`` as JavaScript.
    text = re.sub(
        r"^(import|export)(?=\s)",
        lambda m: f"&#{ord(m.group(1)[0])};{m.group(1)[1:]}",
        text,
        flags=re.MULTILINE,
    )

    # Escape all remaining angle brackets (unknown tags / stray brackets).
    text = text.replace('<', '&lt;').replace('>', '&gt;')

    for i, tag in enumerate(preserved_tags):
        text = text.replace(f"{tag_marker}{i}\x00", tag)

    for i, block in enumerate(code_blocks):
        text = text.replace(f"{code_marker}{i}\x00", block)

    return text


def validate_mdx(content: str) -> List[str]:
    """Validate MDX content for common issues."""
    errors = []
    lines = content.split('\n')
    in_code_block = False
    in_frontmatter = False
    frontmatter_count = 0

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        
        if stripped == '---':
            frontmatter_count += 1
            in_frontmatter = frontmatter_count == 1
            if frontmatter_count == 2:
                in_frontmatter = False
            continue
        
        if in_frontmatter:
            continue
        
        if stripped.startswith('```'):
            in_code_block = not in_code_block
            continue
        
        if in_code_block:
            continue
        
        angle_matches = re.findall(r'(?<!`)(<[a-zA-Z_][a-zA-Z0-9_]*>)(?!`)', line)
        for match in angle_matches:
            tag = match[1:-1]
            # Mirror escape_mdx's allowlist exactly so the two stay in lockstep:
            # HTML tags are case-insensitive, JSX components are case-sensitive.
            if not _is_valid_mdx_tag(tag):
                errors.append(f"Line {i}: Unescaped JSX-like tag: {match}")
        
        curly_matches = re.findall(r'(?<!`)(?<!=)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!`)', line)
        for match in curly_matches:
            errors.append(f"Line {i}: Unescaped JSX expression: {{{match}}}")
    
    return errors


def escape_for_table(text: str, is_type: bool = False) -> str:
    """Escape text for use in markdown tables."""
    if not text:
        return text

    # Always simplify complex type signatures containing nested brackets
    # (e.g. ``Callable[[...], ...]``); these break MDX table rendering even
    # when the caller did not explicitly flag the value as a type.
    if is_type or "[[" in text:
        text = sanitize_type_for_mdx(text) or text

    text = text.replace('|', '\\|')
    # Use HTML entities for angle brackets to avoid tag confusion
    text = text.replace('<', '&lt;').replace('>', '&gt;')
    
    return text


def validate_docs_json_structure(config: Dict[str, Any]) -> List[str]:
    """Validate the structure of a docs.json navigation config.

    Ensures the expected ``navigation.tabs`` -> ``SDK`` tab -> ``Reference``
    group hierarchy exists before it is modified.

    Args:
        config: Parsed docs.json content.

    Returns:
        A list of error strings; empty if the structure is valid.
    """
    errors: List[str] = []

    if not isinstance(config, dict):
        return ["docs.json root must be an object"]

    navigation = config.get("navigation")
    if not isinstance(navigation, dict):
        return ["Missing or invalid 'navigation' object"]

    tabs = navigation.get("tabs")
    if not isinstance(tabs, list):
        return ["Missing or invalid 'navigation.tabs' array"]

    sdk_tab = next((t for t in tabs if isinstance(t, dict) and t.get("tab") == "SDK"), None)
    if sdk_tab is None:
        errors.append("Missing 'SDK' tab in navigation.tabs")
        return errors

    groups = sdk_tab.get("groups")
    if not isinstance(groups, list):
        errors.append("Missing or invalid 'groups' in SDK tab")
        return errors

    ref_group = next((g for g in groups if isinstance(g, dict) and g.get("group") == "Reference"), None)
    if ref_group is None:
        errors.append("Missing 'Reference' group in SDK tab")

    return errors


def sanitize_description(text: str, max_length: int = 150) -> str:
    """Sanitize description for YAML frontmatter. Truncates at word boundary."""
    if not text:
        return ""
    
    first_line = text.split('\n')[0].strip()
    first_line = first_line.replace('"', "'")
    first_line = re.sub(r'[<>{}]', '', first_line)
    
    if len(first_line) > max_length:
        # Truncate at word boundary
        truncated = first_line[:max_length].rsplit(' ', 1)[0]
        first_line = truncated + "..."
    
    return first_line


# Abbreviations to preserve in uppercase for SEO
SEO_ABBREVIATIONS = {"llm", "api", "cli", "id", "url", "http", "ai", "a2a", "mcp", "rag", "os", "db", "gui", "io"}

def friendly_title(name: str, page_type: str = "class") -> str:
    """Convert a code name to a friendly, SEO-optimized title.
    
    Examples:
        audio_agent -> Audio Agent
        AfterAgentInput -> After Agent Input
        BaseLLM -> Base LLM
    """
    if not name:
        return name
    
    # Convert snake_case to Title Case
    if "_" in name:
        parts = name.split("_")
        titled_parts = []
        for part in parts:
            if part.lower() in SEO_ABBREVIATIONS:
                titled_parts.append(part.upper())
            else:
                titled_parts.append(part.capitalize())
        return " ".join(titled_parts)
    
    # Convert PascalCase/camelCase to Title Case with spaces
    result = []
    current_word = []
    
    for i, char in enumerate(name):
        if char.isupper():
            if current_word:
                word = "".join(current_word)
                if word.lower() in SEO_ABBREVIATIONS:
                    result.append(word.upper())
                else:
                    result.append(word)
                current_word = []
            current_word.append(char)
        else:
            current_word.append(char)
    
    # Don't forget the last word
    if current_word:
        word = "".join(current_word)
        if word.lower() in SEO_ABBREVIATIONS:
            result.append(word.upper())
        else:
            result.append(word)
    
    # Join and fix spaced abbreviations (L L M -> LLM)
    title = " ".join(result)
    for abbr in SEO_ABBREVIATIONS:
        spaced = " ".join(abbr.upper())
        if spaced in title:
            title = title.replace(spaced, abbr.upper())
    
    return title


# =============================================================================
# RELATED DOCS MAPPING
# =============================================================================
# Maps keywords found in class/module names to relevant documentation pages.
# Format: keyword -> list of (title, path, icon) tuples, most relevant first.
# Paths are relative to docs root (e.g., "/docs/concepts/agents")

RELATED_DOCS = {
    "agent": [
        ("Agents Concept", "/docs/concepts/agents", "robot"),
        ("Single Agent Guide", "/docs/guides/single-agent", "book-open"),
        ("Multi-Agent Guide", "/docs/guides/multi-agent", "users"),
        ("Agent Configuration", "/docs/configuration/agent-config", "gear"),
        ("Auto Agents", "/docs/features/autoagents", "wand-magic-sparkles"),
    ],
    "team": [
        ("AgentTeam Concept", "/docs/concepts/agentteam", "users"),
        ("Multi-Agent Guide", "/docs/guides/multi-agent", "book-open"),
        ("Orchestrator Worker", "/docs/features/orchestrator-worker", "sitemap"),
    ],
    "flow": [
        ("AgentFlow Concept", "/docs/concepts/agentflow", "diagram-project"),
        ("Workflow Patterns", "/docs/features/workflow-patterns", "shuffle"),
        ("Routing", "/docs/features/routing", "route"),
    ],
    "task": [
        ("Tasks Concept", "/docs/concepts/tasks", "list-check"),
        ("Task Configuration", "/docs/configuration/task-config", "gear"),
        ("Task Validation", "/docs/features/task-validation-feedback", "check-double"),
    ],
    "memory": [
        ("Memory Concept", "/docs/concepts/memory", "brain"),
        ("Memory Overview", "/docs/memory/overview", "database"),
        ("Memory Configuration", "/docs/configuration/memory-config", "gear"),
        ("Session Resume", "/docs/memory/session-resume", "rotate-right"),
    ],
    "knowledge": [
        ("Knowledge Concept", "/docs/concepts/knowledge", "book"),
        ("Knowledge Overview", "/docs/knowledge/overview", "database"),
        ("Knowledge Configuration", "/docs/configuration/knowledge-config", "gear"),
        ("Chat with PDF", "/docs/knowledge/chat-with-pdf", "file-pdf"),
    ],
    "rag": [
        ("RAG Concept", "/docs/concepts/rag", "magnifying-glass"),
        ("RAG Overview", "/docs/rag/overview", "database"),
        ("Chunking Strategies", "/docs/rag/strategies/overview", "scissors"),
    ],
    "tool": [
        ("Tools Concept", "/docs/concepts/tools", "wrench"),
        ("Create Custom Tools", "/docs/guides/tools/create-custom-tools", "plus"),
        ("Tool Development", "/docs/tutorials/advanced-tool-development", "code"),
    ],
    "llm": [
        ("Models Overview", "/docs/models", "microchip"),
        ("LLM Configuration", "/docs/configuration/llm-config", "gear"),
        ("Model Router", "/docs/features/model-router", "route"),
        ("Model Failover", "/docs/features/model-failover", "shield"),
    ],
    "hook": [
        ("Hooks Concept", "/docs/concepts/hooks", "anchor"),
        ("Hook Events", "/docs/features/hook-events", "bolt"),
        ("Callbacks", "/docs/features/callbacks", "phone"),
    ],
    "guardrail": [
        ("Guardrails Concept", "/docs/concepts/guardrails", "shield-halved"),
        ("Guardrails Feature", "/docs/features/guardrails", "shield"),
        ("Approval", "/docs/features/approval", "check"),
    ],
    "context": [
        ("Context Concept", "/docs/concepts/context", "layer-group"),
        ("Context Management", "/docs/features/context-management", "sliders"),
        ("Context Strategies", "/docs/features/context-strategies", "diagram-project"),
    ],
    "session": [
        ("Session Management", "/docs/concepts/session-management", "clock"),
        ("Sessions Feature", "/docs/features/sessions", "folder"),
        ("Session Persistence", "/docs/features/session-persistence", "database"),
    ],
    "persistence": [
        ("Persistence Overview", "/docs/persistence/overview", "hard-drive"),
        ("Databases Overview", "/docs/databases/overview", "database"),
        ("Session Resume", "/docs/persistence/session-resume", "rotate-right"),
    ],
    "mcp": [
        ("MCP Concept", "/docs/concepts/mcp", "server"),
        ("MCP Lifecycle", "/docs/features/mcp-lifecycle", "rotate"),
    ],
    "browser": [
        ("Browser Agent", "/docs/features/browser-agent", "globe"),
        ("Browser Deep Dive", "/docs/features/browser-agent-deep-dive", "magnifying-glass"),
    ],
    "async": [
        ("Async Feature", "/docs/features/async", "clock"),
        ("Background Tasks", "/docs/features/background-tasks", "spinner"),
        ("Async Jobs", "/docs/features/async-jobs", "list-check"),
    ],
    "workflow": [
        ("Workflows Feature", "/docs/features/workflows", "diagram-project"),
        ("YAML Workflows", "/docs/features/yaml-workflows", "file-code"),
        ("Workflow Patterns", "/docs/features/workflow-patterns", "shuffle"),
    ],
    "display": [
        ("Display System", "/docs/features/display-system", "display"),
        ("Display Callbacks", "/docs/features/display-callbacks", "phone"),
        ("Output Styles", "/docs/features/output-styles", "palette"),
    ],
    "config": [
        ("Configuration Overview", "/docs/configuration/index", "gear"),
        ("Agent Config", "/docs/configuration/agent-config", "robot"),
    ],
    "output": [
        ("Output Concept", "/docs/concepts/output", "file-export"),
        ("Output Configuration", "/docs/configuration/output-config", "gear"),
        ("Save Output", "/docs/features/save-output", "floppy-disk"),
    ],
    "profil": [
        ("Agent Profiles", "/docs/features/agent-profiles", "id-card"),
        ("Profiling", "/docs/features/profiling", "chart-line"),
    ],
    "plugin": [
        ("Plugins Feature", "/docs/features/plugins", "plug"),
    ],
    "recipe": [
        ("Recipes Concept", "/docs/concepts/recipes", "book-open"),
        ("Recipes Guide", "/docs/guides/recipes/index", "utensils"),
        ("Modular Recipes", "/docs/features/modular-recipes", "puzzle-piece"),
    ],
    "sandbox": [
        ("Sandbox Feature", "/docs/features/sandbox", "box"),
    ],
    "scheduler": [
        ("Background Tasks", "/docs/features/background-tasks", "clock"),
        ("Async Jobs", "/docs/features/async-jobs", "list-check"),
    ],
    "middleware": [
        ("Middleware Feature", "/docs/features/middleware", "layer-group"),
    ],
    "gateway": [
        ("Gateway Feature", "/docs/features/gateway", "tower-broadcast"),
    ],
    "endpoint": [
        ("Endpoints Code", "/docs/features/endpoints-code", "code"),
        ("Agent API Launch", "/docs/features/agent-api-launch", "rocket"),
    ],
    "integration": [
        ("LangChain Integration", "/docs/features/langchain", "link"),
        ("Langflow Integration", "/docs/integrations/langflow", "diagram-project"),
    ],
    "job": [
        ("Async Jobs", "/docs/features/async-jobs", "list-check"),
        ("Background Tasks", "/docs/features/background-tasks", "clock"),
    ],
    "learn": [
        ("Agent Learn", "/docs/concepts/agent-learn", "graduation-cap"),
        ("Learn Configuration", "/docs/configuration/learn-config", "gear"),
    ],
    "train": [
        ("Agent Train", "/docs/concepts/agent-train", "dumbbell"),
        ("Training", "/docs/train", "chart-line"),
    ],
    "chat": [
        ("Chat Feature", "/docs/features/chat", "comments"),
        ("Conversation Stores", "/docs/databases/overview", "database"),
    ],
    "image": [
        ("Image Generation", "/docs/features/image-generation", "image"),
        ("Multimodal", "/docs/features/multimodal", "photo-film"),
    ],
    "vision": [
        ("Multimodal", "/docs/features/multimodal", "eye"),
    ],
    "audio": [
        ("Multimodal", "/docs/features/multimodal", "volume-high"),
    ],
    "video": [
        ("Multimodal", "/docs/features/multimodal", "video"),
    ],
    "code": [
        ("Code Agent", "/docs/features/codeagent", "code"),
        ("Code Feature", "/docs/features/code", "terminal"),
    ],
    "eval": [
        ("Evaluation Concept", "/docs/concepts/evaluation", "gavel"),
        ("LLM as Judge", "/docs/features/llm-as-judge", "scale-balanced"),
        ("Evaluation Loop", "/docs/eval/evaluation-loop", "rotate"),
    ],
    "handoff": [
        ("Handoffs Concept", "/docs/concepts/handoffs", "hand-holding"),
        ("Handoffs Feature", "/docs/features/handoffs", "arrow-right-arrow-left"),
    ],
    "skill": [
        ("Skills Concept", "/docs/concepts/skills", "wand-magic-sparkles"),
        ("Skills Feature", "/docs/features/skills", "star"),
    ],
    "replay": [
        ("Replay Feature", "/features/replay", "rotate-left"),
    ],
    "cache": [
        ("Caching Concept", "/docs/concepts/caching", "database"),
    ],
    "planning": [
        ("Planning Concept", "/docs/concepts/planning", "map"),
        ("Planning Mode", "/docs/features/planning-mode", "diagram-project"),
        ("Planning Configuration", "/docs/configuration/planning-config", "gear"),
    ],
    "reflection": [
        ("Reflection Concept", "/docs/concepts/reflection", "mirror"),
        ("Self Reflection", "/docs/features/selfreflection", "brain"),
        ("Reflection Configuration", "/docs/configuration/reflection-config", "gear"),
    ],
    "reasoning": [
        ("Reasoning Feature", "/docs/features/reasoning", "brain"),
        ("Reasoning Extract", "/docs/features/reasoning-extract", "lightbulb"),
    ],
}
# TypeScript SDK links - Comprehensive mapping for 143+ JS/TS pages
TYPESCRIPT_RELATED_DOCS = {
    # Core Agent - links to main JS guides
    "agent": [
        ("JS Agent Guide", "/docs/js/agent", "robot"),
        ("JS Agents", "/docs/js/agents", "users"),
        ("JS Auto Agents", "/docs/js/auto-agents", "wand-magic-sparkles"),
        ("JS Agent Team", "/docs/js/agent-team", "users"),
        ("JS Agent Flow", "/docs/js/agent-flow", "diagram-project"),
    ],
    # Auto & Team
    "auto": [
        ("JS Auto Agents", "/docs/js/auto-agents", "robot"),
        ("TS Auto Agents CLI", "/docs/js/auto-agents-cli", "terminal"),
    ],
    "team": [
        ("JS Agent Team", "/docs/js/agent-team", "users"),
        ("JS Teams", "/docs/js/teams", "users"),
        ("JS Handoffs", "/docs/js/handoffs", "arrow-right-arrow-left"),
    ],
    # Tools
    "tool": [
        ("JS Tools", "/docs/js/tools", "wrench"),
        ("JS Tools CLI", "/docs/js/tools-cli", "terminal"),
        ("JS Custom Tools", "/docs/js/customtools", "plus"),
        ("JS MCP Tools", "/docs/js/mcp-tools", "plug"),
    ],
    # Memory & Cache
    "memory": [
        ("JS Memory", "/docs/js/memory", "database"),
        ("JS Memory CLI", "/docs/js/memory-cli", "terminal"),
        ("JS Memory Hooks", "/docs/js/memory-hooks", "anchor"),
        ("JS Cache", "/docs/js/cache-cli", "hard-drive"),
    ],
    "cache": [
        ("JS Cache CLI", "/docs/js/cache-cli", "hard-drive"),
        ("JS Memory", "/docs/js/memory", "database"),
    ],
    "session": [
        ("JS Sessions", "/docs/js/sessions", "clock"),
        ("JS Sessions CLI", "/docs/js/sessions-cli", "terminal"),
        ("JS Hierarchy Session", "/docs/js/hierarchy-session", "sitemap"),
    ],
    # Database
    "database": [
        ("JS Database", "/docs/js/database", "database"),
        ("JS Database CLI", "/docs/js/database-cli", "terminal"),
        ("JS Postgres", "/docs/js/postgres", "database"),
        ("JS Redis", "/docs/js/redis", "database"),
    ],
    "db": [
        ("JS Database", "/docs/js/database", "database"),
        ("JS NL Postgres", "/docs/js/nl-postgres", "database"),
    ],
    "postgres": [
        ("JS Postgres", "/docs/js/postgres", "database"),
        ("JS NL Postgres", "/docs/js/nl-postgres", "database"),
    ],
    "redis": [
        ("JS Redis", "/docs/js/redis", "database"),
    ],
    # Workflow & Planning
    "workflow": [
        ("JS Workflows", "/docs/js/workflows", "diagram-project"),
        ("JS Workflows CLI", "/docs/js/workflows-cli", "terminal"),
        ("JS Workflow Hooks", "/docs/js/workflow-hooks", "anchor"),
        ("JS Planning", "/docs/js/planning", "map"),
    ],
    "planning": [
        ("JS Planning", "/docs/js/planning", "map"),
        ("JS Planning CLI", "/docs/js/planning-cli", "terminal"),
    ],
    "flow": [
        ("JS Agent Flow", "/docs/js/agent-flow", "diagram-project"),
        ("JS Flow", "/docs/js/flow", "route"),
        ("JS Routing", "/docs/js/routing", "arrows-split"),
    ],
    # Routing
    "router": [
        ("JS Router Agent", "/docs/js/router-agent", "arrows-split"),
        ("JS Router Agent CLI", "/docs/js/router-agent-cli", "terminal"),
        ("JS Routing", "/docs/js/routing", "route"),
    ],
    "rout": [
        ("JS Routing", "/docs/js/routing", "route"),
        ("JS Router Agent", "/docs/js/router-agent", "arrows-split"),
    ],
    # Handoffs
    "handoff": [
        ("JS Handoffs", "/docs/js/handoffs", "arrow-right-arrow-left"),
        ("JS Agent Team", "/docs/js/agent-team", "users"),
    ],
    # Context
    "context": [
        ("JS Context Manager", "/docs/js/context-manager", "layer-group"),
        ("JS Context Manager CLI", "/docs/js/context-manager-cli", "terminal"),
    ],
    # RAG & Knowledge
    "rag": [
        ("JS RAG Agent", "/docs/js/rag-agent", "magnifying-glass"),
        ("JS RAG Agent CLI", "/docs/js/rag-agent-cli", "terminal"),
        ("JS Graph RAG", "/docs/js/graph-rag", "git-branch"),
        ("JS Vector Stores", "/docs/js/vector-stores", "database"),
    ],
    "graph": [
        ("JS Graph RAG", "/docs/js/graph-rag", "git-branch"),
    ],
    "vector": [
        ("JS Vector Stores", "/docs/js/vector-stores", "database"),
        ("JS Embeddings", "/docs/js/embeddings", "code"),
    ],
    "embed": [
        ("JS Embeddings", "/docs/js/embeddings", "code"),
        ("JS Embeddings CLI", "/docs/js/embeddings-cli", "terminal"),
    ],
    "knowledge": [
        ("JS Knowledge Base", "/docs/js/knowledge-base", "book"),
        ("JS Knowledge Base CLI", "/docs/js/knowledge-base-cli", "terminal"),
    ],
    "chunk": [
        ("JS Chunking", "/docs/js/chunking", "scissors"),
        ("JS Chunking CLI", "/docs/js/chunking-cli", "terminal"),
    ],
    "retriev": [
        ("JS Retrieval", "/docs/js/retrieval", "search"),
        ("JS RAG Agent", "/docs/js/rag-agent", "magnifying-glass"),
    ],
    "query": [
        ("JS Query Rewriter", "/docs/js/query-rewriter", "pen"),
        ("JS Query Rewriter CLI", "/docs/js/query-rewriter-cli", "terminal"),
    ],
    "rerank": [
        ("JS Reranking", "/docs/js/reranking", "list-ol"),
    ],
    # Prompts & Templates
    "prompt": [
        ("JS Prompt Expander", "/docs/js/prompt-expander", "message"),
        ("JS Prompt Expander CLI", "/docs/js/prompt-expander-cli", "terminal"),
        ("JS Template Catalog", "/docs/js/template-catalog", "file-code"),
    ],
    "template": [
        ("JS Template Catalog", "/docs/js/template-catalog", "file-code"),
        ("JS Template Catalog CLI", "/docs/js/template-catalog-cli", "terminal"),
    ],
    # Guardrails & Security
    "guard": [
        ("JS Guardrails", "/docs/js/guardrails", "shield"),
        ("JS Guardrails CLI", "/docs/js/guardrails-cli", "terminal"),
        ("JS LLM Guardrail", "/docs/js/llm-guardrail", "shield-halved"),
    ],
    "guardrail": [
        ("JS Guardrails", "/docs/js/guardrails", "shield"),
        ("JS LLM Guardrail", "/docs/js/llm-guardrail", "shield-halved"),
    ],
    "security": [
        ("JS Security", "/docs/js/security", "lock"),
        ("JS MCP Security", "/docs/js/mcp-security", "shield"),
        ("JS Sandbox", "/docs/js/sandbox", "box"),
    ],
    "approval": [
        ("JS Approval", "/docs/js/approval", "check"),
    ],
    # Hooks & Events
    "hook": [
        ("JS Hooks Manager", "/docs/js/hooks-manager", "anchor"),
        ("JS Memory Hooks", "/docs/js/memory-hooks", "database"),
        ("JS Workflow Hooks", "/docs/js/workflow-hooks", "diagram-project"),
    ],
    "event": [
        ("JS Events", "/docs/js/events", "bolt"),
    ],
    "callback": [
        ("JS Callbacks", "/docs/js/callbacks", "phone"),
    ],
    # Observability
    "observ": [
        ("JS Observability", "/docs/js/observability", "eye"),
        ("JS Observability CLI", "/docs/js/observability-cli", "terminal"),
    ],
    "telemetry": [
        ("JS Telemetry", "/docs/js/telemetry", "signal"),
        ("JS Telemetry CLI", "/docs/js/telemetry-cli", "terminal"),
    ],
    "monitor": [
        ("JS Performance Monitor", "/docs/js/performance-monitor", "chart-line"),
        ("JS Performance Monitor CLI", "/docs/js/performance-monitor-cli", "terminal"),
    ],
    "benchmark": [
        ("JS Benchmarks", "/docs/js/benchmarks", "gauge"),
        ("JS Benchmarks CLI", "/docs/js/benchmarks-cli", "terminal"),
    ],
    # Multimodal
    "voice": [
        ("JS Voice", "/docs/js/voice", "mic"),
        ("JS Voice CLI", "/docs/js/voice-cli", "terminal"),
    ],
    "audio": [
        ("JS Audio", "/docs/js/audio", "volume-high"),
        ("JS Voice", "/docs/js/voice", "mic"),
    ],
    "image": [
        ("JS Image Agent", "/docs/js/image-agent", "image"),
        ("JS Image Agent CLI", "/docs/js/image-agent-cli", "terminal"),
    ],
    "vision": [
        ("JS Vision", "/docs/js/vision", "eye"),
    ],
    "video": [
        ("JS Video", "/docs/js/video", "video"),
    ],
    "multimodal": [
        ("JS Multimodal Agent", "/docs/js/multimodal-agent", "photo-film"),
        ("JS Multimodal Agent CLI", "/docs/js/multimodal-agent-cli", "terminal"),
    ],
    # Research & Deep Research
    "research": [
        ("JS Deep Research", "/docs/js/deep-research", "search"),
        ("JS Deep Research CLI", "/docs/js/deep-research-cli", "terminal"),
    ],
    "search": [
        ("JS Deep Research", "/docs/js/deep-research", "search"),
        ("JS Web", "/docs/js/web", "globe"),
    ],
    # Output & Structured
    "output": [
        ("JS Output", "/docs/js/output", "file-export"),
        ("JS Structured Output", "/docs/js/structured-output", "code"),
        ("JS Structured Output CLI", "/docs/js/structured-output-cli", "terminal"),
    ],
    "structured": [
        ("JS Structured Output", "/docs/js/structured-output", "code"),
    ],
    # Async & Jobs
    "async": [
        ("JS Async Jobs", "/docs/js/async-jobs", "clock"),
        ("JS Async Jobs CLI", "/docs/js/async-jobs-cli", "terminal"),
        ("TypeScript Async", "/docs/js/typescript-async", "clock"),
    ],
    "job": [
        ("JS Jobs", "/docs/js/jobs", "list-check"),
        ("JS Async Jobs", "/docs/js/async-jobs", "clock"),
        ("JS Background Tasks", "/docs/js/background-tasks", "spinner"),
    ],
    "background": [
        ("JS Background Tasks", "/docs/js/background-tasks", "spinner"),
        ("JS Background Tasks CLI", "/docs/js/background-tasks-cli", "terminal"),
    ],
    "schedul": [
        ("JS Scheduler", "/docs/js/scheduler", "calendar"),
        ("JS Scheduler CLI", "/docs/js/scheduler-cli", "terminal"),
    ],
    # Error & Failover
    "failover": [
        ("JS Failover", "/docs/js/failover", "shield"),
    ],
    # Execution & Tasks
    "execut": [
        ("JS Execution", "/docs/js/execution", "play"),
    ],
    "task": [
        ("JS Tasks", "/docs/js/tasks", "list-check"),
        ("JS Auto Agents", "/docs/js/auto-agents", "robot"),
    ],
    # Reflection & Reasoning
    "reflect": [
        ("JS Reflection", "/docs/js/reflection", "mirror"),
    ],
    # Files & Documents
    "file": [
        ("JS Files", "/docs/js/files", "file"),
    ],
    "ocr": [
        ("JS OCR", "/docs/js/ocr", "file-image"),
    ],
    # MCP & Providers
    "mcp": [
        ("JS MCP Tools", "/docs/js/mcp-tools", "plug"),
        ("JS MCP Tools CLI", "/docs/js/mcp-tools-cli", "terminal"),
        ("JS MCP Security", "/docs/js/mcp-security", "shield"),
        ("JS Resources", "/docs/js/resources", "folder"),
    ],
    "llm": [
        ("JS Providers", "/docs/js/providers", "server"),
        ("JS Providers CLI", "/docs/js/providers-cli", "terminal"),
        ("JS Provider Registry", "/docs/js/provider-registry", "list"),
    ],
    "provider": [
        ("JS Providers", "/docs/js/providers", "server"),
        ("JS Provider Registry", "/docs/js/provider-registry", "list"),
    ],
    "model": [
        ("JS Providers", "/docs/js/providers", "server"),
    ],
    # Bots & Integrations
    "bot": [
        ("JS Bots", "/docs/js/bots", "robot"),
        ("JS Slackbot Agent", "/docs/js/slackbot-agent", "slack"),
    ],
    "slack": [
        ("JS Slackbot Agent", "/docs/js/slackbot-agent", "slack"),
        ("JS Slackbot Agent CLI", "/docs/js/slackbot-agent-cli", "terminal"),
    ],
    "pubsub": [
        ("JS PubSub", "/docs/js/pubsub", "tower-broadcast"),
    ],
    # Server & Middleware
    "server": [
        ("JS Server Adapters", "/docs/js/server-adapters", "server"),
        ("JS Server Adapters CLI", "/docs/js/server-adapters-cli", "terminal"),
    ],
    "middleware": [
        ("JS Middleware", "/docs/js/middleware", "layer-group"),
    ],
    # Evaluation
    "eval": [
        ("JS Evaluation", "/docs/js/evaluation", "gavel"),
        ("JS Evaluation CLI", "/docs/js/evaluation-cli", "terminal"),
        ("JS Eval Results", "/docs/js/eval-results", "chart-line"),
    ],
    "criteria": [
        ("JS Criteria", "/docs/js/criteria", "check-double"),
    ],
    "attrib": [
        ("JS Attribution", "/docs/js/attribution", "quote-left"),
        ("JS Attribution CLI", "/docs/js/attribution-cli", "terminal"),
    ],
    "citat": [
        ("JS Citations", "/docs/js/citations", "quote-left"),
    ],
    # Streaming & Realtime
    "streaming": [
        ("JS Streaming", "/docs/js/streaming", "wave-square"),
        ("JS Streaming CLI", "/docs/js/streaming-cli", "terminal"),
    ],
    "realtime": [
        ("JS Realtime", "/docs/js/realtime", "clock"),
    ],
    # CLI & Config
    "cli": [
        ("JS CLI", "/docs/js/cli", "terminal"),
        ("JS Agent CLI", "/docs/js/agent-cli", "terminal"),
        ("JS Agents CLI", "/docs/js/agents-cli", "terminal"),
    ],
    "config": [
        ("TypeScript Guide", "/docs/js/typescript", "book-open"),
        ("JS Development", "/docs/js/development", "code"),
    ],
    # Sandbox & Code
    "sandbox": [
        ("JS Sandbox", "/docs/js/sandbox", "box"),
    ],
    "code": [
        ("JS Computer Use", "/docs/js/computer-use", "display"),
        ("JS Computer Use CLI", "/docs/js/computer-use-cli", "terminal"),
    ],
    "computer": [
        ("JS Computer Use", "/docs/js/computer-use", "display"),
    ],
    # Plugins & Skills
    "plugin": [
        ("JS Plugins", "/docs/js/plugins", "plug"),
    ],
    "skill": [
        ("JS Skills", "/docs/js/skills", "wand-magic-sparkles"),
        ("JS Skills CLI", "/docs/js/skills-cli", "terminal"),
    ],
    # Tokens & Optimization
    "token": [
        ("JS Token Management", "/docs/js/token-management", "coins"),
    ],
    "optim": [
        ("JS Optimizer", "/docs/js/optimizer", "chart-line"),
    ],
    # Loops
    "loop": [
        ("JS Loops", "/docs/js/loops", "rotate"),
    ],
    # Autonomy
    "autonom": [
        ("JS Autonomy", "/docs/js/autonomy", "robot"),
    ],
    # TypeScript Specific
    "typescript": [
        ("TypeScript Guide", "/docs/js/typescript", "book-open"),
        ("TypeScript Async", "/docs/js/typescript-async", "clock"),
    ],
    # Node.js & Next.js
    "node": [
        ("Node.js Guide", "/docs/js/nodejs", "node-js"),
    ],
    "next": [
        ("Next.js Guide", "/docs/js/nextjs", "react"),
    ],
    # AgentOS
    "agentos": [
        ("JS AgentOS", "/docs/js/agentos", "robot"),
    ],
    # AI SDK
    "ai": [
        ("JS AI SDK", "/docs/js/ai-sdk", "brain"),
        ("JS AI SDK CLI", "/docs/js/ai-sdk-cli", "terminal"),
    ],
}

# Rust SDK links to Rust-specific docs - Comprehensive mapping for 89 pages
RUST_RELATED_DOCS = {
    # Core Agent
    "agent": [
        ("Rust Agent", "/docs/rust/agent", "robot"),
        ("Rust Overview", "/docs/rust/overview", "book-open"),
        ("Rust Quickstart", "/docs/rust/quickstart", "rocket"),
        ("Rust Installation", "/docs/rust/installation", "download"),
        ("Rust Autonomy", "/docs/rust/autonomy", "wand-magic-sparkles"),
    ],
    # Tools
    "tool": [
        ("Rust Tools", "/docs/rust/tools", "wrench"),
        ("Rust Code Execution", "/docs/rust/code-execution", "terminal"),
        ("Rust Web Search", "/docs/rust/web-search", "search"),
    ],
    # Memory & Knowledge
    "memory": [
        ("Rust Memory", "/docs/rust/memory", "database"),
        ("Rust Sessions", "/docs/rust/sessions", "clock"),
        ("Rust Knowledge", "/docs/rust/knowledge", "book"),
    ],
    "knowledge": [
        ("Rust Knowledge", "/docs/rust/knowledge", "book"),
        ("Rust Documents", "/docs/rust/documents", "file-lines"),
        ("Rust RAG", "/docs/rust/rag", "magnifying-glass"),
    ],
    # Workflow & Orchestration
    "workflow": [
        ("Rust Workflows", "/docs/rust/workflows", "diagram-project"),
        ("Rust Agent Flow", "/docs/rust/agent-flow", "route"),
        ("Rust Agent Team", "/docs/rust/agent-team", "users"),
        ("Rust Process", "/docs/rust/process", "gears"),
    ],
    "team": [
        ("Rust Agent Team", "/docs/rust/agent-team", "users"),
        ("Rust Handoffs", "/docs/rust/handoffs", "arrow-right-arrow-left"),
        ("Rust A2A", "/docs/rust/a2a", "arrows-left-right"),
    ],
    "flow": [
        ("Rust Agent Flow", "/docs/rust/agent-flow", "diagram-project"),
        ("Rust Flow", "/docs/rust/flow", "route"),
        ("Rust Routing", "/docs/rust/routing", "route"),
        ("Rust Conditions", "/docs/rust/conditions", "code-branch"),
    ],
    # Rust Overview/Index
    "rust": [
        ("Rust Overview", "/docs/rust/overview", "book-open"),
        ("Rust SDK", "/docs/rust/rust", "rust"),
        ("Rust Quickstart", "/docs/rust/quickstart", "rocket"),
    ],
    "task": [
        ("Rust Tasks", "/docs/rust/tasks", "list-check"),
        ("Rust Execution", "/docs/rust/execution", "play"),
    ],
    # Safety & Hooks
    "hook": [
        ("Rust Hooks", "/docs/rust/hooks", "anchor"),
        ("Rust Events", "/docs/rust/events", "bolt"),
        ("Rust Callbacks", "/docs/rust/callbacks", "phone"),
    ],
    "guardrail": [
        ("Rust Guardrails", "/docs/rust/guardrails", "shield"),
        ("Rust Approval", "/docs/rust/approval", "check"),
        ("Rust Security", "/docs/rust/security", "lock"),
    ],
    "guard": [
        ("Rust Guardrails", "/docs/rust/guardrails", "shield"),
    ],
    "approval": [
        ("Rust Approval", "/docs/rust/approval", "check"),
        ("Rust Guardrails", "/docs/rust/guardrails", "shield"),
    ],
    "security": [
        ("Rust Security", "/docs/rust/security", "lock"),
        ("Rust Sandbox", "/docs/rust/sandbox", "box"),
    ],
    # MCP & Integrations
    "mcp": [
        ("Rust MCP", "/docs/rust/mcp", "plug"),
        ("Rust Resources", "/docs/rust/resources", "folder"),
    ],
    # LLM & Providers
    "llm": [
        ("Rust LLM", "/docs/rust/llm", "microchip"),
        ("Rust Providers", "/docs/rust/providers", "server"),
        ("Rust Failover", "/docs/rust/failover", "shield"),
    ],
    "provider": [
        ("Rust Providers", "/docs/rust/providers", "server"),
        ("Rust LLM", "/docs/rust/llm", "microchip"),
    ],
    "model": [
        ("Rust LLM", "/docs/rust/llm", "microchip"),
        ("Rust Providers", "/docs/rust/providers", "server"),
    ],
    # Context & Session
    "context": [
        ("Rust Context Management", "/docs/rust/context-management", "layer-group"),
        ("Rust Token Management", "/docs/rust/token-management", "coins"),
    ],
    "session": [
        ("Rust Sessions", "/docs/rust/sessions", "clock"),
        ("Rust Memory", "/docs/rust/memory", "database"),
    ],
    # Handoffs & A2A
    "handoff": [
        ("Rust Handoffs", "/docs/rust/handoffs", "arrow-right-arrow-left"),
        ("Rust A2A", "/docs/rust/a2a", "arrows-left-right"),
    ],
    "a2a": [
        ("Rust A2A", "/docs/rust/a2a", "arrows-left-right"),
        ("Rust Agent-to-Agent", "/docs/rust/agent-to-agent-a2a", "users"),
    ],
    # Streaming & Real-time
    "streaming": [
        ("Rust Streaming", "/docs/rust/streaming", "wave-square"),
        ("Rust Realtime", "/docs/rust/realtime", "clock"),
        ("Rust Display", "/docs/rust/display", "display"),
    ],
    "realtime": [
        ("Rust Realtime", "/docs/rust/realtime", "clock"),
        ("Rust Streaming", "/docs/rust/streaming", "wave-square"),
    ],
    # Observability
    "trace": [
        ("Rust Tracing", "/docs/rust/tracing", "chart-line"),
        ("Rust Telemetry", "/docs/rust/telemetry", "signal"),
    ],
    "telemetry": [
        ("Rust Telemetry", "/docs/rust/telemetry", "signal"),
        ("Rust Tracing", "/docs/rust/tracing", "chart-line"),
    ],
    # Configuration
    "config": [
        ("Rust Configuration", "/docs/rust/configuration", "gear"),
        ("Rust Installation", "/docs/rust/installation", "download"),
    ],
    # CLI
    "cli": [
        ("Rust CLI", "/docs/rust/cli", "terminal"),
        ("Rust Quickstart", "/docs/rust/quickstart", "rocket"),
    ],
    "command": [
        ("Rust CLI", "/docs/rust/cli", "terminal"),
    ],
    # Multimodal
    "image": [
        ("Rust Image", "/docs/rust/image", "image"),
        ("Rust Vision", "/docs/rust/vision", "eye"),
    ],
    "vision": [
        ("Rust Vision", "/docs/rust/vision", "eye"),
        ("Rust Image", "/docs/rust/image", "image"),
    ],
    "audio": [
        ("Rust Audio", "/docs/rust/audio", "volume-high"),
    ],
    "video": [
        ("Rust Video", "/docs/rust/video", "video"),
    ],
    # RAG & Knowledge
    "rag": [
        ("Rust RAG", "/docs/rust/rag", "magnifying-glass"),
        ("Rust Retrieval", "/docs/rust/retrieval", "search"),
        ("Rust Vector Store", "/docs/rust/vector-store", "database"),
        ("Rust Chunking", "/docs/rust/chunking", "scissors"),
    ],
    "embed": [
        ("Rust Embeddings", "/docs/rust/embeddings", "code"),
        ("Rust Embedding", "/docs/rust/embedding", "code"),
        ("Rust Vector Store", "/docs/rust/vector-store", "database"),
    ],
    "vector": [
        ("Rust Vector Store", "/docs/rust/vector-store", "database"),
        ("Rust Embeddings", "/docs/rust/embeddings", "code"),
    ],
    "chunk": [
        ("Rust Chunking", "/docs/rust/chunking", "scissors"),
        ("Rust RAG", "/docs/rust/rag", "magnifying-glass"),
    ],
    "retriev": [
        ("Rust Retrieval", "/docs/rust/retrieval", "search"),
        ("Rust Query", "/docs/rust/query", "magnifying-glass"),
    ],
    "query": [
        ("Rust Query", "/docs/rust/query", "magnifying-glass"),
        ("Rust RAG", "/docs/rust/rag", "magnifying-glass"),
    ],
    # Planning & Reasoning
    "planning": [
        ("Rust Planning", "/docs/rust/planning", "map"),
        ("Rust Reasoning", "/docs/rust/reasoning", "brain"),
    ],
    "reason": [
        ("Rust Reasoning", "/docs/rust/reasoning", "brain"),
        ("Rust Thinking", "/docs/rust/thinking", "lightbulb"),
    ],
    "think": [
        ("Rust Thinking", "/docs/rust/thinking", "lightbulb"),
        ("Rust Reasoning", "/docs/rust/reasoning", "brain"),
    ],
    "reflect": [
        ("Rust Reflection", "/docs/rust/reflection", "mirror"),
        ("Rust Self-Reflection", "/docs/rust/self-reflection", "brain"),
    ],
    # Evaluation
    "eval": [
        ("Rust Evaluation", "/docs/rust/evaluation", "gavel"),
        ("Rust Criteria", "/docs/rust/criteria", "check-double"),
    ],
    "criteria": [
        ("Rust Criteria", "/docs/rust/criteria", "check-double"),
        ("Rust Evaluation", "/docs/rust/evaluation", "gavel"),
    ],
    # Output & Display
    "output": [
        ("Rust Output", "/docs/rust/output", "file-export"),
        ("Rust Structured Output", "/docs/rust/structured-output", "code"),
        ("Rust Display", "/docs/rust/display", "display"),
    ],
    "display": [
        ("Rust Display", "/docs/rust/display", "display"),
        ("Rust Output", "/docs/rust/output", "file-export"),
    ],
    "structured": [
        ("Rust Structured Output", "/docs/rust/structured-output", "code"),
    ],
    # Error Handling
    "error": [
        ("Rust Error Handling", "/docs/rust/error-handling", "triangle-exclamation"),
        ("Rust Retry", "/docs/rust/retry", "rotate-right"),
        ("Rust Failover", "/docs/rust/failover", "shield"),
    ],
    "retry": [
        ("Rust Retry", "/docs/rust/retry", "rotate-right"),
        ("Rust Failover", "/docs/rust/failover", "shield"),
    ],
    "failover": [
        ("Rust Failover", "/docs/rust/failover", "shield"),
        ("Rust Retry", "/docs/rust/retry", "rotate-right"),
    ],
    # Execution Modes
    "parallel": [
        ("Rust Parallel Execution", "/docs/rust/parallel-execution", "arrows-split"),
        ("Rust Process", "/docs/rust/process", "gears"),
    ],
    "async": [
        ("Rust Execution", "/docs/rust/execution", "play"),
        ("Rust Parallel Execution", "/docs/rust/parallel-execution", "arrows-split"),
    ],
    "loop": [
        ("Rust Loops", "/docs/rust/loops", "rotate"),
        ("Rust Conditions", "/docs/rust/conditions", "code-branch"),
    ],
    # Routing
    "rout": [
        ("Rust Routing", "/docs/rust/routing", "route"),
        ("Rust Router", "/docs/rust/router", "arrows-split"),
        ("Rust Conditions", "/docs/rust/conditions", "code-branch"),
    ],
    "condition": [
        ("Rust Conditions", "/docs/rust/conditions", "code-branch"),
        ("Rust Routing", "/docs/rust/routing", "route"),
    ],
    # Web & Browser
    "web": [
        ("Rust Web", "/docs/rust/web", "globe"),
        ("Rust Web Search", "/docs/rust/web-search", "search"),
    ],
    "search": [
        ("Rust Web Search", "/docs/rust/web-search", "search"),
        ("Rust Query", "/docs/rust/query", "magnifying-glass"),
    ],
    # Files & Documents
    "file": [
        ("Rust Files", "/docs/rust/files", "file"),
        ("Rust Documents", "/docs/rust/documents", "file-lines"),
    ],
    "document": [
        ("Rust Documents", "/docs/rust/documents", "file-lines"),
        ("Rust Files", "/docs/rust/files", "file"),
        ("Rust OCR", "/docs/rust/ocr", "file-image"),
    ],
    "ocr": [
        ("Rust OCR", "/docs/rust/ocr", "file-image"),
        ("Rust Documents", "/docs/rust/documents", "file-lines"),
    ],
    # Prompts & Templates
    "prompt": [
        ("Rust Prompts", "/docs/rust/prompts", "message"),
        ("Rust Templates", "/docs/rust/templates", "file-code"),
    ],
    "template": [
        ("Rust Templates", "/docs/rust/templates", "file-code"),
        ("Rust Prompts", "/docs/rust/prompts", "message"),
    ],
    # Database
    "database": [
        ("Rust Database", "/docs/rust/database", "database"),
        ("Rust Vector Store", "/docs/rust/vector-store", "database"),
    ],
    "db": [
        ("Rust Database", "/docs/rust/database", "database"),
    ],
    # Plugins & Skills
    "plugin": [
        ("Rust Plugins", "/docs/rust/plugins", "plug"),
    ],
    "skill": [
        ("Rust Skills", "/docs/rust/skills", "wand-magic-sparkles"),
    ],
    # Sandbox & Code
    "sandbox": [
        ("Rust Sandbox", "/docs/rust/sandbox", "box"),
        ("Rust Code Execution", "/docs/rust/code-execution", "terminal"),
    ],
    "code": [
        ("Rust Code Execution", "/docs/rust/code-execution", "terminal"),
        ("Rust Sandbox", "/docs/rust/sandbox", "box"),
    ],
    # Gateway & API
    "gateway": [
        ("Rust Gateway", "/docs/rust/gateway", "tower-broadcast"),
    ],
    "api": [
        ("Rust Gateway", "/docs/rust/gateway", "tower-broadcast"),
        ("Rust Quickstart", "/docs/rust/quickstart", "rocket"),
    ],
    # Bots & UI
    "bot": [
        ("Rust Bots", "/docs/rust/bots", "robot"),
        ("Rust AGUI", "/docs/rust/agui", "display"),
    ],
    "agui": [
        ("Rust AGUI", "/docs/rust/agui", "display"),
        ("Rust Agent UI", "/docs/rust/agent-ui-agui", "display"),
    ],
    "ui": [
        ("Rust Agent UI", "/docs/rust/agent-ui-agui", "display"),
        ("Rust AGUI", "/docs/rust/agui", "display"),
    ],
    # Budget & Resources
    "budget": [
        ("Rust Budget", "/docs/rust/budget", "wallet"),
        ("Rust Token Management", "/docs/rust/token-management", "coins"),
    ],
    "token": [
        ("Rust Token Management", "/docs/rust/token-management", "coins"),
        ("Rust Budget", "/docs/rust/budget", "wallet"),
    ],
    # Optimizer
    "optim": [
        ("Rust Optimizer", "/docs/rust/optimizer", "chart-line"),
    ],
    # Auto & Generation
    "auto": [
        ("Rust Auto Generation", "/docs/rust/auto-generation", "wand-magic-sparkles"),
        ("Rust Autonomy", "/docs/rust/autonomy", "robot"),
    ],
    "generat": [
        ("Rust Auto Generation", "/docs/rust/auto-generation", "wand-magic-sparkles"),
    ],
    # Policy
    "policy": [
        ("Rust Policy", "/docs/rust/policy", "file-shield"),
        ("Rust Security", "/docs/rust/security", "lock"),
    ],
    # Citations
    "citat": [
        ("Rust Citations", "/docs/rust/citations", "quote-left"),
    ],
}


def get_related_docs(name: str, max_items: int = 5, package: str = "python") -> list:
    """Find related documentation based on keywords in the name.
    
    Args:
        name: Class, function, or module name to find related docs for
        max_items: Maximum number of related docs to return
        package: Package name to determine which mapping to use
        
    Returns:
        List of (title, path, icon) tuples, most relevant first
    """
    name_lower = name.lower()
    related = []
    seen_paths = set()
    
    # Select the appropriate mapping based on package
    if package == "typescript":
        docs_map = TYPESCRIPT_RELATED_DOCS
    elif package == "rust":
        docs_map = RUST_RELATED_DOCS
    else:
        docs_map = RELATED_DOCS  # Python packages use the main mapping
    
    # Check each keyword against the name
    for keyword, docs in docs_map.items():
        if keyword in name_lower:
            for doc in docs:
                if doc[1] not in seen_paths:
                    related.append(doc)
                    seen_paths.add(doc[1])
    
    return related[:max_items]


def render_related_section(name: str, max_items: int = 5, package: str = "python") -> str:
    """Render a CardGroup section with related documentation links.
    
    Args:
        name: Class, function, or module name
        max_items: Maximum related items to show
        package: Package name to determine which links to use
        
    Returns:
        MDX string with CardGroup, or empty string if no related docs
    """
    related = get_related_docs(name, max_items, package)
    if not related:
        return ""
    
    cards = []
    for title, path, icon in related:
        cards.append(f'  <Card title="{title}" icon="{icon}" href="{path}" />')
    
    return f"""

---

## Related Documentation

<CardGroup cols={{2}}>
{chr(10).join(cards)}
</CardGroup>
"""


def render_source_link(source_file: str, source_line: int, github_repo: str) -> str:
    """Render a 'View Source on GitHub' link.
    
    Args:
        source_file: Relative path to source file
        source_line: Line number in source
        github_repo: Base GitHub repo URL
        
    Returns:
        MDX string with source link, or empty string if no source info
    """
    if not source_file or not github_repo:
        return ""
    
    line_anchor = f"#L{source_line}" if source_line > 0 else ""
    github_url = f"{github_repo}/{source_file}{line_anchor}"
    
    return f"""
## Source

<Card title="View on GitHub" icon="github" href="{github_url}">
  `{source_file}` at line {source_line}
</Card>
"""


def render_notes_section(notes: str) -> str:
    """Render a Notes/More Information section.
    
    Args:
        notes: Notes text from docstring
        
    Returns:
        MDX string with notes section, or empty string if no notes
    """
    if not notes:
        return ""
    
    return f"""
## Notes

{notes}
"""


def render_see_also_section(see_also: list) -> str:
    """Render a See Also section with cross-references.
    
    Args:
        see_also: List of (name, description) tuples
        
    Returns:
        MDX string with see also section, or empty string if none
    """
    if not see_also:
        return ""
    
    items = []
    for name, desc in see_also:
        if desc:
            items.append(f"- **`{name}`**: {desc}")
        else:
            items.append(f"- **`{name}`**")
    
    return f"""
## See Also

{chr(10).join(items)}
"""


def render_uses_section(calls: list) -> str:
    """Render a 'Uses' section showing what functions this code calls.
    
    Args:
        calls: List of function/method names that are called
        
    Returns:
        MDX string with uses section, or empty string if none
    """
    if not calls:
        return ""
    
    items = [f"- `{call}`" for call in calls]
    
    return f"""
## Uses

{chr(10).join(items)}
"""


def render_used_by_section(used_by: list) -> str:
    """Render a 'Used By' section showing what code calls this function.
    
    Args:
        used_by: List of (caller_name, caller_path) tuples
        
    Returns:
        MDX string with used by section, or empty string if none
    """
    if not used_by:
        return ""
    
    items = []
    for caller_name, caller_path in used_by:
        if caller_path:
            items.append(f"- [`{caller_name}`]({caller_path})")
        else:
            items.append(f"- `{caller_name}`")
    
    return f"""
## Used By

{chr(10).join(items)}
"""


# =============================================================================
# AST FUNCTION CALL EXTRACTION
# =============================================================================

class FunctionCallVisitor(ast.NodeVisitor):
    """Extract function/method calls from an AST node."""
    
    def __init__(self):
        self.calls = []
    
    def visit_Call(self, node):
        """Extract the name of a function call."""
        if isinstance(node.func, ast.Name):
            # Simple function call: func_name()
            self.calls.append(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            # Method call: obj.method() or self.method()
            if isinstance(node.func.value, ast.Name):
                if node.func.value.id == 'self':
                    # self.method() - just use method name
                    self.calls.append(node.func.attr)
                else:
                    # obj.method()
                    self.calls.append(f"{node.func.value.id}.{node.func.attr}")
            else:
                # Chained or complex: just get the attribute
                self.calls.append(node.func.attr)
        self.generic_visit(node)
    
    def get_unique_calls(self) -> List[str]:
        """Return unique function calls, excluding common built-ins."""
        # Filter out common built-ins and private methods
        excluded = {
            'print', 'len', 'str', 'int', 'float', 'bool', 'list', 'dict', 'set',
            'tuple', 'range', 'enumerate', 'zip', 'map', 'filter', 'sorted',
            'isinstance', 'issubclass', 'hasattr', 'getattr', 'setattr', 'delattr',
            'super', 'type', 'id', 'repr', 'format', 'open', 'input', 'round',
            'abs', 'min', 'max', 'sum', 'any', 'all', 'next', 'iter', 'reversed',
            'append', 'extend', 'insert', 'remove', 'pop', 'clear', 'copy',
            'keys', 'values', 'items', 'get', 'update', 'join', 'split', 'strip',
            'lower', 'upper', 'replace', 'format', 'startswith', 'endswith',
        }
        seen = set()
        result = []
        for call in self.calls:
            call_name = call.split('.')[-1] if '.' in call else call
            if call_name not in excluded and not call_name.startswith('_') and call not in seen:
                seen.add(call)
                result.append(call)
        return result[:10]  # Limit to top 10 calls


def extract_function_calls(node) -> List[str]:
    """Extract function calls from a function/method AST node."""
    visitor = FunctionCallVisitor()
    visitor.visit(node)
    return visitor.get_unique_calls()


def extract_ts_function_calls(source_code: str) -> List[str]:
    """Extract function calls from TypeScript source code using regex.
    
    Args:
        source_code: TypeScript function body source code
        
    Returns:
        List of unique function names called
    """
    # Match function calls: functionName( or obj.method(
    call_pattern = r'\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\('
    method_pattern = r'\.([a-zA-Z_][a-zA-Z0-9_]*)\s*\('
    
    calls = re.findall(call_pattern, source_code)
    methods = re.findall(method_pattern, source_code)
    
    # Combine and filter
    excluded = {
        'if', 'for', 'while', 'switch', 'catch', 'function', 'class', 'new',
        'return', 'throw', 'typeof', 'instanceof', 'constructor', 'async', 'await',
        'console', 'log', 'error', 'warn', 'info', 'debug',
        'push', 'pop', 'shift', 'unshift', 'slice', 'splice', 'map', 'filter',
        'reduce', 'forEach', 'find', 'some', 'every', 'includes', 'indexOf',
        'toString', 'valueOf', 'hasOwnProperty', 'length', 'split', 'join',
        'trim', 'toLowerCase', 'toUpperCase', 'replace', 'match', 'test',
        'parseInt', 'parseFloat', 'isNaN', 'isFinite', 'String', 'Number', 'Boolean',
        'Array', 'Object', 'Promise', 'Date', 'Math', 'JSON', 'Error',
    }
    
    seen = set()
    result = []
    for call in calls + methods:
        if call not in excluded and not call.startswith('_') and call not in seen:
            seen.add(call)
            result.append(call)
    
    return result[:10]


def extract_rust_function_calls(source_code: str) -> List[str]:
    """Extract function calls from Rust source code using regex.
    
    Args:
        source_code: Rust function body source code
        
    Returns:
        List of unique function names called
    """
    # Match function calls: function_name( or Type::method(
    call_pattern = r'\b([a-z_][a-z0-9_]*)\s*\('
    method_pattern = r'\.([a-z_][a-z0-9_]*)\s*\('
    type_method_pattern = r'([A-Z][a-zA-Z0-9_]*)::([a-z_][a-z0-9_]*)\s*\('
    
    calls = re.findall(call_pattern, source_code)
    methods = re.findall(method_pattern, source_code)
    type_methods = re.findall(type_method_pattern, source_code)
    
    # Combine type methods as Type::method
    type_method_calls = [f"{t}::{m}" for t, m in type_methods]
    
    # Filter out common Rust keywords and built-ins
    excluded = {
        'if', 'for', 'while', 'match', 'loop', 'fn', 'let', 'mut', 'const',
        'return', 'break', 'continue', 'impl', 'struct', 'enum', 'trait',
        'pub', 'mod', 'use', 'crate', 'self', 'super', 'async', 'await',
        'println', 'print', 'eprintln', 'eprint', 'format', 'panic', 'assert',
        'vec', 'Box', 'Rc', 'Arc', 'RefCell', 'Cell', 'Option', 'Result',
        'Ok', 'Err', 'Some', 'None', 'unwrap', 'expect', 'map', 'and_then',
        'or_else', 'clone', 'into', 'from', 'default', 'new', 'push', 'pop',
        'len', 'is_empty', 'iter', 'collect', 'to_string', 'as_str',
    }
    
    seen = set()
    result = []
    for call in calls + methods + type_method_calls:
        call_name = call.split("::")[-1] if "::" in call else call
        if call_name not in excluded and not call_name.startswith('_') and call not in seen:
            seen.add(call)
            result.append(call)
    
    return result[:10]


# =============================================================================
# CONFIGURATION
# =============================================================================

SKIP_MODULES = {
    "__pycache__", "_config", "_lazy", "_logging", "_warning_patch", 
    "_resolver_helpers", "audit", "lite", "profiling", "utils", "__init__",
    "_dev", "test", "tests", "__main__", "setup", ".ipynb_checkpoints"
}
SKIP_METHODS = {
    "to_dict", "from_dict", "to_json", "from_json", "to_yaml", "from_yaml",
    "copy", "dict", "json", "__init__", "__call__", "__str__", "__repr__",
    "model_dump", "model_validate", "model_json_schema", "__post_init__",
    "__enter__", "__exit__", "__iter__", "__len__", "__getitem__", "__setitem__"
}

ICON_MAP = {
    # Core Components
    "agent": "robot",
    "agents": "users",
    "task": "list-check",
    "process": "diagram-project",
    "tools": "wrench",
    "knowledge": "book-open",
    "memory": "brain",
    "llm": "microchip",
    "rag": "magnifying-glass",
    "embeddings": "vector-square",
    "observability": "eye",
    "planning": "brain-circuit",
    "handoff": "handshake",
    "approval": "check-double",
    "guardrails": "shield-halved",
    "config": "gear",
    "session": "clock-rotate-left",
    "storage": "database",
    "skills": "bolt",
    "workflows": "route",
    "telemetry": "chart-line",
    "search": "magnifying-glass",
    "hooks": "link",
    "mcp": "plug",
    "policy": "gavel",
    
    # Modules & Integration
    "a2a": "network-wired",
    "agui": "window-maximize",
    "bus": "bus",
    "chunking": "scissors",
    "compaction": "compress",
    "background": "layer-group",
    "embedding": "layer-group",
    "embed": "layer-group",
    "escalation": "arrow-trend-up",
    "eval": "gauge",
    "flow_display": "diagram-project",
    "dimensions": "ruler-combined",
    "feature_configs": "sliders",
    "param_resolver": "code-fork",
    "parse_utils": "file-magnifying-glass",
    "presets": "bookmark",
    "main": "house",
    "index": "house",
    "server": "server",
    "mcp_server": "server",
    "acp": "server",
    "adapters": "plug",
    "api": "code",
    "lsp": "code",
    "auto": "magic",
    "browser": "globe",
    "public": "globe",
    "deploy": "cloud-arrow-up",
    "upload_vision": "upload",
    "train_vision": "eye",
    "obs": "eye",
    "ai": "brain",
    "context": "brain",
    "cache": "database",
    "db": "database",
    "base": "database",
    "events": "bell",
    "output": "file-export",
    "models": "box",
    "result": "square-check",
    "retrieval_config": "gears",
    "manager": "users-gear",
    "types": "tags",
    "version": "tag",
    "inc": "plus",
    "video": "video",
    "video_agent": "video",
    "audio_agent": "microphone",
    "ocr_agent": "file-lines",
    "image_agent": "image",
    "agent_scheduler": "calendar-day",
    "agents_generator": "wand-magic-sparkles",
    "decorator": "wand-magic-sparkles",
    "utils": "screwdriver-wrench",
    "default": "file-code",
    
    # Rust-specific
    "derive": "wand-magic-sparkles",
    "cli": "terminal",
    "crate": "cube",
    "error": "circle-exclamation",
    "prelude": "star",
    "builder": "hammer",
}

def get_icon_for_module(module_name: str) -> str:
    """Get the icon name for a module."""
    module_name = module_name.lower()
    
    if module_name in ICON_MAP:
        return ICON_MAP[module_name]
    
    if "agent" in module_name: return ICON_MAP["agent"]
    if "tool" in module_name: return ICON_MAP["tools"]
    if "task" in module_name: return ICON_MAP["task"]
    if "llm" in module_name: return ICON_MAP["llm"]
    if "config" in module_name: return ICON_MAP["config"]
    if "memory" in module_name: return ICON_MAP["memory"]
    if "knowledge" in module_name: return ICON_MAP["knowledge"]
    
    return ICON_MAP["default"]


# =============================================================================
# PARSERS
# =============================================================================

class PythonDocParser:
    """Parse Python source code using ast."""
    
    def __init__(self, package_path: Path, package_name: str):
        self.package_path = package_path
        self.package_name = package_name
        self._lazy_imports: Dict[str, Tuple[str, str]] = {}
        self.failed: List[str] = []  # modules that could not be parsed
        self._load_lazy_imports()
    
    def _load_lazy_imports(self):
        """Load _LAZY_IMPORTS and _LAZY_GROUPS from all __init__.py files.
        
        Recursively scans the package and all submodules for lazy import patterns.
        Supports two patterns:
        1. _LAZY_IMPORTS: flat dict of symbol -> (module, symbol)
        2. _LAZY_GROUPS: nested dict of group -> {symbol: (module, symbol)}
        """
        # Scan all __init__.py files in the package
        init_files = list(self.package_path.rglob("__init__.py"))
        
        for init_file in init_files:
            try:
                content = init_file.read_text()
                self._parse_lazy_patterns(content)
            except Exception:
                pass
    
    def _parse_lazy_patterns(self, content: str):
        """Parse various lazy loading patterns from file content.
        
        Supports patterns:
        1. _LAZY_IMPORTS: flat dict of symbol -> (module, symbol)
        2. _LAZY_GROUPS: nested dict of group -> {symbol: (module, symbol)}
        3. TOOL_MAPPINGS: dict of symbol -> (module, class_or_none)
        4. __all__: explicit export list (fallback for inline __getattr__)
        """
        # Pattern 1: _LAZY_IMPORTS (flat dict)
        match = re.search(r'_LAZY_IMPORTS\s*=\s*\{([^}]+(?:\{[^}]*\}[^}]*)*)\}', content, re.DOTALL)
        if match:
            dict_content = match.group(1)
            pattern = r"'(\w+)':\s*\('([^']+)',\s*'([^']+)'\)"
            for m in re.finditer(pattern, dict_content):
                self._lazy_imports[m.group(1)] = (m.group(2), m.group(3))
        
        # Pattern 2: _LAZY_GROUPS (nested dict used by hooks, etc.)
        match = re.search(r'_LAZY_GROUPS\s*=\s*\{(.+?)\n\}', content, re.DOTALL)
        if match:
            groups_content = match.group(1)
            # Parse all symbol -> (module, symbol) pairs within groups
            pattern = r"'(\w+)':\s*\('([^']+)',\s*'([^']+)'\)"
            for m in re.finditer(pattern, groups_content):
                symbol_name = m.group(1)
                module_path = m.group(2)
                self._lazy_imports[symbol_name] = (module_path, symbol_name)
        
        # Pattern 3: TOOL_MAPPINGS (used by tools/__init__.py)
        match = re.search(r'TOOL_MAPPINGS\s*=\s*\{(.+?)\n\}', content, re.DOTALL)
        if match:
            mappings_content = match.group(1)
            # Parse 'symbol': ('.module', None) or 'symbol': ('.module', 'ClassName')
            pattern = r"'(\w+)':\s*\('([^']+)',\s*(?:None|'([^']*)')\)"
            for m in re.finditer(pattern, mappings_content):
                symbol_name = m.group(1)
                self._lazy_imports[symbol_name] = (m.group(2), symbol_name)



    
    def get_modules(self) -> List[str]:
        """Get list of modules to document."""
        modules = set()
        for symbol, (module_path, _) in self._lazy_imports.items():
            modules.add(module_path)
        
        for item in self.package_path.iterdir():
            if item.is_dir() and item.name not in SKIP_MODULES and not item.name.startswith('_'):
                modules.add(f"{self.package_name}.{item.name}")
            elif item.is_file() and item.suffix == '.py' and item.stem not in SKIP_MODULES and not item.stem.startswith('_'):
                modules.add(f"{self.package_name}.{item.stem}")
        
        return sorted(modules)
    
    def parse_module(self, module_path: str) -> Optional[ModuleInfo]:
        """Parse a module using ast."""
        try:
            rel_path = module_path.replace(f"{self.package_name}.", "").replace(".", "/")
            file_path = self.package_path / f"{rel_path}.py"
            
            if not file_path.exists():
                file_path = self.package_path / rel_path / "__init__.py"
                if not file_path.exists():
                    return None
            
            source = file_path.read_text()
            tree = ast.parse(source)
            
            # Calculate relative source file path for GitHub links
            source_file_rel = str(file_path.relative_to(self.package_path.parent))
            
            module_short_name = module_path.split(".")[-1]
            info = ModuleInfo(
                name=module_path,
                short_name=module_short_name,
                docstring=ast.get_docstring(tree) or "",
                is_init=file_path.name == "__init__.py"
            )
            
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                    class_info = self._parse_class(node)
                    if class_info:
                        class_info.source_file = source_file_rel
                        # Also set source_file on methods
                        for method in class_info.methods + class_info.class_methods:
                            method.source_file = source_file_rel
                        info.classes.append(class_info)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                    func_info = self._parse_function(node)
                    if func_info:
                        func_info.source_file = source_file_rel
                        info.functions.append(func_info)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id.isupper():
                            info.constants.append((target.id, self._get_value(node.value)))
            
            return info
        except Exception as e:
            print(f"  Could not parse {module_path}: {e}")
            self.failed.append(module_path)
            return None
    
    def _parse_class(self, node: ast.ClassDef) -> Optional[ClassInfo]:
        try:
            bases = [self._get_annotation(b) for b in node.bases]
            raw_doc = ast.get_docstring(node) or ""
            parsed_doc = self._parse_docstring(raw_doc)
            
            info = ClassInfo(
                name=node.name, 
                docstring=parsed_doc["description"],
                bases=bases,
                examples=parsed_doc["examples"],
                notes=parsed_doc["notes"],
                see_also=parsed_doc["see_also"],
                source_line=node.lineno,
            )
            
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name == "__init__":
                        info.init_params = self._parse_params(item)
                    elif not item.name.startswith("_"):
                        method = self._parse_method(item)
                        if method:
                            if method.is_classmethod: info.class_methods.append(method)
                            else: info.methods.append(method)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    if not item.target.id.startswith("_"):
                        info.properties.append(ParamInfo(
                            name=item.target.id,
                            type=self._get_annotation(item.annotation),
                        ))
            return info
        except Exception:
            return None
    
    def _parse_method(self, node) -> Optional[MethodInfo]:
        try:
            is_async = isinstance(node, ast.AsyncFunctionDef)
            is_static = any(isinstance(d, ast.Name) and d.id == 'staticmethod' for d in node.decorator_list)
            is_classmethod = any(isinstance(d, ast.Name) and d.id == 'classmethod' for d in node.decorator_list)
            
            raw_doc = ast.get_docstring(node) or ""
            parsed_doc = self._parse_docstring(raw_doc)
            
            params = self._parse_params(node)
            # Merge descriptions from docstring into ParamInfo
            for p in params:
                if p.name in parsed_doc["args"]:
                    p.description = parsed_doc["args"][p.name]
            
            sig_parts = [f"{p.name}: {p.type}" for p in params]
            
            return MethodInfo(
                name=node.name,
                signature=", ".join(sig_parts),
                return_type=self._get_annotation(node.returns) or parsed_doc["returns_type"] or "None",
                return_description=parsed_doc["returns"],
                docstring=parsed_doc["description"],
                params=params,
                raises=parsed_doc["raises"],
                examples=parsed_doc["examples"],
                notes=parsed_doc["notes"],
                see_also=parsed_doc["see_also"],
                calls=extract_function_calls(node),
                source_line=node.lineno,
                is_async=is_async,
                is_static=is_static,
                is_classmethod=is_classmethod,
            )
        except Exception:
            return None
    
    def _parse_function(self, node) -> Optional[FunctionInfo]:
        try:
            is_async = isinstance(node, ast.AsyncFunctionDef)
            raw_doc = ast.get_docstring(node) or ""
            parsed_doc = self._parse_docstring(raw_doc)
            
            params = self._parse_params(node)
            # Merge descriptions from docstring into ParamInfo
            for p in params:
                if p.name in parsed_doc["args"]:
                    p.description = parsed_doc["args"][p.name]
            
            sig_parts = [f"{p.name}: {p.type}" for p in params]
            
            return FunctionInfo(
                name=node.name,
                signature=", ".join(sig_parts),
                return_type=self._get_annotation(node.returns) or parsed_doc["returns_type"] or "None",
                return_description=parsed_doc["returns"],
                docstring=parsed_doc["description"],
                params=params,
                raises=parsed_doc["raises"],
                examples=parsed_doc["examples"],
                notes=parsed_doc["notes"],
                see_also=parsed_doc["see_also"],
                calls=extract_function_calls(node),
                source_line=node.lineno,
                is_async=is_async,
            )
        except Exception:
            return None
    
    def _parse_docstring(self, docstring: str) -> Dict[str, Any]:
        """Parse Google-style docstring into sections."""
        result = {
            "description": "",
            "args": {},
            "returns": "",
            "returns_type": "",
            "raises": [],
            "examples": [],
            "notes": "",
            "see_also": []
        }
        
        if not docstring:
            return result
        
        # More robust splitting: only match sections at the start of original lines
        # This prevents picking up 'Examples:' inside an 'Args' description
        section_pattern = r'\n\s*(Args|Parameters|Returns|Raises|Example|Examples|Usage|Notes?|See Also|Warning|Caution):?\s*\n'
        sections = re.split(section_pattern, '\n' + docstring)
        result["description"] = sections[0].strip()
        
        for i in range(1, len(sections), 2):
            section_name = sections[i].lower()
            section_content = sections[i+1]
            
            if section_name in ("args", "parameters"):
                arg_pattern = r'^\s*(\w+)(?:\s*\(([^)]+)\))?:\s*(.+)$'
                current_arg = None
                for line in section_content.split('\n'):
                    match = re.match(arg_pattern, line)
                    if match:
                        current_arg = match.group(1)
                        desc = match.group(3)
                        result["args"][current_arg] = desc
                    elif current_arg and line.strip() and (line.startswith(' ') or line.startswith('\t')):
                        result["args"][current_arg] += " " + line.strip()
            
            elif section_name == "returns":
                ret_match = re.match(r'^\s*([^:]+):\s*(.+)$', section_content, re.DOTALL)
                if ret_match:
                    result["returns_type"] = ret_match.group(1).strip()
                    result["returns"] = ret_match.group(2).strip()
                else:
                    result["returns"] = section_content.strip()
            
            elif section_name == "raises":
                raises_lines = section_content.split('\n')
                for line in raises_lines:
                    match = re.match(r'^\s*(\w+):\s*(.+)$', line)
                    if match:
                        result["raises"].append((match.group(1), match.group(2)))
            
            elif section_name in ("example", "examples", "usage"):
                content = section_content.strip()
                # Strip existing triple backticks if they wrap the entire example
                content = re.sub(r'^```[a-z]*\n?(.*?)\n?```$', r'\1', content, flags=re.DOTALL)
                result["examples"].append(content.strip())
            
            elif section_name in ("note", "notes", "warning", "caution"):
                result["notes"] = section_content.strip()
            
            elif section_name == "see also":
                # Parse "See Also" section - format: "name : description" or just "name"
                see_also_lines = section_content.strip().split('\n')
                for line in see_also_lines:
                    line = line.strip()
                    if not line:
                        continue
                    # Match "name : description" or "name: description"
                    match = re.match(r'^(\w+(?:\.\w+)*)\s*:?\s*(.*)$', line)
                    if match:
                        name = match.group(1).strip()
                        desc = match.group(2).strip() if match.group(2) else ""
                        result["see_also"].append((name, desc))
                
        return result
    
    def _parse_params(self, node) -> List[ParamInfo]:
        params = []
        defaults = node.args.defaults
        num_defaults = len(defaults)
        num_args = len(node.args.args)
        
        for i, arg in enumerate(node.args.args):
            if arg.arg in ("self", "cls"):
                continue
            
            default_idx = i - (num_args - num_defaults)
            has_default = default_idx >= 0
            default_val = None
            if has_default:
                default_val = self._get_value(defaults[default_idx])
            
            params.append(ParamInfo(
                name=arg.arg,
                type=self._get_annotation(arg.annotation),
                default=default_val,
                required=not has_default,
            ))
        
        return params
    
    def _get_annotation(self, node) -> str:
        if node is None: return "Any"
        if isinstance(node, ast.Name): return node.id
        if isinstance(node, ast.Constant): return repr(node.value)
        try:
            return ast.unparse(node)
        except Exception:
            return "Any"
    
    def _get_value(self, node) -> str:
        if node is None: return "None"
        if isinstance(node, ast.Constant): return repr(node.value)
        try:
            return ast.unparse(node)
        except Exception:
            return "..."


class TypeScriptDocParser:
    """Parse TypeScript source code for documentation."""
    
    def __init__(self, source_path: Path):
        self.source_path = source_path
        self.failed: List[str] = []  # modules that could not be parsed
    
    def get_modules(self) -> List[str]:
        """Get list of modules from directory structure."""
        modules = []
        for item in self.source_path.iterdir():
            if item.is_dir() and item.name not in SKIP_MODULES and not item.name.startswith('_'):
                modules.append(item.name)
        return sorted(modules)
    
    def parse_module(self, module_name: str) -> Optional[ModuleInfo]:
        """Parse a TypeScript module."""
        module_path = self.source_path / module_name
        index_file = module_path / "index.ts"
        
        if not index_file.exists():
            single_file = self.source_path / f"{module_name}.ts"
            if single_file.exists():
                index_file = single_file
            else:
                return None
        
        try:
            content = index_file.read_text()
            module_short_name = module_name
            # Get relative source path for GitHub links
            source_file = str(index_file.relative_to(self.source_path.parent))
            info = ModuleInfo(
                name=f"praisonai.{module_name}",
                short_name=module_short_name,
                docstring=self._extract_module_doc(content),
                package="typescript",
                source_file=source_file,
            )
            info.classes = self._parse_classes(content, source_file)
            info.functions = self._parse_functions(content, source_file)
            return info
        except Exception as e:
            print(f"  Could not parse {module_name}: {e}")
            self.failed.append(f"praisonai.{module_name}")
            return None
    
    def _extract_module_doc(self, content: str) -> str:
        """Return the leading JSDoc comment as Markdown.

        Only the ``*`` gutter is removed, so blank lines and code fences keep
        their place. The body of an ``@example`` becomes a fenced code block;
        the lines of other block tags are dropped.
        """
        match = re.search(r'^/\*\*(.*?)\*/', content, re.DOTALL)
        if not match:
            return ""
        out: List[str] = []
        example: Optional[List[str]] = None

        def end_example() -> None:
            nonlocal example
            code = "\n".join(example or []).strip("\n")
            if code:
                fenced = any(line.lstrip().startswith("```") for line in example)
                out.extend(["", code if fenced else f"```typescript\n{code}\n```", ""])
            example = None

        in_fence = False
        for raw in match.group(1).split("\n"):
            line = re.sub(r'^\s*\*(?!\*) ?', '', raw).rstrip()
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
            elif not in_fence:
                # A tag counts only at the start of a line: "user:pass@host" is text.
                tag = re.match(r'\s*@(\w+)(?:\s+(.*))?$', line)
                if tag:
                    if example is not None:
                        end_example()
                    if tag.group(1) == "example":
                        out.extend(["", tag.group(2) or ""])
                        example = []
                    continue
                if example is None:
                    line = re.sub(r'\{@link\s+([^}\s]+)[^}]*\}', r'`\1`', line)
            (out if example is None else example).append(line)
        if example is not None:
            end_example()
        return re.sub(r'\n{3,}', '\n\n', "\n".join(out)).strip()
    
    def _parse_classes(self, content: str, source_file: str = "") -> List[ClassInfo]:
        classes = []
        pattern = r'export\s+(?:class|interface)\s+(\w+)(?:\s+extends\s+(\w+))?'
        for match in re.finditer(pattern, content):
            name = match.group(1)
            base = match.group(2)
            # Find line number
            line_no = content[:match.start()].count('\n') + 1
            # Extract class body for function calls
            self._extract_block(content, match.end())
            classes.append(ClassInfo(
                name=name,
                bases=[base] if base else [],
                docstring=f"TypeScript {name} class",
                source_file=source_file,
                source_line=line_no,
            ))
        return classes
    
    def _parse_functions(self, content: str, source_file: str = "") -> List[FunctionInfo]:
        functions = []
        pattern = r'export\s+(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)(?:\s*:\s*([^{]+))?'
        for match in re.finditer(pattern, content):
            name = match.group(1)
            params_str = match.group(2)
            return_type = match.group(3) or "void"
            # Find line number
            line_no = content[:match.start()].count('\n') + 1
            # Extract function body for calls extraction
            func_body = self._extract_block(content, match.end())
            calls = extract_ts_function_calls(func_body) if func_body else []
            functions.append(FunctionInfo(
                name=name,
                signature=params_str.strip(),
                return_type=return_type.strip(),
                is_async='async' in match.group(0),
                source_file=source_file,
                source_line=line_no,
                calls=calls,
            ))
        return functions
    
    def _extract_block(self, content: str, start_pos: int) -> str:
        """Extract a code block (between { and }) from start position."""
        # Find opening brace
        brace_start = content.find('{', start_pos)
        if brace_start == -1:
            return ""
        
        # Count braces to find matching close
        depth = 1
        pos = brace_start + 1
        while pos < len(content) and depth > 0:
            if content[pos] == '{':
                depth += 1
            elif content[pos] == '}':
                depth -= 1
            pos += 1
        
        return content[brace_start:pos] if depth == 0 else ""


# =============================================================================
# GENERATOR
# =============================================================================

class MDXGenerator:
    """Generate MDX documentation files."""
    
    def __init__(self, output_dir: Path, package_name: str, config: Dict[str, Any], layout: LayoutType = LayoutType.LEGACY, docs_root: Optional[Path] = None):
        self.output_dir = output_dir
        self.package_name = package_name
        self.config = config
        self.layout = layout
        self.docs_root = docs_root or output_dir
        self.generated_files = set()  # Use set for faster lookups and cleanup
        # Index for "Used By" cross-references: {function_name: [(caller_name, caller_path), ...]}
        self.used_by_index: Dict[str, List[Tuple[str, str]]] = {}
    
    def _build_used_by_index(self, modules: List[ModuleInfo]) -> None:
        """Build reverse index of function calls for 'Used By' section."""
        for mod in modules:
            for cls in mod.classes:
                for method in cls.methods + cls.class_methods:
                    caller_name = f"{cls.name}.{method.name}"
                    caller_path = f"../functions/{cls.name}-{method.name}"
                    for called in method.calls:
                        # Get just the function name (without module prefix)
                        call_name = called.split(".")[-1] if "." in called else called
                        if call_name not in self.used_by_index:
                            self.used_by_index[call_name] = []
                        self.used_by_index[call_name].append((caller_name, caller_path))
            
            for func in mod.functions:
                caller_name = func.name
                caller_path = f"../functions/{func.name}"
                for called in func.calls:
                    call_name = called.split(".")[-1] if "." in called else called
                    if call_name not in self.used_by_index:
                        self.used_by_index[call_name] = []
                    self.used_by_index[call_name].append((caller_name, caller_path))
    
    def get_used_by(self, func_name: str) -> List[Tuple[str, str]]:
        """Get list of callers for a function."""
        # Try exact match first, then short name
        if func_name in self.used_by_index:
            return self.used_by_index[func_name][:5]  # Limit to top 5
        short_name = func_name.split(".")[-1] if "." in func_name else func_name
        return self.used_by_index.get(short_name, [])[:5]
    
    def generate_module_doc(self, info: ModuleInfo, dry_run: bool = False) -> List[Path]:
        """Generate MDX documentation for a module (potentially multiple files)."""
        if self.layout == LayoutType.LEGACY:
            return self._generate_legacy(info, dry_run)
        else:
            return self._generate_granular(info, dry_run)

    def _generate_legacy(self, info: ModuleInfo, dry_run: bool = False) -> List[Path]:
        """Original single-file generation."""
        try:
            output_file = self.output_dir / f"{info.short_name}.mdx"
            content = self._render_module(info)
            if not dry_run:
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_text(content)
                self._track_file(output_file)
            return [output_file]
        except Exception:
            return []

    def _generate_granular(self, info: ModuleInfo, dry_run: bool = False) -> List[Path]:
        """New multi-file generation (Three Pillars)."""
        generated = []
        try:
            # 1. Module Page (Index)
            module_file = self.output_dir / "modules" / f"{info.short_name}.mdx"
            module_content = self._render_module_granular(info)
            if not dry_run:
                module_file.parent.mkdir(parents=True, exist_ok=True)
                module_file.write_text(module_content)
                self._track_file(module_file)
            generated.append(module_file)

            # 2. Class Pages
            for cls in info.classes:
                class_file = self.output_dir / "classes" / f"{cls.name}.mdx"
                class_content = self._render_class_page(cls, info)
                if not dry_run:
                    class_file.parent.mkdir(parents=True, exist_ok=True)
                    class_file.write_text(class_content)
                    self._track_file(class_file)
                generated.append(class_file)

                # 2. Class Methods (as separate function pages)
                for m in cls.class_methods:
                    if m.name in SKIP_METHODS:
                        continue
                    method_file = self.output_dir / "functions" / f"{cls.name}-{m.name}.mdx"
                    method_content = self._render_function_page(m, info, cls_name=cls.name)
                    if not dry_run:
                        method_file.parent.mkdir(parents=True, exist_ok=True)
                        method_file.write_text(method_content)
                        self._track_file(method_file)
                    generated.append(method_file)

                # 3. Instance Methods (as separate function pages)
                for m in cls.methods:
                    if m.name in SKIP_METHODS:
                        continue
                    method_file = self.output_dir / "functions" / f"{cls.name}-{m.name}.mdx"
                    method_content = self._render_function_page(m, info, cls_name=cls.name)
                    if not dry_run:
                        method_file.parent.mkdir(parents=True, exist_ok=True)
                        method_file.write_text(method_content)
                        self._track_file(method_file)
                    generated.append(method_file)

            # 4. Top-level Functions
            for func in info.functions:
                func_file = self.output_dir / "functions" / f"{func.name}.mdx"
                func_content = self._render_function_page(func, info)
                if not dry_run:
                    func_file.parent.mkdir(parents=True, exist_ok=True)
                    func_file.write_text(func_content)
                    self._track_file(func_file)
                generated.append(func_file)

        except Exception as e:
            print(f"Error generating granular: {e}")
        return generated

    def _track_file(self, path: Path):
        rel_path = str(path.relative_to(self.docs_root))
        nav_path = rel_path.replace('.mdx', '').replace('\\', '/')
        self.generated_files.add(nav_path)
    
    def _render_module(self, info: ModuleInfo) -> str:
        safe_docstring = escape_mdx(info.docstring) if info.docstring else ""
        desc = sanitize_description(info.docstring) or f"API reference for {info.short_name}"
        badge_color = self.config.get("badge_color", "gray")
        badge_text = self.config.get("badge_text", "Module")
        title_suffix = self.config.get("title_suffix", "")
        
        lines = [
            "---",
            f'title: "{friendly_title(info.short_name, "module")}{title_suffix}"',
            f'sidebarTitle: "{friendly_title(info.short_name, "module")}"',
            f'description: "{desc}"',
            f'icon: "{get_icon_for_module(info.short_name)}"',
            "---",
            "",
            f"# {info.short_name}",
            "",
            f'<Badge color="{badge_color}">{badge_text}</Badge>',
            "",
            safe_docstring,
            "",
            "## Import",
            "",
        ]
        
        # Language-specific import syntax
        if info.package == "rust":
            lines.extend([
                "```rust",
                f"use {info.name.replace('.', '::')}::*;",
                "```",
                "",
            ])
        else:
            lines.extend([
                "```python",
                f"from {info.name.rsplit('.', 1)[0] if '.' in info.name else info.name} import {info.short_name}",
                "```",
                "",
            ])

        if info.classes:
            lines.append("## Classes\n")
            for cls in info.classes:
                lines.extend(self._render_class(cls, info.package))
                lines.append("")

        if info.functions:
            lines.append("## Functions\n")
            for func in info.functions:
                lines.extend(self._render_function(func, info.package))
                lines.append("")

        if info.constants:
            lines.extend([
                "## Constants",
                "",
                "| Name | Value |",
                "|------|-------|",
            ])
            for name, value in info.constants:
                val_str = str(value)
                truncated_val = val_str[:200]
                if len(val_str) > 200:
                    truncated_val += "..."
                lines.append(f"| `{name}` | `{escape_for_table(truncated_val, is_type=False)}` |")
            lines.append("")
        # Add related documentation section
        related_section = render_related_section(info.short_name, max_items=5, package=self.package_name)
        if related_section:
            lines.append(related_section)
        
        return "\n".join(lines)

    def _render_module_granular(self, info: ModuleInfo) -> str:
        """Render the Module Index page for granular layout with full info."""
        safe_docstring = escape_mdx(info.docstring) if info.docstring else ""
        desc = sanitize_description(info.docstring) or f"Module reference for {info.short_name}"
        badge_color = self.config.get("badge_color", "gray")
        badge_text = self.config.get("badge_text", "Module")
        title_suffix = self.config.get("title_suffix", "")
        
        lines = [
            "---",
            f'title: "{friendly_title(info.short_name, "module")}{title_suffix}"',
            f'sidebarTitle: "{friendly_title(info.short_name, "module")}"',
            f'description: "{desc}"',
            f'icon: "{get_icon_for_module(info.short_name)}"',
            "---",
            "",
            f"# {info.short_name}",
            "",
            f'<Badge color="{badge_color}">{badge_text}</Badge>',
            "",
            safe_docstring,
            "",
        ]
        
        # Add import section with language-specific syntax
        lines.append("## Import")
        lines.append("")
        if info.package == "rust":
            lines.append("```rust")
            lines.append(f"use {info.name.replace('.', '::')}::*;")
            lines.append("```")
        elif info.package == "typescript":
            lines.append("```typescript")
            lines.append(f"import {{ {info.short_name} }} from 'praisonai';")
            lines.append("```")
        else:
            lines.append("```python")
            lines.append(f"from {info.name.rsplit('.', 1)[0] if '.' in info.name else info.name} import {info.short_name}")
            lines.append("```")
        lines.append("")

        if info.classes:
            lines.append("## Classes\n")
            lines.append("<CardGroup cols={2}>")
            for cls in info.classes:
                lines.append(f'  <Card title="{cls.name}" icon="brackets-curly" href="../classes/{cls.name}">')
                cls_desc = sanitize_description(cls.docstring) or "Class definition."
                lines.append(f"    {cls_desc}")
                lines.append("  </Card>")
            lines.append("</CardGroup>\n")

        if info.functions:
            visible_functions = [f for f in info.functions if f.name not in SKIP_METHODS]
            if visible_functions:
                lines.append("## Functions\n")
                lines.append("<CardGroup cols={2}>")
                for func in visible_functions:
                    lines.append(f'  <Card title="{func.name}()" icon="function" href="../functions/{func.name}">')
                    func_desc = sanitize_description(func.docstring) or "Function definition."
                    lines.append(f"    {func_desc}")
                    lines.append("  </Card>")
                lines.append("</CardGroup>\n")

        if info.constants:
            lines.extend([
                "### Constants",
                "",
                "| Name | Value |",
                "|------|-------|",
            ])
            for name, value in info.constants:
                val_str = str(value)
                truncated_val = val_str[:200]
                if len(val_str) > 200:
                    truncated_val += "..."
                lines.append(f"| `{name}` | `{escape_for_table(truncated_val, is_type=False)}` |")
            lines.append("")
        # Add related documentation section
        related_section = render_related_section(info.short_name, max_items=5, package=self.package_name)
        if related_section:
            lines.append(related_section)
        
        return "\n".join(lines)

    def _render_class_page(self, cls: ClassInfo, module_info: ModuleInfo) -> str:
        """Render a dedicated Class Blueprint page."""
        safe_docstring = escape_mdx(cls.docstring) if cls.docstring else ""
        desc = sanitize_description(cls.docstring) or f"Class reference for {cls.name}"
        badge_color = self.config.get("badge_color", "gray")
        badge_text = self.config.get("badge_text", "Module")
        title_suffix = self.config.get("title_suffix", "")
        is_rust = module_info.package == "rust"
        lang = "rust" if is_rust else "python"
        
        lines = [
            "---",
            f'title: "{friendly_title(cls.name, "class")}{title_suffix}"',
            f'sidebarTitle: "{friendly_title(cls.name, "class")}"',
            f'description: "{cls.name}: {desc}"',
            'icon: "brackets-curly"',
            "---",
            "",
            f"# {cls.name}",
            "",
            f"> Defined in the [**{friendly_title(module_info.short_name, 'module')}**](../modules/{module_info.short_name}) module.",
            "",
            f'<Badge color="{badge_color}">{badge_text}</Badge>',
            "",
            safe_docstring,
            "",
        ]

        # Add Mermaid Diagram if applicable
        mermaid = self._render_mermaid_diagram(cls.name)
        if mermaid:
            lines.append(mermaid)
            lines.append("")

        # For Rust: show Fields (properties) first, then Methods inline
        if is_rust:
            if cls.properties:
                lines.append("## Fields\n")
                lines.append("| Name | Type | Description |")
                lines.append("|------|------|-------------|")
                for p in cls.properties:
                    p_type = escape_mdx(p.type) if p.type else "-"
                    p_desc = escape_mdx(p.description)[:80] if p.description else "-"
                    lines.append(f"| `{p.name}` | `{p_type}` | {p_desc} |")
                lines.append("")
            
            if cls.methods:
                visible_methods = [m for m in cls.methods if m.name not in SKIP_METHODS]
                if visible_methods:
                    lines.append("## Methods\n")
                    for m in visible_methods:
                        async_prefix = "async " if getattr(m, 'is_async', False) else ""
                        ret_type = m.return_type if m.return_type else "()"
                        lines.append(f"### `{m.name}`\n")
                        lines.append(f"```rust\n{async_prefix}fn {m.name}({m.signature}) -> {ret_type}\n```\n")
                        if m.docstring:
                            lines.append(escape_mdx(m.docstring))
                            lines.append("")
                        if m.params:
                            lines.append("**Parameters:**\n")
                            lines.append("| Name | Type |")
                            lines.append("|------|------|")
                            for p in m.params:
                                p_type = escape_mdx(p.type) if p.type else "-"
                                lines.append(f"| `{p.name}` | `{p_type}` |")
                            lines.append("")
        else:
            # Python/TypeScript class page rendering
            if cls.init_params:
                lines.append("## Constructor\n")
                for p in cls.init_params:
                    default_str = f' default="{escape_for_table(p.default)}"' if p.default and p.default != "None" else ""
                    required_str = "{true}" if p.required else "{false}"
                    lines.extend([
                        f'<ParamField query="{p.name}" type="{escape_for_table(p.type, is_type=True)}" required={required_str}{default_str}>',
                        f'  {escape_mdx(p.description) if p.description else "No description available."}',
                        '</ParamField>',
                        ""
                    ])

            if cls.properties:
                lines.append("## Properties\n")
                for p in cls.properties:
                    lines.extend([
                        f'<ResponseField name="{p.name}" type="{escape_for_table(p.type, is_type=True)}">',
                        f'  {escape_mdx(p.description) if p.description else "No description available."}',
                        '</ResponseField>',
                        ""
                    ])

            if cls.methods or cls.class_methods:
                visible_class_methods = [m for m in cls.class_methods if m.name not in SKIP_METHODS]
                visible_methods = [m for m in cls.methods if m.name not in SKIP_METHODS]
                
                if visible_class_methods or visible_methods:
                    lines.append("## Methods\n")
                    lines.append("<CardGroup cols={2}>")
                    for m in visible_class_methods:
                        lines.append(f'  <Card title="{m.name}()" icon="function" href="../functions/{cls.name}-{m.name}">')
                        m_desc = sanitize_description(m.docstring) or "Class method."
                        lines.append(f"    {m_desc}")
                        lines.append("  </Card>")
                    for m in visible_methods:
                        lines.append(f'  <Card title="{m.name}()" icon="function" href="../functions/{cls.name}-{m.name}">')
                        m_desc = sanitize_description(m.docstring) or "Instance method."
                        lines.append(f"    {m_desc}")
                        lines.append("  </Card>")
                    lines.append("</CardGroup>\n")
                    
                # List skipped methods in an accordion without links for completeness
                skipped_methods = [m for m in (cls.class_methods + cls.methods) if m.name in SKIP_METHODS]
                if skipped_methods:
                    lines.append('<Accordion title="Internal & Generic Methods">')
                    for m in skipped_methods:
                        lines.append(f"- **{m.name}**: {sanitize_description(m.docstring) or 'Generic utility method.'}")
                    lines.append("</Accordion>\n")

        if cls.examples:
            lines.append("## Usage\n")
            if len(cls.examples) > 1:
                lines.append("<CodeGroup>")
                for i, ex in enumerate(cls.examples):
                    lines.append(f"```{lang} Example {i+1}\n{ex}\n```")
                lines.append("</CodeGroup>\n")
            else:
                lines.append(f"```{lang}\n{cls.examples[0]}\n```\n")

        # Add Notes section if available
        notes_section = render_notes_section(cls.notes)
        if notes_section:
            lines.append(notes_section)

        # Add See Also section if available
        see_also_section = render_see_also_section(cls.see_also)
        if see_also_section:
            lines.append(see_also_section)

        # Add Source link
        github_repo = self.config.get("github_repo", "")
        source_section = render_source_link(cls.source_file, cls.source_line, github_repo)
        if source_section:
            lines.append(source_section)

        # Add related documentation section
        related_section = render_related_section(cls.name, max_items=5, package=self.package_name)
        if related_section:
            lines.append(related_section)

        return "\n".join(lines)

    def _render_function_page(self, func: FunctionInfo, module_info: ModuleInfo, cls_name: Optional[str] = None) -> str:
        """Render a dedicated Function/Method Source of Truth page."""
        safe_docstring = escape_mdx(func.docstring) if func.docstring else ""
        display_name = f"{cls_name}.{func.name}" if cls_name else func.name
        desc = sanitize_description(func.docstring) or f"API reference for {display_name}"
        title_suffix = self.config.get("title_suffix", "")
        
        lines = [
            "---",
            f'title: "{friendly_title(func.name, "function")}{title_suffix}"',
            f'sidebarTitle: "{friendly_title(func.name, "function")}"',
            f'description: "{func.name}: {desc}"',
            'icon: "function"',
            "---",
            "",
            f"# {func.name}",
            "",
            '<div className="flex items-center gap-2">',
        ]

        if func.is_async:
            lines.append('  <Badge color="blue">Async</Badge>')
        
        if cls_name:
            lines.append('  <Badge color="purple">Method</Badge>')
        else:
            lines.append('  <Badge color="teal">Function</Badge>')
            
        lines.append('</div>')
        lines.append("")

        if cls_name:
            lines.append(f"> This is a method of the [**{cls_name}**](../classes/{cls_name}) class in the [**{module_info.short_name}**](../modules/{module_info.short_name}) module.")
        else:
            lines.append(f"> This function is defined in the [**{module_info.short_name}**](../modules/{module_info.short_name}) module.")
            
        lines.extend([
            "",
            safe_docstring,
            "",
        ])

        # Add Mermaid Diagram if applicable
        mermaid = self._render_mermaid_diagram(func.name)
        if mermaid:
            lines.append(mermaid)
            lines.append("")

        lang, keyword = ("rust", "fn") if module_info.package == "rust" else ("python", "def")
        lines.extend([
            "## Signature",
            "",
            f"```{lang}",
            f"{'async ' if func.is_async else ''}{keyword} {func.name}({func.signature}) -> {func.return_type}",
            "```",
            "",
        ])

        if func.params:
            lines.append("## Parameters\n")
            for i, p in enumerate(func.params):
                default_str = f' default="{escape_for_table(p.default)}"' if p.default and p.default != "None" else ""
                required_str = "{true}" if p.required else "{false}"
                lines.extend([
                    f'<ParamField query="{p.name}" type="{escape_for_table(p.type, is_type=True)}" required={required_str}{default_str}>',
                    f'  {escape_mdx(p.description) if p.description else "No description available."}',
                    '</ParamField>',
                    ""
                ])

        if func.return_type and func.return_type != "None":
            ret_desc = func.return_description if func.return_description else "The result of the operation."
            lines.extend([
                "### Returns\n",
                f'<ResponseField name="Returns" type="{func.return_type}">',
                f"  {escape_mdx(ret_desc)}",
                "</ResponseField>",
                "",
            ])

        if func.raises:
            lines.append("### Exceptions\n")
            lines.append('<AccordionGroup>')
            for ex_type, ex_desc in func.raises:
                lines.append(f'  <Accordion title="{ex_type}">')
                lines.append(f'    {ex_desc}')
                lines.append('  </Accordion>')
            lines.append('</AccordionGroup>\n')

        if func.examples:
            lines.append("## Usage\n")
            if len(func.examples) > 1:
                lines.append("<CodeGroup>")
                for i, ex in enumerate(func.examples):
                    # Dedent example content for cleaner display
                    import textwrap
                    dedented_ex = textwrap.dedent(ex)
                    lines.append(f"```python Example {i+1}\n{dedented_ex}\n```")
                lines.append("</CodeGroup>\n")
            else:
                import textwrap
                dedented_ex = textwrap.dedent(func.examples[0])
                lines.append(f"```python\n{dedented_ex}\n```\n")

        # Add Uses section if function calls other functions
        uses_section = render_uses_section(func.calls)
        if uses_section:
            lines.append(uses_section)

        # Add Notes section if available
        notes_section = render_notes_section(func.notes)
        if notes_section:
            lines.append(notes_section)

        # Add See Also section if available
        see_also_section = render_see_also_section(func.see_also)
        if see_also_section:
            lines.append(see_also_section)

        # Add Used By section (what calls this function)
        used_by = self.get_used_by(func.name)
        if used_by:
            used_by_section = render_used_by_section(used_by)
            if used_by_section:
                lines.append(used_by_section)

        # Add Source link
        github_repo = self.config.get("github_repo", "")
        source_section = render_source_link(func.source_file, func.source_line, github_repo)
        if source_section:
            lines.append(source_section)

        # Add related documentation section
        related_section = render_related_section(func.name, max_items=5, package=self.package_name)
        if related_section:
            lines.append(related_section)

        return "\n".join(lines)

    def _render_mermaid_diagram(self, name: str) -> Optional[str]:
        """Auto-generate a Mermaid diagram based on function name and heuristics."""
        # Theme: Dark Red (#8B0000) for Agents/Inputs/Outputs, Teal (#189AB4) for Tools
        theme = """
%%{init: {'theme': 'base', 'themeVariables': { 'primaryColor': '#8B0000', 'primaryTextColor': '#fff', 'primaryBorderColor': '#710101', 'lineColor': '#189AB4', 'secondaryColor': '#189AB4', 'tertiaryColor': '#fff' }}}%%
"""
        name_lower = name.lower()
        if "agent" in name_lower:
            return f"```mermaid{theme}\ngraph LR\n    input[\"Input Data\"] --> agent[\"Agent: {name}\"]\n    agent --> output[\"Output Result\"]\n    style agent fill:#8B0000,color:#fff\n    style input fill:#8B0000,color:#fff\n    style output fill:#8B0000,color:#fff\n```"
        if "tool" in name_lower:
            return f"```mermaid{theme}\ngraph LR\n    agent[\"Agent\"] -- \"uses\" --> tool[\"Tool: {name}\"]\n    tool -- \"returns\" --> result[\"Result\"]\n    style tool fill:#189AB4,color:#fff\n    style agent fill:#8B0000,color:#fff\n    style result fill:#8B0000,color:#fff\n```"
        if "hook" in name_lower:
            return f"```mermaid{theme}\ngraph TD\n    event[\"Event Trigger\"] --> hook[\"Hook: {name}\"]\n    hook --> decision{{\"Decision\"}}\n    decision -- \"Allow\" --> proc[\"Process\"]\n    decision -- \"Deny\" --> block[\"Block\"]\n    style hook fill:#189AB4,color:#fff\n    style event fill:#8B0000,color:#fff\n    style proc fill:#8B0000,color:#fff\n    style block fill:#8B0000,color:#fff\n```"
        return None

    def _render_class(self, cls: ClassInfo, package: str) -> List[str]:
        safe_docstring = escape_mdx(cls.docstring) if cls.docstring else ""
        lines = [f"### {cls.name}", ""]
        if cls.bases:
            lines.append(f"*Extends: {', '.join([sanitize_type_for_mdx(b) or b for b in cls.bases])}*")
            lines.append("")
        if safe_docstring:
            lines.append(safe_docstring)
            lines.append("")
        
        if cls.init_params:
            lines.extend([
                '<Accordion title="Constructor Parameters">',
                "",
                "| Parameter | Type | Required | Default |",
                "|-----------|------|----------|---------|",
            ])
            for p in cls.init_params:
                lines.append(f"| `{p.name}` | `{escape_for_table(p.type, is_type=True)}` | {'Yes' if p.required else 'No'} | `{escape_for_table(p.default, is_type=False) if p.default else '-'}` |")
            lines.append("</Accordion>\n")
        
        if cls.properties:
            lines.extend([
                '<Accordion title="Properties">',
                "",
                "| Property | Type |",
                "|----------|------|",
            ])
            for p in cls.properties:
                lines.append(f"| `{p.name}` | `{escape_for_table(p.type, is_type=True)}` |")
            lines.append("</Accordion>\n")
        
        if cls.methods:
            visible_methods = [m for m in cls.methods if m.name not in SKIP_METHODS]
            if visible_methods:
                lines.append('<Accordion title="Methods">')
                for m in visible_methods:
                    lines.append(f"- **{'async ' if m.is_async else ''}{m.name}**(`{escape_for_table(m.signature, is_type=True)}`) → `{escape_for_table(m.return_type, is_type=True)}`")
                    if m.docstring:
                        first_line = m.docstring.split('\n')[0][:80]
                        lines.append(f"  {escape_mdx(first_line)}")
                lines.append("</Accordion>\n")
        
        return lines

    def _render_function(self, func: FunctionInfo, package: str) -> List[str]:
        safe_docstring = escape_mdx(func.docstring) if func.docstring else ""
        async_prefix = "async " if func.is_async else ""
        
        lines = [f"### {func.name}()", ""]
        if safe_docstring:
            lines.append(safe_docstring)
            lines.append("")
        
        if package == "rust":
            lines.append(f"```rust\n{async_prefix}fn {func.name}({func.signature}) -> {func.return_type}\n```\n")
        elif package == "typescript":
            lines.append(f"```typescript\n{async_prefix}function {func.name}({func.signature}): {func.return_type}\n```\n")
        else:
            lines.append(f"```python\n{async_prefix}def {func.name}({func.signature}) -> {func.return_type}\n```\n")
        
        if func.params:
            lines.append('<Expandable title="Parameters">')
            for p in func.params:
                lines.append(f"- **{p.name}** (`{escape_for_table(p.type, is_type=True)}`)")
                if p.description: lines.append(f"  {escape_mdx(p.description)}")
            lines.append("</Expandable>\n")
        
        return lines


class ReferenceDocsGenerator:
    """Main generator class for PraisonAI reference documentation."""
    
    def __init__(
        self, 
        docs_root: str = ".",
        source_root: Optional[str] = None,
        layout: LayoutType = LayoutType.GRANULAR
    ):
        self.docs_root = Path(docs_root)
        # Mintlify subpath hosting uses docs/docs.json (see PraisonAIDocs migrate script).
        docs_json_in_docs = self.docs_root / "docs" / "docs.json"
        docs_json_at_root = self.docs_root / "docs.json"
        if docs_json_in_docs.exists():
            self.docs_json_path = docs_json_in_docs
        elif docs_json_at_root.exists():
            self.docs_json_path = docs_json_at_root
        else:
            self.docs_json_path = docs_json_in_docs
        self.layout = layout
        self.nav_updated = False  # whether the last run changed docs.json
        
        # Base source root (PraisonAI monorepo checkout) - defaults to current directory
        base_src = Path(source_root) if source_root else Path.cwd()
        
        # Output sub-folders for Granular mode
        self.ref_base = self.docs_root / "docs/sdk/reference"
        
        self.paths = {
            "praisonaiagents": {
                "source": base_src / "src/praisonai-agents/praisonaiagents",
                "output": self.ref_base / "praisonaiagents",
                "import_prefix": "praisonaiagents",
                "badge_color": "blue",
                "badge_text": "AI Agent",
                "title_suffix": " • AI Agent SDK",
                "github_repo": "https://github.com/MervinPraison/PraisonAI/blob/main/src/praisonai-agents",
            },
            "praisonai": {
                "source": base_src / "src/praisonai/praisonai",
                "output": self.ref_base / "praisonai",
                "import_prefix": "praisonai",
                "badge_color": "purple",
                "badge_text": "AI Agents Framework",
                "title_suffix": " • AI Agents Framework",
                "github_repo": "https://github.com/MervinPraison/PraisonAI/blob/main/src/praisonai",
            },
            "typescript": {
                "source": base_src / "src/praisonai-ts/src",
                "output": self.ref_base / "typescript",
                "import_prefix": "praisonai",
                "badge_color": "green",
                "badge_text": "TypeScript AI Agent",
                "title_suffix": " • TypeScript AI Agent SDK",
                "github_repo": "https://github.com/MervinPraison/PraisonAI/blob/main/src/praisonai-ts",
            },
            "rust": {
                "source": base_src / "src/praisonai-rust",
                "output": self.ref_base / "rust",
                "import_prefix": "praisonai",
                "badge_color": "orange",
                "badge_text": "Rust AI Agent SDK",
                "title_suffix": " • Rust AI Agent SDK",
                "language": "rust",
                "github_repo": "https://github.com/MervinPraison/PraisonAI/blob/main/src/praisonai-rust",
            },
        }


    def generate_all(self, dry_run: bool = False) -> bool:
        """Generate documentation for all packages. Returns False if any package failed."""
        ok = True
        for name in self.paths:
            ok = self.generate_package(name, dry_run=dry_run) and ok
        return ok

    def generate_package(self, package_name: str, dry_run: bool = False, delete_orphans: bool = True,
                         module: Optional[str] = None, update_nav: bool = True) -> bool:
        """Generate documentation for a specific package.

        ``delete_orphans=False`` keeps Rust pages that this run did not write.
        ``module`` writes only the modules with this text in their name (Python and TypeScript).
        ``update_nav=False`` leaves docs.json as it is.
        Returns False when the package is unknown, sources are missing or a wanted module could not be parsed.
        """
        config = self.paths.get(package_name)
        if not config:
            print(f"Unknown package: {package_name}")
            return False
        
        print(f"\n{'='*60}")
        print(f"Generating docs for: {package_name}")
        print(f"{'='*60}")
        
        if not config["source"].exists():
            print(f"Error: Source not found: {config['source']}")
            print("Hint: pass --source-root pointing at a PraisonAI source checkout.")
            return False
        
        if package_name == "typescript":
            parser = TypeScriptDocParser(config["source"])
        elif package_name == "rust":
            from .rust_parser import RustWorkspaceParser
            workspace_parser = RustWorkspaceParser(config["source"])
            # Parse all crates in the workspace
            all_modules = workspace_parser.parse_all()
            generator = MDXGenerator(config["output"], package_name, config, layout=self.layout, docs_root=self.docs_root)
            generated = 0
            for crate_name, modules in all_modules.items():
                print(f"  Crate: {crate_name} ({len(modules)} modules)")
                for info in modules:
                    if info.short_name in SKIP_MODULES:
                        continue
                    print(f"    Processing: {info.name}")
                    results = generator.generate_module_doc(info, dry_run=dry_run)
                    if results:
                        generated += 1
                        for r in results:
                            if dry_run:
                                print(f"      Would generate: {r.name}")
                            else:
                                print(f"      Generated: {r.name}")
            
            if generator.generated_files and not dry_run:
                if delete_orphans:
                    print("\nCleaning up orphaned MDX files...")
                    self.cleanup_orphaned_files(config["output"], generator.generated_files)
                if update_nav:
                    print("\nUpdating docs.json navigation...")
                    self.nav_updated = self.update_docs_json(package_name, sorted(list(generator.generated_files)))
            return True
        else:
            parser = PythonDocParser(config["source"], config["import_prefix"])
        
        generator = MDXGenerator(config["output"], package_name, config, layout=self.layout, docs_root=self.docs_root)
        modules = parser.get_modules()
        print(f"Found {len(modules)} modules")
        
        # Two-pass generation for Used By cross-references:
        # Pass 1: Parse all modules and build the index
        print("  Pass 1: Building cross-reference index...")
        parsed_modules = []
        for path in modules:
            if path.split(".")[-1] in SKIP_MODULES:
                continue
            info = parser.parse_module(path)
            if info:
                parsed_modules.append(info)
        
        # Build the Used By index from all parsed modules
        generator._build_used_by_index(parsed_modules)
        print(f"  Built index with {len(generator.used_by_index)} functions tracked")
        
        # Pass 2: Generate documentation with cross-references
        print("  Pass 2: Generating documentation...")
        generated = 0
        for info in parsed_modules:
            if module and module not in info.name:
                continue
            print(f"  Processing: {info.name}")
            results = generator.generate_module_doc(info, dry_run=dry_run)
            if results:
                generated += 1
                for r in results:
                    if dry_run:
                        print(f"    Would generate: {r.name}")
                    else:
                        print(f"    Generated: {r.name}")
        
        if generator.generated_files and not dry_run:
            # NOTE: Cleanup disabled - was incorrectly deleting valid files
            # print(f"\nCleaning up orphaned MDX files...")
            # self.cleanup_orphaned_files(config["output"], generator.generated_files)
            
            if update_nav:
                print("\nUpdating docs.json navigation...")
                self.nav_updated = self.update_docs_json(
                    package_name, sorted(list(generator.generated_files)), keep_others=bool(module))
        return not any(module is None or module in name for name in parser.failed)

    def cleanup_orphaned_files(self, output_dir: Path, current_files: set):
        """Delete MDX files that are no longer part of the generated set."""
        for sub_dir in ["functions", "classes", "modules"]:
            target_dir = output_dir / sub_dir
            if not target_dir.exists():
                continue
                
            for mdx_file in target_dir.glob("*.mdx"):
                rel_path = str(mdx_file.relative_to(self.docs_root))
                nav_path = rel_path.replace('.mdx', '').replace('\\', '/')
                if nav_path not in current_files:
                    print(f"    Deleting orphaned file: {mdx_file.name}")
                    mdx_file.unlink()
            print(f"Updated package with {len(current_files)} pages")


    def update_docs_json(self, package_name: str, generated_pages: List[str], keep_others: bool = False) -> bool:
        """List the generated pages in the group Reference of docs.json. Returns False when it was not changed.

        ``keep_others`` only adds pages, and keeps what the package lists already.
        """
        def unchanged(reason: str) -> bool:
            print(f"  Navigation not changed: {reason}")
            return False

        if not self.docs_json_path.exists():
            return unchanged(f"{self.docs_json_path} not found")
        
        try:
            with open(self.docs_json_path, 'r', encoding='utf-8') as f:
                docs_config = json.load(f)
            
            sdk_tab = next((t for t in docs_config.get('navigation', {}).get('tabs', []) if t.get('tab') in ('SDK Reference', 'SDK')), None)
            if not sdk_tab:
                return unchanged(f"no tab SDK Reference in {self.docs_json_path}")
            
            ref_group = next((g for g in sdk_tab.get('groups', []) if isinstance(g, dict) and g.get('group') == 'Reference'), None)
            if not ref_group:
                return unchanged(f"no group Reference in the tab {sdk_tab['tab']} of {self.docs_json_path}")
            
            package_group = next((pg for pg in ref_group.get('pages', []) if isinstance(pg, dict) and pg.get('group') == package_name), None)
            
            if not package_group:
                package_group = {"group": package_name, "pages": []}
                ref_group['pages'].append(package_group)
            
            # Links count from the folder of docs.json, the generated names from docs_root.
            prefix = self.docs_json_path.parent.relative_to(self.docs_root).as_posix() + "/"
            pages = {p[len(prefix):] if p.startswith(prefix) else p for p in generated_pages}
            if keep_others:
                # Only add. Other links, groups and their settings stay as they are.
                entries = package_group.setdefault('pages', [])
                listed = list(entries)
                while listed:
                    page = listed.pop()
                    if isinstance(page, dict):
                        listed.extend(page.get('pages', []))
                    else:
                        pages.discard(page)
            else:
                entries = package_group['pages'] = []
            
            if self.layout == LayoutType.GRANULAR:
                for title, icon in (("Modules", "box"), ("Classes", "brackets-curly"), ("Functions", "function")):
                    found = sorted(p for p in pages if f"/{title.lower()}/" in p)
                    if not found:
                        continue
                    group = next((e for e in entries if isinstance(e, dict) and e.get('group') == title), None)
                    if group is None:
                        group = {"group": title, "icon": icon, "pages": []}
                        entries.append(group)
                    for page in found:
                        bisect.insort(group.setdefault('pages', []), page, key=str)
            else:
                entries.extend(p for p in sorted(pages) if not p.lower().endswith(('/index', '/__init__')))
            
            with open(self.docs_json_path, 'w', encoding='utf-8') as f:
                json.dump(docs_config, f, indent=2)
                f.write("\n")

            page_count = sum(len(e.get('pages', [])) if isinstance(e, dict) else 1 for e in entries)
            print(f"  Updated docs.json: {page_count} pages for {package_name}")
            return True

        except Exception as exc:
            print(f"  Error updating docs.json for {package_name}: {exc}")
            raise

if __name__ == "__main__":
    import argparse
    import sys

    # The Rust parser needs this module in a package. `praisonai_tools` itself
    # would need praisonaiagents, which this script does without.
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from docs_generator.generator import LayoutType, ReferenceDocsGenerator

    parser = argparse.ArgumentParser(description="PaisonAI Reference Documentation Generator")
    parser.add_argument("--layout", type=str, choices=["legacy", "granular"], default="granular", help="Documentation layout type")
    parser.add_argument("--docs-root", default=".",
                        help="Root directory of the documentation repository (default: current directory)")
    parser.add_argument("--source-root",
                        help="Root of the PraisonAI source checkout (default: current directory)")
    args = parser.parse_args()
    
    layout = LayoutType.LEGACY if args.layout == "legacy" else LayoutType.GRANULAR
    generator = ReferenceDocsGenerator(docs_root=args.docs_root, source_root=args.source_root, layout=layout)
    sys.exit(0 if generator.generate_all() else 1)
