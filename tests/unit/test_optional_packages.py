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


def test_every_module_loads_without_optional_packages():
    out = _python(BLOCK + textwrap.dedent("""
        import importlib, pkgutil
        import praisonai_tools
        failed = []
        for module in pkgutil.walk_packages(praisonai_tools.__path__, "praisonai_tools."):
            if module.name.endswith("__main__"):
                continue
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
