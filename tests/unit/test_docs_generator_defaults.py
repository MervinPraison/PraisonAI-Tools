"""Regression tests for issue #131: no maintainer-specific default paths."""

import inspect
from pathlib import Path

import pytest

generator_mod = pytest.importorskip("praisonai_tools.docs_generator.generator")


def test_default_roots_are_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gen = generator_mod.ReferenceDocsGenerator()
    assert gen.docs_root == Path(".")
    assert gen.paths["praisonaiagents"]["source"] == tmp_path / "src/praisonai-agents/praisonaiagents"


def test_custom_source_root_honoured(tmp_path):
    gen = generator_mod.ReferenceDocsGenerator(docs_root=str(tmp_path), source_root=str(tmp_path))
    assert gen.paths["praisonai"]["source"] == tmp_path / "src/praisonai/praisonai"


def test_missing_source_prints_hint(tmp_path, capsys):
    gen = generator_mod.ReferenceDocsGenerator(docs_root=str(tmp_path), source_root=str(tmp_path))
    assert gen.generate_package("praisonaiagents", dry_run=True) is False
    out = capsys.readouterr().out
    assert "Source not found" in out and "--source-root" in out


def test_no_maintainer_paths_in_defaults():
    import praisonai_tools.cli as cli
    from praisonai_tools.docs_generator import __main__ as dg_main, generate_rust_docs

    for mod in (cli, dg_main, generate_rust_docs, generator_mod):
        assert "/Users/praison" not in inspect.getsource(mod)


def test_rust_missing_workspace_exits_nonzero(tmp_path, monkeypatch, capsys):
    import sys

    from praisonai_tools.docs_generator import __main__ as dg_main

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "docs_generator",
            "--package",
            "rust",
            "--dry-run",
            "--rust-path",
            str(tmp_path / "missing"),
            "--docs-root",
            str(tmp_path),
        ],
    )
    assert dg_main.main() == 1
    assert "Rust workspace not found" in capsys.readouterr().out


