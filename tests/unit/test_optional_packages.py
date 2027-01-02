"""The package must load as a whole when optional packages are missing."""

import subprocess
import sys
import textwrap

import pytest

OPTIONAL = {
    "arxiv_tools": ("arxiv", "search_arxiv"),
    "calculator_tools": ("sympy", "evaluate"),
    "newspaper_tools": ("newspaper", "get_article"),
    "pandas_tools": ("pandas", "filter_data"),
    "wikipedia_tools": ("wikipedia", "wiki_search"),
    "yaml_tools": ("jsonschema", "read_yaml"),
}
BLOCK = f"import sys\nfor name in {sorted(package for package, _ in OPTIONAL.values())}: sys.modules[name] = None\n"


def _python(code):
    """Runs code in a new process, so that nothing is imported yet."""
    result = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_the_classes_import_without_optional_packages():
    out = _python(BLOCK + textwrap.dedent("""
        from praisonai_tools import ArxivTools, CalculatorTools, NewspaperTools, PandasTools, WikipediaTools
        print(ArxivTools.__name__)
    """))
    assert "ArxivTools" in out


def test_star_import_without_optional_packages():
    out = _python(BLOCK + "from praisonai_tools import *\nprint(ArxivTools.__name__, WikipediaTools.__name__)")
    assert "ArxivTools WikipediaTools" in out


def test_a_star_import_leaves_out_what_cannot_be_used():
    show = """
        import praisonai_tools, praisonai_tools.tools as tools
        for module in (praisonai_tools, tools):
            print("wiki_search" in dir(module), "wiki_search" in module.__all__, "WikipediaTools" in module.__all__)
    """
    assert _python(BLOCK + textwrap.dedent(show)).split() == ["True", "False", "True"] * 2
    found = "import importlib.util as u\nreal = u.find_spec\nu.find_spec = lambda name, *a: name == 'wikipedia' or real(name, *a)\n"
    assert _python(found + textwrap.dedent(show)).split() == ["True", "True", "True"] * 2


def test_every_tool_module_loads_without_optional_packages():
    out = _python(BLOCK + textwrap.dedent("""
        import importlib, pkgutil
        import praisonai_tools.tools
        failed = []
        for module in pkgutil.walk_packages(praisonai_tools.tools.__path__, "praisonai_tools.tools."):
            try:
                importlib.import_module(module.name)
            except Exception as e:
                failed.append((module.name, repr(e)))
        print("failed:", failed)
    """))
    assert "failed: []" in out


@pytest.mark.parametrize("module", OPTIONAL)
def test_using_a_function_says_what_to_install(module):
    _, function = OPTIONAL[module]
    out = _python(BLOCK + textwrap.dedent(f"""
        try:
            from praisonai_tools.tools.{module} import {function}
        except ImportError as e:
            print("message:", e)
        from praisonai_tools.tools import {module}
        assert not any(name == "{function}" for name in vars({module}))
        try:
            {module}.no_such_function
        except AttributeError as e:
            print(e)
    """))
    assert "install" in out
    assert "has no attribute 'no_such_function'" in out


@pytest.mark.parametrize("module", OPTIONAL)
def test_a_function_is_there_after_installing_the_package(module):
    """A notebook imports the function, installs the package and imports again in the same process."""
    _, function = OPTIONAL[module]
    out = _python(BLOCK + textwrap.dedent(f"""
        import importlib.machinery, types
        try:
            from praisonai_tools.tools.{module} import {function}
        except ImportError:
            print("missing")
        for name in ("arxiv", "jsonschema", "newspaper", "numpy", "pandas", "pint", "sympy", "wikipedia", "yaml"):
            fake = types.ModuleType(name)
            fake.__spec__ = importlib.machinery.ModuleSpec(name, None)
            fake.set_lang = lambda language: None
            sys.modules[name] = fake
        from praisonai_tools.tools.{module} import {function}
        print({function}.__name__)
    """))
    assert out.split() == ["missing", function]


def test_functions_work_when_the_package_is_there():
    out = _python("""
        import importlib.machinery, sys, types
        fake = types.ModuleType("wikipedia")
        fake.__spec__ = importlib.machinery.ModuleSpec("wikipedia", None)
        fake.set_lang = lambda language: None
        fake.search = lambda query, results, suggestion: ([query], None)
        sys.modules["wikipedia"] = fake
        from praisonai_tools.tools.wikipedia_tools import wiki_search
        print(wiki_search("Ada"))
    """)
    assert "{'results': ['Ada'], 'suggestion': None}" in out


@pytest.mark.parametrize("module", OPTIONAL)
def test_running_a_module_says_what_to_install(module):
    """``python -m praisonai_tools.tools.<module>`` shows the install message, not a NameError from the demo."""
    code = BLOCK + f"import runpy\nrunpy.run_module('praisonai_tools.tools.{module}', run_name='__main__')"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode != 0
    assert result.stderr.strip().splitlines()[-1].startswith(("ImportError", "Run: pip install")), result.stderr
    assert "NameError" not in result.stderr
