"""Applies to every test of the repository."""

import ast
import os

# Unless live tests were asked for, no test may reach a paid service or a real
# account by accident, so the keys leave the environment before the tests load.
_SECRETS = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_WEBHOOK_URL")


def _asks_for_live(node, wanted=True):
    """Whether a marker expression names ``live`` outside of a ``not``. Its grammar is a part of Python's."""
    if isinstance(node, ast.UnaryOp):
        return _asks_for_live(node.operand, not wanted)
    if isinstance(node, ast.Name):
        return wanted and node.id == "live"
    return any(_asks_for_live(child, wanted) for child in ast.iter_child_nodes(node))


def pytest_configure(config):
    expression = config.option.markexpr or ""
    try:
        if _asks_for_live(ast.parse(expression.strip() or "None", mode="eval")):
            return
    except SyntaxError:
        pass  # pytest reports it
    # A -m on the command line replaces the one in pyproject.toml.
    config.option.markexpr = f"({expression}) and not live" if expression else "not live"
    os.environ["LITELLM_MODE"] = "PRODUCTION"  # litellm loads no .env file then
    for name in list(os.environ):
        if name.endswith(_SECRETS):
            del os.environ[name]
