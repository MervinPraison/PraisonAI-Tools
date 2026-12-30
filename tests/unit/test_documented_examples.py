"""The Python examples in the README, docs, examples and docstrings must match the code.

The examples are not run. Each is parsed, its imports from this package and from
praisonaiagents are looked up, and the arguments of calls to imported names, to
functions of imported modules, and to methods of objects made from imported classes,
are checked against the signatures.
"""

import ast
import builtins
import importlib
import importlib.util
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
    """The code after "Usage:" in a module docstring, up to the next line that is not indented, without shell commands.

    Code that is not indented at all is returned too, up to the next heading, so that it is checked and not skipped.
    """
    match = re.search(r"^Usage:[ ]*\n\s*?(^[ ]+\S.*?(?=^\S|\Z)|^\S.*?(?=^[A-Z][\w /()-]*:[ ]*$|\Z))",
                      docstring or "", re.DOTALL | re.MULTILINE)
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


def _names_in_source(module):
    """The top level names of a module, read without importing it."""
    names = set()
    for node in ast.parse(Path(importlib.util.find_spec(module).origin).read_text(encoding="utf-8")).body:
        for part in ast.walk(node) if not isinstance(node, (ast.FunctionDef, ast.ClassDef)) else [node]:
            if isinstance(part, (ast.FunctionDef, ast.ClassDef)):
                names.add(part.name)
            elif isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
                names.add(part.id)
            elif isinstance(part, ast.alias):
                names.add(part.asname or part.name)
    return names


def _lookup(module, name):
    """The imported object, or None if an optional package is missing (the name must be in the source then)."""
    try:
        owner = importlib.import_module(module)
        try:
            return getattr(owner, name)
        except AttributeError:
            return importlib.import_module(f"{module}.{name}")  # "from package import module"
    except ImportError as e:
        if (e.name or "").startswith(PACKAGES):  # the missing thing is ours, not an optional package
            raise
        if module != "praisonai_tools.tools" and module.startswith("praisonai_tools."):
            if name not in _names_in_source(module):
                raise ImportError(f"no {name} in the source of {module}") from None
        return None


def _undefined(tree):
    """Names that the code calls and never imports, defines or assigns."""
    defined = set(dir(builtins))
    for node in ast.walk(tree):
        if isinstance(node, ast.alias):
            defined.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
    return {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)} - defined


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

    def resolve(func):
        """The imported name, or the function of an imported module, that the code calls."""
        if isinstance(func, ast.Name):
            return known.get(func.id)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            owner = known.get(func.value.id)
            if inspect.ismodule(owner):
                try:
                    return _lookup(owner.__name__, func.attr)
                except ImportError:
                    raise AssertionError(f"line {func.lineno}: {owner.__name__} has no {func.attr}") from None
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            made = resolve(node.value.func)
            for target in node.targets:
                if isinstance(target, ast.Name) and inspect.isclass(made):
                    objects[target.id] = made
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        target = resolve(node.func)
        if target is not None:
            _check_call(ast.unparse(node.func), target, node)
        elif isinstance(node.func, ast.Attribute):
            value = node.func.value
            cls = objects.get(value.id) if isinstance(value, ast.Name) else None
            if isinstance(value, ast.Call) and inspect.isclass(resolve(value.func)):  # Tool().method()
                cls = resolve(value.func)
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
    if name.startswith("praisonai_tools"):  # a docstring example is complete, one in a page can go on from another
        assert not _undefined(ast.parse(EXAMPLES[name]))


@pytest.mark.parametrize("code,error", [
    ("from praisonai_tools import NoSuchTool", "has no NoSuchTool"),
    ("from praisonaiagents.tools import no_such_tool", "has no no_such_tool"),
    ("from praisonai_tools import LineTool\nline = LineTool()\nline.send_message(to='x')", "has no send_message"),
    ("from praisonai_tools import LineTool\nline = LineTool()\nline.push_message(user='x')", "push_message"),
    ("from praisonaiagents import Task\nTask(dependencies=[])", "dependencies"),
    ("from praisonai_tools.tools import json_tools\njson_tools.load('x')", "has no load"),
    ("from praisonai_tools.tools import json_tools\njson_tools.read_json(nope=1)", "read_json"),
    ("from praisonai_tools import LineTool\nLineTool().send_message(to='x')", "has no send_message"),
    ("from praisonai_tools.tools.wikipedia_tools import no_such_function", "has no no_such_function"),
])
def test_the_check_finds_faults(code, error):
    with pytest.raises(AssertionError, match=error):
        _check(code)


def test_usage_that_is_not_indented_is_not_skipped():
    assert _usage("Title\n\nUsage:\nfrom x import y\n\nor\ny()\n\nNotes:\nText") == "from x import y\n\nor\ny()\n"
    assert _usage("Title\n\nUsage:\n    y()\n\nText after the code.").strip() == "y()"


def test_a_name_that_is_not_imported_is_found():
    assert _undefined(ast.parse("from x import y\na = Agent(tools=[y])\nprint(a)")) == {"Agent"}
