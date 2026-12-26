"""The function tools give right results, and an error never costs the user a file."""

import importlib
import importlib.machinery
import json
import sys
import threading
import types
from types import SimpleNamespace

import pytest


def load(monkeypatch, name, **stand_ins):
    """Import a tool module afresh, with stand-ins for the optional packages given."""
    for package, module in stand_ins.items():
        module.__spec__ = importlib.machinery.ModuleSpec(package, None)
        monkeypatch.setitem(sys.modules, package, module)
    package = importlib.import_module("praisonai_tools.tools")
    # Both lines make the end of the test bring back what was there, or remove the new module.
    monkeypatch.setitem(vars(package), name, None)
    monkeypatch.setitem(sys.modules, f"{package.__name__}.{name}", None)
    del sys.modules[f"{package.__name__}.{name}"]
    return importlib.import_module(f"{package.__name__}.{name}")


# JSON -----------------------------------------------------------------------------------

def test_write_json_keeps_the_old_file_when_the_data_is_not_json(tmp_path):
    from praisonai_tools.tools.json_tools import write_json

    path = tmp_path / "output.json"
    path.write_text('{"old": 1}')
    assert write_json({"a": 1, "b": {1, 2}}, str(path)) is False
    assert path.read_text() == '{"old": 1}'
    assert write_json({"a": "é"}, str(path)) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": "é"}


@pytest.mark.parametrize("second", [None, "{broken"])
def test_merge_json_writes_nothing_when_a_file_cannot_be_read(tmp_path, second):
    from praisonai_tools.tools.json_tools import merge_json

    base, other, out = (tmp_path / name for name in ("base.json", "other.json", "out.json"))
    base.write_text('{"a": 1}')
    if second is not None:
        other.write_text(second)
    assert merge_json([str(base), str(other)], str(out)) is False
    assert not out.exists()


def test_transform_json_leaves_the_data_of_the_caller_alone():
    from praisonai_tools.tools.json_tools import transform_json

    data = {"user": {"name": "Alice"}}
    changed = transform_json(data, [{"operation": "set", "path": "user.name", "value": "Bob"}])
    assert changed == {"user": {"name": "Bob"}}
    assert data == {"user": {"name": "Alice"}}


def test_analyze_and_transform_do_not_work_on_an_error_text(tmp_path):
    from praisonai_tools.tools.json_tools import analyze_json, transform_json

    missing = str(tmp_path / "missing.json")
    assert "structure" not in analyze_json(missing)
    assert set(transform_json(missing, [{"operation": "set", "path": "added", "value": 1}])) == {"error"}


# Calculator -----------------------------------------------------------------------------

def test_calculator_reads_a_caret_as_a_power():
    pytest.importorskip("sympy")
    pytest.importorskip("pint")
    from praisonai_tools.tools.calculator_tools import evaluate

    assert evaluate("x^2 + y", variables={"x": 3, "y": 4})["result"] == 13
    assert evaluate("2**3 + 4")["result"] == 12


def test_calculator_finds_the_three_solutions_of_a_cubic():
    pytest.importorskip("sympy")
    pytest.importorskip("pint")
    from praisonai_tools.tools.calculator_tools import solve_equation

    solutions = solve_equation("x**3 - 3*x + 1 = 0")["solutions"]
    assert sorted(round(value, 3) for value in solutions) == [-1.879, 0.347, 1.532]
    # Tiny parts are not rounded away: two solutions are complex here, and one is very small.
    assert len(solve_equation("x**3 - 3*x + 2 + 1/10**40 = 0")["solutions"]) == 1
    assert 3e-21 < min(solve_equation("x**3 - 3*x + 1/10**20 = 0")["solutions"], key=abs) < 4e-21
    assert len(solve_equation("x**3 - 3.0*x + 1 = 0")["solutions"]) == 3
    assert "error" in solve_equation("(x**2 + 1/10**40)/(x + 1) = 0")


