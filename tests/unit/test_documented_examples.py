"""The Python examples in the README, docs, examples and docstrings must match the code.

The examples are not run. Each is parsed, its imports from this package and from
praisonaiagents are looked up, and the arguments of calls to imported names, and
to methods of objects made from imported classes, are checked against the signatures.
"""

import ast
import importlib
import inspect
import re
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ("praisonai_tools", "praisonaiagents")
_FENCE = re.compile(r"^```python\n(.*?)^```", re.DOTALL | re.MULTILINE)
_SHELL = re.compile(r"\s*(python -m |pip install |praisonai[\w-]* )")


def _usage(docstring):
    """The code after "Usage:" in a module docstring, up to the next line that is not indented, without shell commands."""
    match = re.search(r"^Usage:[ ]*\n(.*?)(?=^\S|\Z)", docstring or "", re.DOTALL | re.MULTILINE)
    lines = match.group(1).splitlines() if match else []
    return textwrap.dedent("\n".join(line for line in lines if not _SHELL.match(line)))


def _examples():
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        text = path.read_text(encoding="utf-8")
        for match in _FENCE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            yield f"{path.relative_to(ROOT)}:{line}", textwrap.dedent(match.group(1))
    for path in sorted((ROOT / "examples").rglob("*.py")):
        yield str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")
    for path in sorted((ROOT / "praisonai_tools").rglob("*.py")):
        code = _usage(ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))))
        if code.strip():
            yield str(path.relative_to(ROOT)), code


def _lookup(module, name):
    """The imported object, or None if an optional package is missing."""
    try:
        owner = importlib.import_module(module)
        try:
            return getattr(owner, name)
        except AttributeError:
            return importlib.import_module(f"{module}.{name}")  # "from package import module"
    except ImportError as e:
        if (e.name or "").startswith(PACKAGES):  # the missing thing is ours, not an optional package
            raise
        return None


def _check_call(where, target, call):
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        return
    try:
        signature.bind(*call.args, **{k.arg: k.value for k in call.keywords})
    except TypeError as e:
        raise AssertionError(f"line {call.lineno}: {where}: {e}") from None


def _check(code):
    tree = ast.parse(code)
    known, objects = {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in PACKAGES:
            for alias in node.names:
                if alias.name == "*":
                    continue
                try:
                    known[alias.asname or alias.name] = _lookup(node.module, alias.name)
                except ImportError:
                    raise AssertionError(f"line {node.lineno}: {node.module} has no {alias.name}") from None
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                and inspect.isclass(known.get(node.value.func.id))):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    objects[target.id] = known[node.value.func.id]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and known.get(node.func.id) is not None:
            _check_call(node.func.id, known[node.func.id], node)
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            cls = objects.get(node.func.value.id)
            if cls is None:
                continue
            method = inspect.getattr_static(cls, node.func.attr, None)
            if method is None:
                assert hasattr(cls, "__getattr__"), f"line {node.lineno}: {cls.__name__} has no {node.func.attr}()"
            elif inspect.isfunction(method):
                _check_call(f"{cls.__name__}.{node.func.attr}", method.__get__(object()), node)


EXAMPLES = dict(_examples())


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_matches_the_code(name):
    _check(EXAMPLES[name])


@pytest.mark.parametrize("code,error", [
    ("from praisonai_tools import NoSuchTool", "has no NoSuchTool"),
    ("from praisonaiagents.tools import no_such_tool", "has no no_such_tool"),
    ("from praisonai_tools import LineTool\nline = LineTool()\nline.send_message(to='x')", "has no send_message"),
    ("from praisonai_tools import LineTool\nline = LineTool()\nline.push_message(user='x')", "push_message"),
    ("from praisonaiagents import Task\nTask(dependencies=[])", "dependencies"),
])
def test_the_check_finds_faults(code, error):
    with pytest.raises(AssertionError, match=error):
        _check(code)
