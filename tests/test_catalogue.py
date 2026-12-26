"""Tests for the tool discovery / catalogue contract."""


def test_list_tools_importable_from_top_level():
    from praisonai_tools import list_tools, ToolCatalogueEntry, get_tool_names

    assert callable(list_tools)
    assert callable(get_tool_names)
    assert ToolCatalogueEntry is not None


def test_list_tools_returns_entries():
    from praisonai_tools import list_tools
    from praisonai_tools.catalogue import ToolCatalogueEntry

    entries = list_tools()
    assert isinstance(entries, list)
    assert len(entries) > 100  # ships a large catalogue
    assert all(isinstance(e, ToolCatalogueEntry) for e in entries)


def test_entries_only_expose_tool_classes():
    from praisonai_tools import list_tools

    for entry in list_tools():
        assert entry.name.endswith("Tool"), entry.name


def test_entries_are_sorted_and_unique():
    from praisonai_tools import list_tools

    names = [e.name for e in list_tools()]
    assert names == sorted(names)
    assert len(names) == len(set(names))


def test_catalogue_derived_from_tool_map_source_of_truth():
    from praisonai_tools import list_tools
    from praisonai_tools.tools import _TOOL_MAP

    expected = {name for name in _TOOL_MAP if name.endswith("Tool")}
    actual = {e.name for e in list_tools()}
    # Every class in the map must be catalogued (third-party EPs may add more).
    assert expected <= actual


def test_previously_missing_optional_tool_is_now_discoverable():
    # QdrantTool was a valid tool absent from the wrapper's hand-maintained
    # allowlist; it must now be discoverable via the catalogue.
    from praisonai_tools import get_tool_names

    names = get_tool_names()
    assert "QdrantTool" in names


def test_extras_are_populated_for_optional_tools():
    from praisonai_tools import list_tools

    by_name = {e.name for e in list_tools()}
    entries = {e.name: e for e in list_tools()}

    assert "SwarmScoreTool" in by_name
    assert "swarmscore" in entries["SwarmScoreTool"].extras


def test_entries_have_summary_and_module():
    from praisonai_tools import list_tools

    for entry in list_tools():
        assert entry.module
        assert entry.summary


def test_list_tools_does_not_require_optional_deps():
    # Building the catalogue must not import any tool module / optional dep.
    from praisonai_tools import list_tools

    entries = list_tools()
    assert entries  # smoke: no ImportError raised


def test_env_vars_are_listed_in_source_order():
    from praisonai_tools import list_tools

    entries = {e.name: e for e in list_tools()}
    assert entries["JiraTool"].env_vars == ("JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")
    # The port read is nested in ``int(...)`` but still keeps its place.
    assert entries["PostgresTool"].env_vars == (
        "DATABASE_URL", "POSTGRES_HOST", "POSTGRES_PORT",
        "POSTGRES_DATABASE", "POSTGRES_USER", "POSTGRES_PASSWORD",
    )
    # Defined in a nested package, outside the flat ``*_tool.py`` files.
    assert entries["N8nWorkflowTool"].env_vars == ("N8N_URL", "N8N_API_KEY")


def test_env_vars_are_empty_for_a_tool_that_reads_none():
    from praisonai_tools import list_tools

    entries = {e.name: e for e in list_tools()}
    assert entries["CalculatorTool"].env_vars == ()


def test_entry_still_accepts_four_positional_arguments():
    from praisonai_tools import ToolCatalogueEntry

    entry = ToolCatalogueEntry("XTool", "x_tool", ("x",), "An x tool.")
    assert (entry.name, entry.module, entry.extras, entry.summary) == (
        "XTool", "x_tool", ("x",), "An x tool.",
    )
    assert entry.env_vars == ()


def test_scan_collects_only_literal_env_reads(tmp_path):
    from praisonai_tools.catalogue import _scan_module

    path = tmp_path / "sample_tool.py"
    path.write_text(
        'import os\n'
        'raise RuntimeError("the scan must not import this module")\n'
        'os.getenv("OUTSIDE")\n'
        'class SampleTool:\n'
        '    description = "A sample."\n'
        '    def run(self, prefix, config):\n'
        '        port = int(os.getenv("NESTED", "1"))\n'
        '        a = os.environ.get("GET")\n'
        '        b = os.environ["ITEM"]\n'
        '        c = os.getenv("GET")\n'
        '        d = os.getenv(f"{prefix}_KEY") or os.environ[prefix + "_KEY"]\n'
        '        e = config.get("NOT_ENV")\n'
        '        os.environ["ASSIGNED"] = "x"\n'
        '        del os.environ["DELETED"]\n',
        encoding="utf-8",
    )
    assert _scan_module(str(path)) == [("SampleTool", "A sample.", ("NESTED", "GET", "ITEM"))]


def test_cli_list_shows_env_vars_only_with_the_option(monkeypatch, capsys):
    import sys

    from praisonai_tools.cli import main

    monkeypatch.setenv("JIRA_API_TOKEN", "secret-value")

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["praisonai-tools", "list", *args])
        assert main() == 0
        return capsys.readouterr().out

    assert "[env:" not in run()

    out = run("--env")
    lines = {line.split()[0]: line for line in out.splitlines() if line.strip()}
    assert lines["JiraTool"].endswith("  [env: JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN]")
    assert "[env:" not in lines["CalculatorTool"]
    assert "secret-value" not in out