@pytest.mark.parametrize("value, source, target, expected", [
    (32, "fahrenheit", "celsius", 0),
    (100, "celsius", "fahrenheit", 212),
    (5, "kilometer", "meter", 5000),
])
def test_calculator_converts_units(value, source, target, expected):
    pytest.importorskip("sympy")
    pytest.importorskip("pint")
    from praisonai_tools.tools.calculator_tools import convert_units

    assert convert_units(value, source, target)["result"] == pytest.approx(expected, abs=1e-6)


# Wikipedia ------------------------------------------------------------------------------

class PageError(Exception):
    pass


class Page:
    title, url, summary, images, links = "Cat", "https://example.org/Cat", "A cat.", [], ["Dog"]
    content = (
        "Intro text.\n\n\n== History ==\nIf a == b, then c.\n\n\n=== Early ===\nEarly text.\n\n\n"
        "==== Deep ====\nDeep text."
    )

    def __getattr__(self, name):  # as the package does for a page without references
        raise KeyError("extlinks")


@pytest.fixture
def wikipedia(monkeypatch):
    calls = []

    def page(title, auto_suggest=True, **options):
        calls.append((title, auto_suggest))
        if title == "Catt" and not auto_suggest:
            raise PageError(title)
        return Page()

    module = types.ModuleType("wikipedia")
    module.exceptions = SimpleNamespace(PageError=PageError, DisambiguationError=type("D", (Exception,), {}))
    module.set_lang = lambda language: None
    module.page = page
    module.random = lambda pages: "One title" if pages == 1 else ["One", "Two"]
    return SimpleNamespace(tools=load(monkeypatch, "wikipedia_tools", wikipedia=module), calls=calls)


def test_wiki_page_takes_the_exact_title_before_a_suggestion(wikipedia):
    assert wikipedia.tools.wiki_page("Cat")["title"] == "Cat"
    assert wikipedia.calls == [("Cat", False)]
    wikipedia.tools.wiki_page("Catt")
    assert wikipedia.calls[1:] == [("Catt", False), ("Catt", True)]
    assert "error" in wikipedia.tools.wiki_page("Catt", auto_suggest=False)


def test_wiki_page_without_references_and_with_nested_sections(wikipedia):
    page = wikipedia.tools.wiki_page("Cat")
    assert page["references"] == [] and page["links"] == ["Dog"]
    assert page["sections"] == [
        {"title": "Introduction", "level": 0, "content": "Intro text."},
        {"title": "History", "level": 1, "content": "If a == b, then c."},
        {"title": "Early", "level": 2, "content": "Early text."},
        {"title": "Deep", "level": 3, "content": "Deep text."},
    ]


def test_wiki_sections_of_a_long_line_without_a_heading(wikipedia):
    line = "== " + " " * 100_000 + "x"
    page = SimpleNamespace(content=f"{line}\n== A == \ntext\n====\n=== B ===")
    assert wikipedia.tools.WikipediaTools.get_sections(None, page) == [
        {"title": "Introduction", "level": 0, "content": line},
        {"title": "A", "level": 1, "content": "text\n===="},
        {"title": "B", "level": 2, "content": ""},
    ]


def test_wiki_random_always_returns_a_list(wikipedia):
    assert wikipedia.tools.wiki_random() == ["One title"]
    assert wikipedia.tools.wiki_random(2) == ["One", "Two"]


# arXiv and Qdrant: current clients ------------------------------------------------------

