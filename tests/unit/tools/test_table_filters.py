"""DataFrame filters and CSV queries accept what they document and refuse the rest."""

import asyncio
import sys
from unittest.mock import MagicMock

import pytest

from praisonai_tools import CSVTool, PandasTool
from praisonai_tools.tools import _expression

# --- DataFrame filters ---

@pytest.fixture
def people(tmp_path):
    path = tmp_path / "people.csv"
    path.write_text("age,name,home town,class,score,day\n25,Ann,Rome,a,1.5,2020-01-01\n30,Bob,Oslo,b,,2021-06-05\n"
                    "35,Cy,New York,a,3.5,2022-02-02\n")
    return str(path)


@pytest.mark.parametrize("expr", [
    "age > 30 and score > 3", "age > 25 & age < 35", "(age == 25) | (age == 35)", "not age > 30", "~(age > 30)",
    "age in [25, 30]", "age not in [25]", "name == ['Ann', 'Bob']", "25 < age <= 35", "age % 2 == 0", "age ** 2 > 800",
    "age * 2 + 1 > 60", "age > 10**1", "`home town` == 'New York'", "`class` == 'a'", "`age` > 25 and age < 35",
    "name != '`home town`'", "name.str.startswith('A')", "name.str.contains('b', case=False, na=False)",
    "name.str.lower() == 'ann'", "name.str.len() * 2 > 4", "name.str[0] == 'A'", "name.str[-2:] == 'nn'",
    "age.astype('str').str.startswith('3')", "score.isnull()", "score.notna()", "age.isin([25, 35])",
    "age.between(25, 30)", "age > age.mean()", "sqrt(age) > 5", "index > 0", "age > -1", 'name == "Bob"',
    "name == 'Ann' & 'a' == `class`", "(score.notna() & (age > 25)) == False", "name == 'a&b' | age == 25", "day > '2020-12-31'",
    "name.str.split('n').str[0] == 'A'", "name.str.replace('n', 'm').str.replace('A', 'a') == 'amm'",
    "name.str.count('n') * 10 > 15", "(name == 'Ann') * 1 == 1", "name + `class` == 'Anna'",
])
def test_pandas_filters_give_the_rows_of_pandas(people, expr):
    pd = pytest.importorskip("pandas")
    if "[-2:]" in expr:
        pytest.importorskip("pandas", "3.1", reason="older pandas cannot read a negative slice in a query")
    df = pd.read_csv(people)
    expected = df.query(expr)
    pd.testing.assert_frame_equal(_expression.filter_rows(df, expr), expected)
    names = [row["name"] for row in PandasTool().run(action="query", file_path=people, expr=expr)]
    assert names == list(expected["name"])


@pytest.mark.parametrize("expr", [
    "@pd", "age > @json.loads('1')", "age.to_csv('{out}') == age", "age.values.tofile('{out}')", "age.__class__ == 1",
    "age.pipe('x')", "age.apply('to_csv')", "age.mean()()", "age['@pd'] == 1", "age[name] == 1", "open('{out}', 'w')",
    "name == '`' or @pd.to_csv == age or name == '`'", "(lambda: 1)()", "[a for a in age]", "f'{{age}}' == name",
    "missing == 1", "`missing` == 1", "age > 9**9**9", "age ** (9**9**9) > 1", "'a' * 1000000000 == name",
    "name * 1000000000 == 'a'", "name * (name.str.len() * 1000000000) == 'a'",
    "'a' * age == name", "age.astype('str') * 1000000000 == 'a'", "name.cumsum() == 'Ann'", "name.sum() + name == 'a'",
    "name.str.replace('', 'xxxxxxxxxxxxxxxxxxxx').str.replace('', 'xxxxxxxxxxxxxxxxxxxx').str.replace('x', 'xxx') == 'a'",
    "name.str.replace('A', name.max()) == 'a'", "age" + " + 1" * 1001 + " > 0", "name % 5 == 'a'", "name.str.repeat(1000000000) == 'a'", "age.astype('S1000000000')",
    "print(age)", "",
])
def test_pandas_filters_refuse_other_python(people, tmp_path, expr):
    pd = pytest.importorskip("pandas")
    from praisonai_tools.tools.pandas_tools import filter_data

    expr = expr.format(out=tmp_path / "out")
    assert "error" in PandasTool().run(action="query", file_path=people, expr=expr)[0]
    assert set(filter_data(pd.read_csv(people), expr)) == {"error"}
    assert [path.name for path in tmp_path.iterdir()] == ["people.csv"]


