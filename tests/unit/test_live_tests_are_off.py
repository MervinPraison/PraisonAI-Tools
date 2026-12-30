"""A plain pytest run must not call paid services or change real accounts."""

import ast
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIVE = [
    "tests/integration/test_jira_kanban_real.py::test_jira_kanban_real",
    "tests/test_marketplace_agentic.py::test_marketplace_tools_with_mock_agent",
    "tests/test_marketplace_agentic_agentfolio.py::test_agentfolio_agentic",
    "tests/test_marketplace_tools.py::test_joy_trust_real_api",
    "tests/test_n8n_integration.py::TestN8nIntegration::test_list_workflows_integration",
    "tests/test_registry_proxy.py::test_live_smoke",
    "praisonai_tools/recipe_tools/tests/test_llm_tool.py::TestLLMTool::test_complete_openai",
    "praisonai_tools/recipe_tools/tests/test_llm_tool.py::TestLLMTool::test_complete_with_system",
    "praisonai_tools/recipe_tools/tests/test_llm_tool.py::TestLLMTool::test_extract_json",
    "praisonai_tools/recipe_tools/tests/test_llm_tool.py::TestConvenienceFunctions::test_llm_complete",
]


def _pytest(*args, **env):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=ROOT, env={**os.environ, "PYTEST_ADDOPTS": "", **env}, capture_output=True, text=True, timeout=100,
    )
    return done.stdout + done.stderr


def test_live_tests_run_only_when_asked_for():
    files = sorted({test.split("::")[0] for test in LIVE})
    plain = _pytest("--collect-only", *files)
    live = _pytest("--collect-only", "-m", "live", *files)
    other = _pytest("--collect-only", "-m", "not requires_video_deps", *files)
    for test in LIVE:
        assert test not in plain
        assert test not in other
        assert test in live


@pytest.mark.parametrize("expression", ["", "not (live)"])
def test_keys_are_removed(expression):
    # Runs the next test in a process that has a key.
    args = ["-m", expression] if expression else []
    assert "1 passed" in _pytest(f"{__file__}::test_no_key_in_this_process", *args, OPENAI_API_KEY="sk-dummy")


@pytest.mark.parametrize("expression,asked", [
    ("live", True), ("live and not slow", True), ("not (not live)", True),
    ("not live", False), ("not (live)", False), ("not (slow or live)", False), ("not live_view", False), ("live_view", False),
])
def test_which_expressions_ask_for_live_tests(expression, asked):
    assert runpy.run_path(str(ROOT / "conftest.py"))["_asks_for_live"](ast.parse(expression, mode="eval")) is asked


def test_no_key_in_this_process():
    assert "OPENAI_API_KEY" not in os.environ