def test_arxiv_tools_use_the_client_and_keep_old_numbers(monkeypatch):
    day = SimpleNamespace(date=lambda: "2002-01-16", isoformat=lambda: "2002-01-16")
    paper = SimpleNamespace(
        entry_id="http://arxiv.org/abs/quant-ph/0201082v1", title="T", authors=[], summary="S", categories=[], primary_category="quant-ph",
        updated=day, published=day,
        pdf_url="https://arxiv.org/pdf/quant-ph/0201082v1",
    )
    module = types.ModuleType("arxiv")
    # As in arxiv 4: a Search has no method results.
    module.Search = lambda **options: SimpleNamespace(**options)
    module.Client = lambda **options: SimpleNamespace(results=lambda search: iter([paper]))
    module.SortCriterion = SimpleNamespace(Relevance=1, LastUpdatedDate=2, SubmittedDate=3)
    module.SortOrder = SimpleNamespace(Ascending=1, Descending=2)
    tools = load(monkeypatch, "arxiv_tools", arxiv=module)

    found = tools.get_arxiv_paper("quant-ph/0201082", include_fields=["title", "pdf_url"])
    assert found["arxiv_id"] == "quant-ph/0201082v1"
    assert found["pdf_url"] == paper.pdf_url and "abstract_url" not in found

    from praisonai_tools.tools.arxiv_tool import ArxivTool
    assert ArxivTool().search("quantum")[0]["title"] == "T"
    assert ArxivTool().get_paper("quant-ph/0201082")["title"] == "T"


@pytest.mark.parametrize("method", ["query_points", "search"])
def test_qdrant_search_works_with_new_and_old_clients(monkeypatch, method):
    from praisonai_tools.tools.qdrant_tool import QdrantTool

    sent = {}
    hits = [SimpleNamespace(id=1, score=0.9, payload={"a": 1})]

    def answer(**options):
        sent.update(options)
        return SimpleNamespace(points=hits) if method == "query_points" else hits

    models = types.ModuleType("qdrant_client.models")
    models.Filter = dict
    package = types.ModuleType("qdrant_client")
    package.models = models
    monkeypatch.setitem(sys.modules, "qdrant_client", package)
    monkeypatch.setitem(sys.modules, "qdrant_client.models", models)
    tool = QdrantTool()
    monkeypatch.setattr(QdrantTool, "client", SimpleNamespace(**{method: answer}), raising=False)
    assert tool.search("docs", [0.1, 0.2], limit=3) == [{"id": "1", "score": 0.9, "payload": {"a": 1}}]
    vector = "query" if method == "query_points" else "query_vector"
    assert sent == {"collection_name": "docs", vector: [0.1, 0.2], "limit": 3}


# Excel ----------------------------------------------------------------------------------

@pytest.fixture
def excel():
    pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")
    from praisonai_tools.tools import excel_tools

    return excel_tools


def test_write_excel_appends_a_sheet_and_keeps_the_old_ones(excel, tmp_path):
    path = str(tmp_path / "book.xlsx")
    assert excel.write_excel(path, [{"name": "Alice"}], sheet_name="People") is True
    assert excel.write_excel(path, {"Cities": [{"city": "Rome"}]}, mode="a") is True
    assert excel.write_excel(path, [{"name": "Bob"}], sheet_name="More", mode="a") is True
    assert excel.read_excel(path, sheet_name=None) == {
        "People": [{"name": "Alice"}], "Cities": [{"city": "Rome"}], "More": [{"name": "Bob"}],
    }


@pytest.mark.parametrize("mode", ["w", "a"])
def test_write_excel_keeps_the_old_file_after_an_error(excel, tmp_path, mode):
    path = tmp_path / "book.xlsx"
    assert excel.write_excel(str(path), [{"name": "Alice"}]) is True
    before = path.read_bytes()
    assert excel.write_excel(str(path), [{"name": "Bob"}], sheet_name="Q1/Q2", mode=mode) is False
    assert path.read_bytes() == before


# DuckDB ---------------------------------------------------------------------------------

@pytest.fixture
def database():
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    from praisonai_tools.tools.duckdb_tools import DuckDBTools

    return DuckDBTools()


def test_duckdb_returns_plain_rows(database):
    assert database.execute_query("SELECT 1 AS n, 'ab' AS t", return_df=False) == [{"n": 1, "t": "ab"}]
    assert database.execute_query("SELECT ? AS n", params=(1,)) == [{"n": 1}]