def test_filters_on_dates_and_on_a_named_index(people):
    pd = pytest.importorskip("pandas")
    df = pd.read_csv(people, parse_dates=["day"], index_col="home town")
    for expr in ("day > '2020-12-31'", "day.dt.year == 2021", "day.dt.month_name() == 'June'", "`home town` == 'Oslo'",
                 "day.dt.strftime('%Y-%m') == '2021-06'", "day >= '2021-06-05' and day < '2022-01-01'"):
        pd.testing.assert_frame_equal(_expression.filter_rows(df, expr), df.query(expr))
    assert df.index.name == "home town"
    for expr in ("day.dt.strftime('%0999999999Y') == '2021'", "`home town` * 1000000000 == 'a'", "index * 1000000000 == 'a'"):
        with pytest.raises(_expression.ExpressionError):
            _expression.filter_rows(df, expr)


def test_a_filter_keeps_columns_with_similar_names_apart():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"home town": ["Oslo", "Rome"], "quoted_column_0": ["Rome", "Oslo"], "_quoted_column_0": ["a", "b"]})
    pd.testing.assert_frame_equal(_expression.filter_rows(df, "`home town` == 'Oslo'"), df[:1])
    pd.testing.assert_frame_equal(_expression.filter_rows(df, "`home town` == 'Oslo' and quoted_column_0 == 'Rome'"), df[:1])


def test_a_comment_in_a_filter_is_ignored(people):
    pytest.importorskip("pandas")
    rows = PandasTool().query(people, "age == 25 #\u2028@json.loads('x')")
    assert [row["name"] for row in rows] == ["Ann"]


# --- CSV with SQL ---

@pytest.fixture
def duckdb_statements(monkeypatch):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    monkeypatch.setitem(sys.modules, "duckdb", MagicMock(connect=MagicMock(return_value=connection)))
    return lambda: [call.args[0] for call in connection.execute.call_args_list]


LOCKED = ["SET enable_external_access = false", "SET lock_configuration = true"]


@pytest.mark.parametrize("sql, source, sent", [
    ("SELECT * FROM $FILE", "'/d/o''k.csv'", 'SELECT * FROM csv_tool_0."o\'k"'),
    ("SELECT * FROM (SELECT * FROM $FILE)", "'/d/o''k.csv'", 'SELECT * FROM (SELECT * FROM csv_tool_0."o\'k")'),
    ("SELECT * FROM '/d/o''k.csv'", "'/d/o''k.csv'", 'SELECT * FROM csv_tool_0."o\'k"'),
    ("SELECT * FROM read_csv($FILE, delim='|') LIMIT 1", "read_csv('/d/o''k.csv', delim='|')",
     'SELECT * FROM csv_tool_0."read_csv" LIMIT 1'),
    ("SELECT * FROM READ_CSV([$FILE], delim=';', types={'a': 'DECIMAL(10,2)'})",
     "READ_CSV(['/d/o''k.csv'], delim=';', types={'a': 'DECIMAL(10,2)'})", 'SELECT * FROM csv_tool_0."READ_CSV"'),
    *[(f"SELECT {text}, a FROM $FILE", "'/d/o''k.csv'", f'SELECT {text}, a FROM csv_tool_0."o\'k"') for text in (
        "1 -- it's read_csv($FILE, x=1)\n", "1 /* it's $FILE\n */", "'a--b'", "'a''/*'", "e'\\'--'", '"--"', "$$ ' $$", "$q$ $$ -- $q$",
        "'$FILE'")],
])
def test_csv_query_loads_the_file_then_closes_other_access(duckdb_statements, sql, source, sent):
    CSVTool().run(action="query", file_path="/d/o'k.csv", sql=sql)
    table = source.split("(")[0] if "(" in source else "o'k"
    assert duckdb_statements() == [
        "CREATE SCHEMA csv_tool_0", f'CREATE TABLE csv_tool_0."{table}" AS SELECT * FROM {source}', *LOCKED, sent]


