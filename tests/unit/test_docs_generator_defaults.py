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
    gen.generate_package("praisonaiagents", dry_run=True)
    out = capsys.readouterr().out
    assert "Source not found" in out and "--source-root" in out


def test_no_maintainer_paths_in_defaults():
    import praisonai_tools.cli as cli
    from praisonai_tools.docs_generator import __main__ as dg_main, generate_rust_docs

    for mod in (cli, dg_main, generate_rust_docs, generator_mod):
        assert "/Users/praison" not in inspect.getsource(mod)