def test_duckdb_keeps_the_old_table_when_a_load_fails(database, tmp_path):
    path = tmp_path / "people.csv"
    path.write_text("id,name\n1,Alice\n")
    schema = {"id": "INTEGER PRIMARY KEY", "name": "VARCHAR NOT NULL"}
    assert database.load_csv("people", str(path), schema=schema) is True
    assert database.load_csv("people", str(tmp_path / "missing.csv")) is False
    assert database.load_csv("people", str(path), schema={"id": "INTEGER; DROP TABLE people"}) is False
    assert database.execute_query("SELECT * FROM people") == [{"id": 1, "name": "Alice"}]


def test_duckdb_loads_in_a_transaction_of_the_caller(database, tmp_path):
    path = tmp_path / "people.csv"
    path.write_text("id\n1\n")
    connection = database._get_connection()
    connection.begin()
    assert database.load_csv("people", str(path)) is True
    assert database.execute_query("SELECT * FROM people") == [{"id": 1}]
    connection.rollback()  # still the caller's to undo
    assert "error" in database.execute_query("SELECT * FROM people")
    assert database.load_csv("people", str(path)) is True
    connection.begin()
    assert database.load_csv("people", str(path), schema={"id": "no type!"}) is False
    connection.commit()
    assert database.execute_query("SELECT * FROM people") == [{"id": 1}]