@pytest.mark.parametrize("sql", [
    "SELECT * FROM '/other.csv'", "SELECT * FROM read_text('/etc/hostname')", "SET enable_external_access = true",
    "SELECT * FROM read_csv($FILE, columns=(SELECT * FROM read_text('/other')))",
    "SELECT * FROM read_csv($FILE, delim='|'; SELECT 1)", "SELECT * FROM read_csv($FILE, a='', b=(SELECT 1), c='')",
    "SELECT * FROM read_csv($FILE, a=e'\\'', b=(SELECT 1), c='')", "SELECT * FROM read_csv($FILE, a=$$'$$, b=(SELECT 1), c='')",
    "SELECT * FROM read_csv($FILE, a=\"'\", b=(SELECT 1), c='')", "SELECT * FROM read_csv($FILE, a=1 /*'*/, b=(SELECT 1), c='')",
    "SELECT * FROM read_csv($FILE, a=1 --'\n, b=(SELECT 1), c='')",
])
def test_csv_query_runs_everything_else_after_that(duckdb_statements, sql):
    CSVTool().query("/d/data.csv", sql)
    before = duckdb_statements()[:-3]
    assert duckdb_statements()[-3:-1] == LOCKED
    assert before in ([], ["CREATE SCHEMA csv_tool_0",
                           "CREATE TABLE csv_tool_0.\"data\" AS SELECT * FROM '/d/data.csv'"])


def test_csv_query_with_duckdb(people, tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    query = CSVTool().query
    assert query(people, "SELECT count(*) AS n FROM $FILE") == [{"n": 3}]
    assert query(people, f"SELECT count(*) AS n FROM '{people}'") == [{"n": 3}]
    assert query(people, "SELECT count(*) AS n FROM read_csv($FILE, delim=',', header=true)") == [{"n": 3}]
    assert query(people, "SELECT people.name FROM $FILE WHERE age > 30") == [{"name": "Cy"}]
    assert query(people, "SELECT read_csv.name FROM read_csv($FILE) WHERE read_csv.age > 30") == [{"name": "Cy"}]
    assert query(people, "SELECT 1 AS a -- read_csv($FILE, not_an_option=true)") == [{"a": 1}]
    assert query(people, "WITH people AS (SELECT * FROM $FILE) SELECT max(age) AS m FROM people") == [{"m": 35}]
    assert query(people, "SELECT a.name FROM $FILE a JOIN $FILE b ON a.age = b.age + 10") == [{"name": "Cy"}]
    assert query(people, "SELECT age FROM $FILE WHERE day > DATE '2022-01-01'") == [{"age": 35}]
    types = "types={'score': 'DECIMAL(10,2)'}, delim=','"
    assert query(people, f"SELECT DISTINCT typeof(score) AS t FROM READ_CSV($FILE, {types})") == [{"t": "DECIMAL(10,2)"}]
    unnamed = tmp_path / ".csv"
    unnamed.write_text("a;b\n1;2\n")
    assert query(unnamed, "SELECT * FROM read_csv([$FILE], delim=';')") == [{"a": 1, "b": 2}]
    other = tmp_path / "other.csv"
    other.write_text("a\n1\n")
    for sql in (
        f"SELECT * FROM '{other}'", f"SELECT * FROM read_text('{other}')", f"SELECT * FROM glob('{tmp_path}/*')",
        f"COPY (SELECT 1) TO '{tmp_path}/new.csv'", f"ATTACH '{tmp_path}/new.db'", "INSTALL httpfs",
        "SELECT * FROM 'http://127.0.0.1:9/x.csv'", "SET enable_external_access = true",
        "SET lock_configuration = false", f"SET log_query_path = '{tmp_path}/log'",
        f"COPY $FILE TO '{tmp_path}/new.csv'", f"EXPORT DATABASE '{tmp_path}/new'",
    ):
        assert "error" in query(people, sql)[0], sql
    assert sorted(path.name for path in tmp_path.iterdir()) == [".csv", "other.csv", "people.csv"]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_an_agent_gets_the_rows(people, asynchronous):
    pytest.importorskip("pandas")
    from praisonaiagents import Agent

    agent = Agent(name="a", instructions="x", tools=[PandasTool()])
    arguments = {"action": "query", "file_path": people, "expr": "age > 30"}
    if asynchronous:
        answer = str(asyncio.run(agent.execute_tool_async("pandas", arguments)))
    else:
        answer = str(agent.execute_tool("pandas", arguments))
    assert "Cy" in answer and "Ann" not in answer
