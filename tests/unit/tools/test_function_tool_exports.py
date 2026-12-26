"""The function tools that the documentation names can be imported from ``praisonai_tools``."""

import gzip
import importlib.machinery
import json
import subprocess
import sys
import types
import zipfile

import pytest

import praisonai_tools
from praisonai_tools import tools as tools_pkg

DOCUMENTED = {
    "arxiv_tools": ["search_arxiv", "get_arxiv_paper", "get_papers_by_author", "get_papers_by_category"],
    "calculator_tools": [
        "evaluate", "solve_equation", "convert_units", "calculate_statistics", "calculate_financial",
    ],
    "csv_tools": ["write_csv", "merge_csv"],
    "duckdb_tools": ["execute_query", "load_csv", "export_csv"],
    "excel_tools": ["read_excel", "write_excel", "merge_excel"],
    "json_tools": ["write_json", "merge_json", "validate_json", "analyze_json", "transform_json"],
    "newspaper_tools": ["get_article", "get_news_sources", "get_articles_from_source", "get_trending_topics"],
    "pandas_tools": ["filter_data", "get_summary", "group_by", "pivot_table"],
    "wikipedia_tools": ["wiki_search", "wiki_summary", "wiki_page", "wiki_random", "wiki_language"],
    "xml_tools": [
        "read_xml", "write_xml", "transform_xml", "validate_xml", "xml_to_dict", "dict_to_xml", "xpath_query",
    ],
    "yaml_tools": [
        "read_yaml", "write_yaml", "merge_yaml", "validate_yaml", "analyze_yaml", "transform_yaml",
    ],
    "yfinance_tools": ["get_stock_info", "get_historical_data"],
}
# These names had an owner before, which must stay.
UNCHANGED = {
    "read_csv": "csv_tool",
    "read_json": "json_tool",
    "extract_article": "newspaper_tool",
    "get_stock_price": "yfinance_tool",
}
OPTIONAL = ("arxiv", "sympy", "pint", "newspaper", "pandas", "numpy", "wikipedia", "jsonschema")


class FakeFrame:
    """Just enough of pandas.DataFrame for write_csv."""

    written = []

    def __init__(self, data=None):
        self.data = data

    def to_csv(self, path, **options):
        FakeFrame.written.append((path, self.data, options["mode"], options["header"]))


@pytest.fixture
def optional_packages(monkeypatch):
    """Stand-ins, so that the modules load on a machine without the optional packages."""
    for name in OPTIONAL:
        module = types.ModuleType(name)
        module.__spec__ = importlib.machinery.ModuleSpec(name, None)
        module.DataFrame = FakeFrame
        module.set_lang = lambda language: None
        monkeypatch.setitem(sys.modules, name, module)
    for name in DOCUMENTED:
        monkeypatch.delitem(sys.modules, f"praisonai_tools.tools.{name}", raising=False)
        monkeypatch.delattr(tools_pkg, name, raising=False)
    FakeFrame.written = []
    yield
    # The next test must not get a module that holds the stand-ins.
    for name in DOCUMENTED:
        sys.modules.pop(f"praisonai_tools.tools.{name}", None)
        vars(tools_pkg).pop(name, None)


@pytest.mark.parametrize("module, name", [(m, n) for m, names in DOCUMENTED.items() for n in names])
def test_documented_function_is_exported(optional_packages, module, name):
    assert tools_pkg._TOOL_MANIFEST[name] == module
    # An agent shows the tool under this name, and calls it by it.
    assert getattr(praisonai_tools, name).__name__ == name
    assert name in praisonai_tools.__all__


def test_names_with_an_owner_keep_it():
    assert {name: tools_pkg._TOOL_MANIFEST[name] for name in UNCHANGED} == UNCHANGED


def test_classes_stay_exported():
    for name in (
        "ArxivTools", "CalculatorTools", "CSVTools", "DuckDBTools", "ExcelTools", "JSONTools",
        "NewspaperTools", "PandasTools", "WikipediaTools", "XMLTools", "YAMLTools", "YFinanceTools",
    ):
        assert name in tools_pkg._TOOL_MANIFEST