def test_duckdb_gives_each_thread_its_own_rows(database):
    wrong = []

    def ask(number):
        for _ in range(30):
            if database.execute_query(f"SELECT {number} AS n") != [{"n": number}]:
                wrong.append(number)

    threads = [threading.Thread(target=ask, args=(number,)) for number in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert wrong == []


# pandas ---------------------------------------------------------------------------------

def test_pandas_tools_take_the_rows_that_an_agent_has(tmp_path):
    pd = pytest.importorskip("pandas")
    from praisonai_tools.tools.pandas_tools import filter_data, get_summary, group_by, pivot_table

    rows = [{"city": "Rome", "sales": "3"}, {"city": "Oslo", "sales": "5"}, {"city": "Rome", "sales": "4"}]
    path = tmp_path / "sales.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    for data in (rows, json.dumps(rows), str(path)):
        assert filter_data(data, "sales > 3") == [{"city": "Oslo", "sales": 5}, {"city": "Rome", "sales": 4}]
        assert group_by(data, "city", {"sales": "sum"}) == [{"city": "Oslo", "sales": 5}, {"city": "Rome", "sales": 7}]
        assert pivot_table(data, "city", values="sales", aggfunc="sum")[1] == {"city": "Rome", "sales": 7}
        assert "error" not in get_summary(data)
    # A program that gives a DataFrame still gets one.
    assert isinstance(filter_data(pd.DataFrame({"a": [1, 2]}), "a > 1"), pd.DataFrame)
    assert "error" in filter_data("no such file", "a > 1")


def test_codes_with_leading_zeros_stay_text_in_every_input(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools import read_csv
    from praisonai_tools.tools.pandas_tools import filter_data

    path = tmp_path / "codes.csv"
    path.write_text("code,amount,share,empty\n007,5,0.5,\n010,6,0.25,\n,7,1,\n")
    expected = [{"code": "007", "amount": 5, "share": 0.5, "empty": None}]
    assert filter_data(str(path), "code == '007'") == expected
    assert [(row["code"], row["amount"]) for row in filter_data(read_csv(str(path)), "code == '007'")] == [("007", 5)]
    assert len(filter_data(str(path), "amount > 5")) == 2


def test_pandas_tools_lose_no_value_on_the_way(tmp_path):
    pytest.importorskip("pandas")
    from praisonai_tools.tools.pandas_tools import filter_data, group_by

    assert filter_data([{"v": 1e-12}, {"v": 1.23456789012345}], "v > 0") == [{"v": 1e-12}, {"v": 1.23456789012345}]
    assert group_by([{"sales_sum": "A", "sales": 2}], "sales_sum", {"sales": ["sum"]}) == [
        {"sales_sum": "A", "sales_sum_1": 2}]
    path = tmp_path / "countries.csv"
    path.write_text("country,amount,day\nNA,5,2020-01-01\nDE,NA,\n,7,2020-01-02\n")
    assert filter_data(str(path), "country == 'NA'") == [{"country": "NA", "amount": 5, "day": "2020-01-01"}]
    assert filter_data(str(path), "amount > 5") == [{"country": None, "amount": 7, "day": "2020-01-02"}]


def test_codes_in_an_excel_file_stay_text(excel, tmp_path):
    from praisonai_tools.tools.pandas_tools import filter_data

    path = str(tmp_path / "codes.xlsx")
    assert excel.write_excel(path, [{"code": "007", "n": 1}, {"code": "010", "n": 2}]) is True
    assert filter_data(path, "n > 1") == [{"code": "010", "n": 2}]


# XML and YAML ---------------------------------------------------------------------------

@pytest.fixture
def xml():
    pytest.importorskip("lxml")
    from praisonai_tools.tools import xml_tools

    return xml_tools


def test_write_xml_takes_comments_text_and_other_encodings(xml, tmp_path):
    source, out = tmp_path / "in.xml", tmp_path / "out.xml"
    source.write_text("<config><!-- note --><port>80</port></config>")
    assert xml.write_xml(xml.read_xml(str(source)), str(out), pretty=True) is True
    assert xml.xml_to_dict(xml.read_xml(str(out))) == xml.xml_to_dict("<config><port>80</port></config>")
    assert xml.write_xml("<a>é</a>", str(out), encoding="iso-8859-1", pretty=True) is True
    assert xml.read_xml(str(out)).text.strip() == "é"


def test_xpath_query_reads_files_and_returns_texts(xml, tmp_path):
    path = tmp_path / "in.xml"
    path.write_text('<list><item id="a">one</item> tail <item id="b">two</item></list>')
    for root in (str(path), path.read_text(), xml.read_xml(str(path))):
        assert [item.text for item in xml.xpath_query(root, "//item")] == ["one", "two"]
        assert xml.xpath_query(root, "//item/@id") == ["a", "b"]
        assert xml.xpath_query(root, "count(//item)") == [2.0]
    assert xml.xpath_query('<?xml version="1.0" encoding="utf-8"?><a><b/></a>', "//b")[0].tag == "b"


def test_xpath_query_finds_comments_in_text_as_in_files(xml, tmp_path):
    text = '<?xml version="1.0" encoding="utf-8"?><a><item id="1"><!-- note --></item><item id="2"/><?go now?></a>'
    path = tmp_path / "a.xml"
    path.write_text(text)
    for root in (text, "\n " + text, str(path)):
        assert [item.get("id") for item in xml.xpath_query(root, "//item[comment()]")] == ["1"]
        assert xml.xpath_query(root, "//comment()") == ["<!-- note -->"]
        assert xml.xpath_query(root, "//processing-instruction()") == ["<?go now?>"]
    text = '<?xml-stylesheet href="a.xsl"?><a/>'
    assert xml.xpath_query(text, "//processing-instruction()") == ['<?xml-stylesheet href="a.xsl"?>']


def test_write_xml_keeps_what_stands_before_the_root(xml, tmp_path):
    path = tmp_path / "out.xml"
    for pretty in (True, False):
        assert xml.write_xml('<?xml-stylesheet href="a.xsl"?><!-- note --><a><b/></a>', str(path), pretty=pretty) is True
        text = path.read_text()
        assert text.startswith('<?xml version="1.0" encoding="utf-8"?>\n<?xml-stylesheet href="a.xsl"?>')
        assert "<!-- note -->" in text and "<b" in text
    for pretty in (True, False):
        text = '<a xmlns:t="urn:t" type="t:W" label="x&#9;y&#10;&#13;&quot;"><b>1&#13;2</b></a>'
        assert xml.write_xml(text, str(path), pretty=pretty) is True
        assert 'xmlns:t="urn:t"' in path.read_text()
        assert xml.read_xml(str(path)).get("label") == 'x\ty\n\r"'
        assert xml.read_xml(str(path)).find("b").text == "1\r2"
    assert xml.write_xml("<a><b>Hello <![CDATA[world]]>!</b></a>", str(path)) is True
    assert xml.read_xml(str(path)).find("b").text == "Hello world!"


def test_transform_xml_keeps_the_old_file_after_an_error(xml, tmp_path):
    for name, text in {"in.xml": "<a/>", "out.txt": "old", "t.xsl": """<xsl:stylesheet version="1.0"
        xmlns:xsl="http://www.w3.org/1999/XSL/Transform"><xsl:output method="text" encoding="none"/>
        <xsl:template match="/">x</xsl:template></xsl:stylesheet>"""}.items():
        (tmp_path / name).write_text(text)
    assert xml.transform_xml(*(str(tmp_path / name) for name in ("in.xml", "t.xsl", "out.txt"))) is False
    assert (tmp_path / "out.txt").read_text() == "old"


def test_xpath_query_resolves_entities_of_the_document(xml, tmp_path):
    text = '<!DOCTYPE a [<!ENTITY x "own">]><a><b>&x;</b></a>'
    path = tmp_path / "a.xml"
    path.write_text(text)
    for root in (text, str(path)):
        assert [item.text for item in xml.xpath_query(root, "//b")] == ["own"]


def test_xpath_query_does_not_read_other_files(xml, tmp_path):
    (tmp_path / "other.txt").write_text("private")
    path = tmp_path / "in.xml"
    path.write_text(f'<!DOCTYPE a [<!ENTITY x SYSTEM "file://{tmp_path}/other.txt">]><a>&x;</a>')
    for root in (str(path), path.read_text()):
        assert "private" not in str(xml.xpath_query(root, "string(/a)"))


def test_write_xml_keeps_the_old_file_and_the_comments(xml, tmp_path):
    path = tmp_path / "out.xml"
    assert xml.write_xml("<a><!-- note --></a>", str(path), pretty=False) is True
    before = path.read_bytes()
    assert b"<!-- note -->" in before
    assert xml.write_xml("<a>\u00e9</a>", str(path), encoding="ascii") is False
    assert path.read_bytes() == before


def test_merge_yaml_names_the_file_that_does_not_fit(tmp_path, caplog):
    pytest.importorskip("jsonschema")
    from praisonai_tools.tools.yaml_tools import merge_yaml

    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text("a: 1\n")
    second.write_text("- 1\n")
    assert merge_yaml([str(first), str(second)]) is None
    assert "b.yaml" in caplog.text and "list" in caplog.text
    first.write_text("{}")
    assert merge_yaml([str(second), str(first)]) == [1]  # an empty file has nothing to add
    first.write_text("false")
    assert merge_yaml([str(second), str(first)]) is None


# News -----------------------------------------------------------------------------------

@pytest.mark.parametrize("html, urls, expected", [
    ("<html></html>", [], []), ("", [], None), ("", ["https://example.org/a"], [{"title": "A"}]),
])
def test_news_source_reports_a_page_that_did_not_load(monkeypatch, html, urls, expected):
    seen = []

    class Source:
        articles = []

        def __init__(self, url, config=None):
            seen.append(config)
            self.html = html

        def build(self):
            pass

        def article_urls(self):
            return urls

    module = types.ModuleType("newspaper")
    module.Config = SimpleNamespace
    module.Source = Source
    tools = load(monkeypatch, "newspaper_tools", newspaper=module)
    monkeypatch.setattr(tools.NewspaperTools, "get_article", lambda self, url, language: {"title": "A"})
    result = tools.get_articles_from_source("https://example.org")
    assert result == expected if expected is not None else "could not be loaded" in result["error"]
    assert seen[0].memoize_articles is False


def test_x_search_and_get_user_are_signed_with_the_four_keys():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from praisonai_tools import XTool

    x = XTool()
    x._client = Mock()
    x._client.search_recent_tweets.return_value = SimpleNamespace(data=[])
    x.search("agents")
    x.get_user("someone")
    assert x._client.search_recent_tweets.call_args.kwargs["user_auth"] is True
    assert x._client.get_user.call_args.kwargs["user_auth"] is True
