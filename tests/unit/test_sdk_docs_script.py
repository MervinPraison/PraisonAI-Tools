"""scripts/generate-sdk-docs.py, which `praisonai docs generate` starts."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts/generate-sdk-docs.py"


@pytest.fixture
def folders(tmp_path):
    package = tmp_path / "p/praisonaiagents"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "_LAZY_IMPORTS = {'hello': ('praisonaiagents.greet', 'hello'), 'bye': ('praisonaiagents.leave', 'bye')}\n")
    (package / "greet.py").write_text('"""Greetings."""\n\ndef hello():\n    """Says hello."""\n')
    (package / "leave.py").write_text('"""Leaving."""\n\ndef bye():\n    """Says bye."""\n')
    (tmp_path / "d/docs").mkdir(parents=True)
    return package, tmp_path / "d/docs/sdk/reference/praisonaiagents"


def write_nav(path, pages=(), tab="SDK Reference"):
    path.write_text(json.dumps({"navigation": {"tabs": [{"tab": tab, "groups": [
        {"group": "Reference", "pages": [{"group": "praisonaiagents", "pages": list(pages)}]}]}]}}))


def run(folders, *options):
    """Runs with -S (no site-packages): the script needs only the standard library."""
    package, output = folders
    return subprocess.run(
        [sys.executable, "-S", str(SCRIPT), "--package", str(package), "--output", str(output), *options],
        capture_output=True, text=True, timeout=60)


def names(output):
    return {page.relative_to(output).as_posix() for page in output.rglob("*.mdx")}


def test_writes_the_pages_and_leaves_the_navigation(folders):
    nav = folders[1].parents[2] / "docs.json"
    write_nav(nav)
    before = nav.read_text()
    result = run(folders, "--force")
    assert result.returncode == 0, result.stderr
    assert {"modules/greet.mdx", "functions/hello.mdx", "functions/bye.mdx"} <= names(folders[1])
    assert nav.read_text() == before


def test_dry_run_writes_nothing(folders):
    result = run(folders, "--dry-run", "--update-nav")
    assert result.returncode == 0, result.stderr
    assert "Would generate: greet.mdx" in result.stdout
    assert not names(folders[1])


@pytest.mark.parametrize("nav, prefix", [("docs/docs.json", ""), ("docs.json", "docs/")])
def test_one_module_joins_the_navigation(folders, nav, prefix):
    root = folders[1].parents[3]
    listed = f"{prefix}sdk/reference/praisonaiagents/functions/bye"
    write_nav(root / nav, [{"group": "Functions", "pages": [listed]}])
    result = run(folders, "--module", "greet", "--update-nav")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "functions/hello.mdx" in names(folders[1]) and "functions/bye.mdx" not in names(folders[1])
    groups = json.loads((root / nav).read_text())["navigation"]["tabs"][0]["groups"][0]["pages"][0]["pages"]
    functions = next(group["pages"] for group in groups if group["group"] == "Functions")
    assert functions == [listed, f"{prefix}sdk/reference/praisonaiagents/functions/hello"]


def test_exit_code_when_the_navigation_cannot_change(folders):
    assert run(folders, "--update-nav").returncode == 1
    write_nav(folders[1].parents[2] / "docs.json", tab="Other")
    result = run(folders, "--update-nav")
    assert result.returncode == 1
    assert "Navigation not changed" in result.stdout


def test_exit_code_for_a_missing_package(folders, tmp_path):
    result = run((tmp_path / "missing", folders[1]))
    assert result.returncode == 1
    assert str(tmp_path / "missing") in result.stdout