def test_import_loads_no_tool_module():
    code = (
        "import sys, praisonai_tools; "
        "print([m for m in sys.modules if m.startswith('praisonai_tools.tools.') and m.endswith('_tools')])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_write_csv_writes_a_list_of_rows(optional_packages, tmp_path):
    rows = [{"name": "Alice", "age": 25}]
    path = tmp_path / "people.csv"
    assert praisonai_tools.write_csv(str(path), rows) is True
    assert FakeFrame.written == [(str(path), rows, "w", True)]


def test_write_csv_still_takes_a_line_of_text(optional_packages, tmp_path):
    path = str(tmp_path / "people.csv")
    assert praisonai_tools.write_csv(path, "Alice, 25") is True
    assert FakeFrame.written == [(path, [{"col0": "Alice", "col1": "25"}], "w", True)]


def test_write_csv_appends_rows_without_a_second_header(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv"
    assert write_csv(str(path), [{"name": "Alice", "age": 25}], mode="a") is True
    # Another order of the keys, and a missing key, stay in the columns of the file.
    assert write_csv(str(path), [{"age": 30, "name": "Bob"}, {"name": "Cem"}], mode="a") is True
    assert path.read_text().splitlines()[:3] == ["name,age", "Alice,25", "Bob,30.0"]
    assert path.read_text().splitlines()[3] == "Cem,"
    # A column that the file does not have is refused, and the file stays as it is.
    before = path.read_text()
    assert write_csv(str(path), [{"name": "Dana", "city": "Rome"}], mode="a") is False
    assert path.read_text() == before


@pytest.mark.parametrize("start, expected", [
    ("", "name\nAlice\n"),
    ("\n", "name\nAlice\n"),
    ("name\nBob", "name\nBob\nAlice\n"),
    ("\nname\nBob\n", "\nname\nBob\nAlice\n"),
])
def test_write_csv_appends_to_empty_and_unfinished_files(tmp_path, start, expected):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv"
    path.write_text(start)
    assert write_csv(str(path), [{"name": "Alice"}], mode="a") is True
    assert path.read_text() == expected


def test_write_csv_takes_one_row_and_a_table_as_text(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv"
    assert write_csv(str(path), {"name": "Alice", "age": 25}) is True
    assert path.read_text() == "name,age\nAlice,25\n"
    assert write_csv(str(path), "name,age\nAlice,25\nBob,30") is True
    assert path.read_text() == "name,age\nAlice,25\nBob,30\n"


def test_write_csv_refuses_a_table_with_more_values_than_names(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv"
    assert write_csv(str(path), "name,age\nAlice,25,Rome") is False
    assert not path.exists()


def test_the_table_functions_take_the_rows_of_read_csv(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import filter_data, get_summary, group_by, pivot_table, read_csv

    path = tmp_path / "people.csv"
    path.write_text("city,age,code\nRome,20,007\nRome,30,010\nOslo,40,1\n")
    rows = read_csv(str(path))
    assert isinstance(rows, list)
    assert get_summary(rows)["shape"] == [3, 3]
    assert group_by(rows, "city", {"age": "mean"}) == [
        {"city": "Oslo", "age": 40}, {"city": "Rome", "age": 25}]
    assert pivot_table(rows, index="city", values="age") == [{"city": "Oslo", "age": 40}, {"city": "Rome", "age": 25}]
    assert [row["code"] for row in filter_data(rows, "age > 25")] == ["010", "1"]
    assert "list of rows" in get_summary("text")["error"]

    path.write_text("city,age\nRome,20\nRome\nRome,\nRome,30\n")
    assert group_by(read_csv(str(path)), "city", {"age": "mean"}) == [{"city": "Rome", "age": 25}]


def test_write_csv_leaves_an_unfinished_file_alone_when_it_refuses(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv"
    path.write_text("name\nBob")
    assert write_csv(str(path), [{"city": "Rome"}], mode="a") is False
    assert path.read_text() == "name\nBob"


@pytest.mark.parametrize("name", ["people.csv.gz", "people.csv.zip"])
@pytest.mark.parametrize("start", ["name,zip\nAlice,007\n", "name,zip\nAlice,007"])
def test_write_csv_appends_to_a_compressed_file(tmp_path, name, start):
    pandas = pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = str(tmp_path / name)
    if name.endswith(".gz"):
        with gzip.open(path, "wt") as file:
            file.write(start)
    else:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("people.csv", start)
    assert write_csv(path, [{"zip": "008", "name": "Bob"}], mode="a") is True
    rows = pandas.read_csv(path, dtype=str).to_dict("records")
    assert rows == [{"name": "Alice", "zip": "007"}, {"name": "Bob", "zip": "008"}]


def test_write_csv_keeps_a_row_of_one_space_in_a_compressed_file(tmp_path):
    pandas = pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = str(tmp_path / "one.csv.gz")
    assert write_csv(path, [{"name": "Alice"}]) is True
    for name in (" ", "Bob"):
        assert write_csv(path, [{"name": name}], mode="a") is True
    assert pandas.read_csv(path)["name"].tolist() == ["Alice", " ", "Bob"]


def test_write_csv_keeps_the_archive_when_the_encoding_does_not_fit(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import write_csv

    path = tmp_path / "people.csv.gz"
    assert write_csv(str(path), [{"name": "Alice"}], encoding="ascii") is True
    before = path.read_bytes()
    assert write_csv(str(path), [{"name": "Bob"}, {"name": "Zoë"}], encoding="ascii", mode="a") is False
    assert path.read_bytes() == before


@pytest.mark.parametrize("data", [[{"b": 2}], {"Sheet1": [{"b": 2}]}])
def test_write_excel_append_keeps_the_old_sheets(tmp_path, data):
    pandas = pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from praisonai_tools import write_excel

    path = str(tmp_path / "book.xlsx")
    assert write_excel(path, [{"a": 1}]) is True
    assert write_excel(path, data, mode="a") is True
    sheets = pandas.read_excel(path, sheet_name=None)
    assert [sheet.to_dict("records") for sheet in sheets.values()] == [[{"a": 1}], [{"b": 2}]]


@pytest.mark.parametrize("mode", ["w", "a"])
def test_write_excel_failure_keeps_the_old_file(tmp_path, mode):
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from praisonai_tools import write_excel

    path = tmp_path / "book.xlsx"
    assert write_excel(str(path), [{"a": 1}]) is True
    before = path.read_bytes()
    assert write_excel(str(path), [{"a": 1}, None], mode=mode) is False
    assert path.read_bytes() == before


def test_write_excel_refuses_a_csv_file(tmp_path):
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from praisonai_tools import write_excel

    path = tmp_path / "report.csv"
    path.write_text("a\n1\n")
    assert write_excel(str(path), [{"a": 2}]) is False
    assert path.read_text() == "a\n1\n"


@pytest.mark.parametrize("bad", [None, "{"])
def test_merge_json_stops_at_an_unreadable_file(tmp_path, bad):
    from praisonai_tools.tools.json_tools import merge_json

    good, other, output = (tmp_path / name for name in ("good.json", "other.json", "output.json"))
    good.write_text('{"error": "a normal key"}')
    output.write_text("old")
    if bad is not None:
        other.write_text(bad)
    for files in ([good, other], [other, good]):
        assert merge_json([str(file) for file in files], str(output)) is False
        assert output.read_text() == "old"
    other.write_text('{"b": 2}')
    assert merge_json([str(good), str(other)], str(output)) is True
    assert json.loads(output.read_text()) == {"error": "a normal key", "b": 2}


def test_merge_yaml_stops_at_an_unreadable_file(tmp_path):
    pytest.importorskip("yaml")
    pytest.importorskip("jsonschema")
    from praisonai_tools.tools.yaml_tools import merge_yaml

    good, other, output = (tmp_path / name for name in ("good.yaml", "other.yaml", "output.yaml"))
    good.write_text("a: 1")
    output.write_text("old")
    assert merge_yaml([str(good), str(other)], str(output)) is None
    assert output.read_text() == "old"
    other.write_text("")  # an empty file is no failure
    assert merge_yaml([str(good), str(other)], str(output)) == {"a": 1}


def test_execute_query_names_the_columns_without_pandas():
    pytest.importorskip("duckdb")
    from praisonai_tools.tools.duckdb_tools import DuckDBTools

    rows = DuckDBTools().execute_query("SELECT 1 AS n, 'xy' AS word", return_df=False)
    assert rows == [{"n": 1, "word": "xy"}]
    rows = DuckDBTools().execute_query("SELECT 1 AS id, 2 AS id, 3 AS id_1", return_df=False)
    assert rows == [{"id": 1, "id_2": 2, "id_1": 3}]


@pytest.fixture
def yahoo(monkeypatch):
    """A stand-in for yfinance that counts prices and records the arguments of history()."""
    calls = []

    class Ticker:
        made = 0

        def __init__(self, symbol):
            Ticker.made += 1
            self.info = {"regularMarketPrice": Ticker.made}

        def history(self, **arguments):
            calls.append(arguments)
            raise ValueError("no network in this test")

    module = types.ModuleType("yfinance")
    module.__spec__ = importlib.machinery.ModuleSpec("yfinance", None)
    module.Ticker = Ticker
    monkeypatch.setitem(sys.modules, "yfinance", module)
    return calls


def test_a_second_call_asks_yahoo_for_a_new_price(yahoo):
    from praisonai_tools.tools.yfinance_tools import YFinanceTools

    finance = YFinanceTools()
    first, second = (finance.get_stock_price("AAPL")["price"] for _ in range(2))
    assert (first, second) == (1, 2)


@pytest.mark.parametrize("given, period", [
    ({}, "1y"),
    ({"period": "5d"}, "5d"),
    ({"start": "2026-01-01"}, None),
    ({"start": "2026-01-01", "end": "2026-02-01"}, None),
    ({"period": "1y", "start": "2026-01-01", "end": "2026-02-01"}, None),
])
def test_history_never_sends_period_start_and_end_together(yahoo, given, period):
    from praisonai_tools.tools.yfinance_tools import YFinanceTools

    YFinanceTools().get_historical_data("AAPL", **given)
    assert yahoo[-1]["period"] == period