def test_rust_missing_workspace_keeps_docs_json(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from praisonai_tools.docs_generator import generate_rust_docs

    docs_json = tmp_path / "docs.json"
    original = {"navigation": {"tabs": [{"tab": "SDK", "groups": [
        {"group": "Reference", "pages": [{"group": "rust", "pages": ["keep"]}]}]}]}}
    docs_json.write_text(json.dumps(original))
    monkeypatch.setattr(sys, "argv", [
        "generate_rust_docs.py", "--rust-path", str(tmp_path / "missing"), "--docs-root", str(tmp_path)])
    assert generate_rust_docs.main() == 1
    assert json.loads(docs_json.read_text()) == original
    assert "--rust-path" in capsys.readouterr().out


def test_tools_cli_docs_generate_accepts_rust(tmp_path, monkeypatch, capsys):
  """praisonai-tools docs-generate must expose the same packages as the module CLI."""
  import sys

  crate = tmp_path / "checkout/src/praisonai-rust"
  (crate / "praisonai/src").mkdir(parents=True)
  (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
  (crate / "praisonai/src/lib.rs").write_text("/// Says hello.\npub fn hello() {}\n")
  monkeypatch.chdir(tmp_path)
  monkeypatch.setattr(
      sys,
      "argv",
      [
          "praisonai-tools",
          "docs-generate",
          "--package",
          "rust",
          "--dry-run",
          "--source-root",
          str(tmp_path / "checkout"),
          "--docs-root",
          str(tmp_path),
      ],
  )
  from praisonai_tools import cli as tools_cli

  assert tools_cli.main() == 0
  assert "Would generate: hello.mdx" in capsys.readouterr().out


def test_rust_path_is_used_for_all_packages(tmp_path, monkeypatch):
    import sys

    from praisonai_tools.docs_generator import __main__ as dg_main

    seen = {}

    def generate_all(self, dry_run=False):
        seen.update(self.paths["rust"])
        return True

    monkeypatch.setattr(generator_mod.ReferenceDocsGenerator, "generate_all", generate_all)
    monkeypatch.setattr(sys, "argv", ["docs_generator", "--rust-path", str(tmp_path / "rust"), "--docs-root", str(tmp_path)])
    assert dg_main.main() == 0
    assert seen["source"] == tmp_path / "rust"


def test_module_cli_passes_source_root(tmp_path, monkeypatch, capsys):
    import sys

    from praisonai_tools.docs_generator import __main__ as dg_main

    monkeypatch.setattr(sys, "argv", [
        "docs_generator", "--package", "praisonai", "--dry-run",
        "--docs-root", str(tmp_path), "--source-root", str(tmp_path)])
    assert dg_main.main() == 1
    assert str(tmp_path / "src/praisonai/praisonai") in capsys.readouterr().out


@pytest.mark.parametrize("extra, expected", [
    ([], "checkout/src/praisonai-rust"),
    (["--rust-path", "elsewhere"], "elsewhere"),
])
def test_module_cli_rust_uses_source_root(tmp_path, monkeypatch, capsys, extra, expected):
    import sys

    from praisonai_tools.docs_generator import __main__ as dg_main

    crate = tmp_path / expected
    (crate / "praisonai/src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
    (crate / "praisonai/src/lib.rs").write_text("/// Says hello.\npub fn hello() {}\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", [
        "docs_generator", "--package", "rust", "--dry-run", "--source-root", "checkout", *extra])
    assert dg_main.main() == 0
    assert "Would generate: hello.mdx" in capsys.readouterr().out


def test_generator_script_accepts_both_roots(tmp_path):
    """Runs with -S (no site-packages): the script needs only the standard library."""
    import subprocess
    import sys

    source, docs = tmp_path / "checkout", tmp_path / "docs-repo"
    crate = source / "src/praisonai-rust"
    (crate / "praisonai/src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
    (crate / "praisonai/src/lib.rs").write_text("/// Says hello.\npub fn hello() {}\n")
    docs.mkdir()
    script = Path(generator_mod.__file__)
    result = subprocess.run(
        [sys.executable, "-S", script.name, "--source-root", str(source), "--docs-root", str(docs)],
        cwd=script.parent, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1, result.stderr  # the other three packages are not there
    assert (docs / "docs/sdk/reference/rust/functions/hello.mdx").exists()


def test_rust_updates_nested_docs_json(tmp_path, monkeypatch):
    import json
    import sys

    from praisonai_tools.docs_generator import generate_rust_docs

    crate = tmp_path / "rust"
    (crate / "praisonai/src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
    (crate / "praisonai/src/lib.rs").write_text("/// Says hello.\npub fn hello() {}\n")
    nested = tmp_path / "docs/docs.json"
    nested.parent.mkdir()
    nested.write_text(json.dumps({"navigation": {"tabs": [{"tab": "SDK", "groups": [
        {"group": "Reference", "pages": []}]}]}}))
    monkeypatch.setattr(sys, "argv", [
        "generate_rust_docs.py", "--rust-path", str(crate), "--docs-root", str(tmp_path)])
    generate_rust_docs.main()
    assert "rust" in nested.read_text() and "hello" in nested.read_text()


def test_rust_script_writes_the_same_pages(tmp_path):
    """Runs with -S (no site-packages): the script needs only the standard library."""
    import json
    import subprocess
    import sys

    crate = tmp_path / "checkout/src/praisonai-rust"
    (crate / "praisonai/src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
    (crate / "praisonai/src/lib.rs").write_text(
        "/// Says hello.\npub fn hello() {}\n\n"
        "/// A greeter.\npub struct Greeter {\n    pub name: String,\n}\n\n"
        "impl Greeter {\n    /// Greets.\n    pub fn greet(&self) -> String { hello(); String::new() }\n}\n")

    def pages(name, generate):
        root = tmp_path / name
        root.mkdir()
        (root / "docs.json").write_text(json.dumps({"navigation": {"tabs": [{"tab": "SDK", "groups": [
            {"group": "Reference", "pages": []}]}]}}))
        own_page = root / "docs/sdk/reference/rust/functions/own.mdx"
        own_page.parent.mkdir(parents=True)
        own_page.write_text("written by hand")
        generate(root)
        return {f.relative_to(root).as_posix(): f.read_text() for f in root.rglob("*") if f.is_file()}

    script = Path(generator_mod.__file__).with_name("generate_rust_docs.py")
    from_script = pages("script", lambda root: subprocess.run(
        [sys.executable, "-S", script.name, "--rust-path", str(crate), "--docs-root", str(root)],
        cwd=script.parent, check=True, timeout=60))
    from_generator = pages("generator", lambda root: generator_mod.ReferenceDocsGenerator(
        docs_root=str(root), source_root=str(tmp_path / "checkout")).generate_package("rust"))
    assert "```rust\nfn hello() -> ()" in from_script["docs/sdk/reference/rust/functions/hello.mdx"]
    assert "docs/sdk/reference/rust/functions/Greeter-greet.mdx" in from_script
    # Only the generator deletes pages that it did not write.
    assert from_script.pop("docs/sdk/reference/rust/functions/own.mdx") == "written by hand"
    assert from_script == from_generator


LIB = "/// Says hello.\npub fn hello() {}\n"


def _rust_checkout(root):
    crate = root / "src/praisonai-rust"
    (crate / "praisonai/src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[workspace]\nmembers = ["praisonai"]\n')
    (crate / "praisonai/src/lib.rs").write_text(LIB)
    return root


@pytest.mark.parametrize("tab", ["SDK Reference", "SDK"])
@pytest.mark.parametrize("folder, link", [
    ("docs", "sdk/reference/rust/functions/hello"),
    ("", "docs/sdk/reference/rust/functions/hello"),
])
def test_navigation_links_lead_from_docs_json_to_the_page(tmp_path, tab, folder, link):
    import json

    source, docs = _rust_checkout(tmp_path / "checkout"), tmp_path / "docs-repo"
    docs_json = docs / folder / "docs.json"
    docs_json.parent.mkdir(parents=True)
    docs_json.write_text(json.dumps({"navigation": {"tabs": [{"tab": tab, "groups": [
        {"group": "Reference", "pages": []}]}]}}))

    generator = generator_mod.ReferenceDocsGenerator(docs_root=str(docs), source_root=str(source))
    assert generator.generate_package("rust") is True

    package, = json.loads(docs_json.read_text())["navigation"]["tabs"][0]["groups"][0]["pages"]
    functions = next(g for g in package["pages"] if g["group"] == "Functions")
    assert functions["pages"] == [link]
    assert (docs_json.parent / f"{link}.mdx").exists()
    assert docs_json.read_text().endswith("}\n")


@pytest.mark.parametrize("tabs, message", [
    ([{"tab": "Docs", "groups": []}], "no tab SDK Reference"),
    ([{"tab": "SDK Reference", "groups": []}], "no group Reference"),
])
def test_says_when_the_navigation_is_not_changed(tmp_path, capsys, tabs, message):
    import json

    source = _rust_checkout(tmp_path / "checkout")
    docs_json = tmp_path / "docs.json"
    docs_json.write_text(json.dumps({"navigation": {"tabs": tabs}}))
    before = docs_json.read_text()
    generator_mod.ReferenceDocsGenerator(docs_root=str(tmp_path), source_root=str(source)).generate_package("rust")
    assert docs_json.read_text() == before
    assert "Navigation not changed" in (out := capsys.readouterr().out) and message in out
