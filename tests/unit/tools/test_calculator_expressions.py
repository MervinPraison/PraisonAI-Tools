"""The calculators accept the arithmetic and the equations they document and refuse the rest."""

import asyncio
import importlib
import importlib.machinery
import math
import sys
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from praisonai_tools import CalculatorTool


@pytest.fixture
def calculator_tools(monkeypatch):
    """The module needs sympy and pint to be installed; evaluate() uses neither."""
    for name in ("sympy", "pint"):
        module = types.ModuleType(name)
        module.__spec__ = importlib.machinery.ModuleSpec(name, None)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "praisonai_tools.tools.calculator_tools", raising=False)
    yield importlib.import_module("praisonai_tools.tools.calculator_tools")
    sys.modules.pop("praisonai_tools.tools.calculator_tools", None)


ARITHMETIC = [
    ("2 * (3 + 4)", 14), (" 1 + 1 ", 2), ("-3**2", -9), ("2**-1", 0.5), ("7 // 2 + 7 % 2", 4), ("1e3 + 0x10", 1016),
    ("sqrt(16) + abs(-2)", 6), ("math.sqrt(16)", 4), ("round(2.567, 2)", 2.57), ("round(1234, -2)", 1200),
    ("max(1, 2, 3) + min([4, 5])", 7), ("sum([1, 2, 3]) / len([1, 2, 3])", 2), ("pow(2, 10)", 1024),
    ("pow(3, 200, 7)", pow(3, 200, 7)), ("sin(pi / 2) + cos(0)", 2), ("log(8, 2)", 3), ("floor(2.7) + ceil(2.1)", 5),
    ("2**1000", 2**1000), ("1 < 2 < 3", True), ("3 > 2 and 1 > 2", False), ("10 if 2 > 1 else 20", 10),
    ("5 & 3 | 8", 9), ("1 << 10", 1024), ("factorial(5)", 120), ("comb(1000000, 2)", math.comb(1000000, 2)),
    ("1+" * 900 + "1", 901), ("prod([1.5, 2, 3])", 9), ("prod([2, 3], start=4)", 24), ("lcm(4, 6, 10)", 60),
    ("gcd(12, 18)", 6), ("hypot(3, 4)", 5), ("dist([1, 2], [4, 6])", 5), ("fsum([0.1, 0.2])", 0.3), ("sum(frexp(3))", 2.75),
]

NOT_ARITHMETIC = [
    "().__class__", "(1).real", "math.sqrt.__self__", "abs.__self__", "math.__dict__", "sqrt(4).real",
    "__import__('os')", "open('x')", "getattr(1, 'real')", "print(1)", "x", "sqrt", "'a'", "'a' * 3", "'a'.upper()",
    "len('abc')", "[x for x in [1]]", "(lambda: 1)()", "[1, 2][0]", "{1: 2}", "f'{1}'", "min(1, 2, key=abs)",
    "max(*[1, 2])", "(x := 1)", "1; 2", "x = 1", "import os", "1 @ 2", "[0] * 3", "prod([[0], 3])", "sum([[1], [2]], [])", "len([[1]])",
    "1 / 0", "(" * 300 + "1" + ")" * 300,
]

LONG_NUMBERS = [
    "9**9**9", "9**9**9**9", "(10**4000)**3", "pow(9, 9**9)", "pow(9**4000, 9**4000, 7**4000)", "1 << 9**9",
    "factorial(10**9)", "math.comb(10**9, 5 * 10**8)", "perm(10**6)", "round(1, -10**9)", "0x" + "f" * 5000,
    "prod([" + "2**13000, " * 3000 + "])", "lcm(" + "".join(f"2**13000 - {i}, " for i in range(3000)) + ")",
]


@pytest.mark.parametrize("expression, expected", ARITHMETIC)
def test_calculator_evaluates_arithmetic(expression, expected):
    assert CalculatorTool().run(action="evaluate", expression=expression)["result"] == pytest.approx(expected)


@pytest.mark.parametrize("expression", NOT_ARITHMETIC)
def test_calculator_refuses_other_python(expression):
    assert set(CalculatorTool().run(action="evaluate", expression=expression)) == {"error"}


@pytest.mark.parametrize("expression", LONG_NUMBERS)
def test_calculator_refuses_very_long_numbers_at_once(expression):
    started = time.monotonic()
    assert "too large" in CalculatorTool().evaluate(expression)["error"]
    assert time.monotonic() - started < 2


def test_every_accepted_number_can_be_printed():
    assert str(CalculatorTool().evaluate("10**4000")["result"])


def test_factorial_has_an_upper_limit():
    assert CalculatorTool().run(action="factorial", n=20)["result"] == math.factorial(20)
    assert CalculatorTool().factorial(10_000)["result"] == math.factorial(10_000)
    for n in (10**9, 10**4000, math.inf):
        started = time.monotonic()
        assert CalculatorTool().run(action="factorial", n=n) == {"error": "n is too large, the limit is 100000"}
        assert time.monotonic() - started < 2


def test_run_gives_a_long_factorial_as_text():
    assert CalculatorTool().run(action="factorial", n=1000)["result"] == math.factorial(1000)
    digits = CalculatorTool().run(action="factorial", n=5000)["result"]
    assert len(digits) == 16326
    value = 0
    for start in range(0, len(digits), 1000):  # int() refuses the whole text
        value = value * 10 ** len(digits[start:start + 1000]) + int(digits[start:start + 1000])
    assert value == math.factorial(5000)


@pytest.mark.parametrize("expression, variables, expected", [
    ("2 + 2 * 3", None, 8), ("SQRT(16) + 2", None, 6), ("2*pi", None, 2 * math.pi), ("exp(1)", None, math.e),
    ("math.floor(2.5)", None, 2), ("price * qty", {"price": 2, "Qty": 3}, 6), ("x**2", {"x": 3}, 9),
    ("x + 1", {"x": 2, "X": 9}, 3),
])
def test_calculator_tools_evaluate(calculator_tools, expression, variables, expected):
    assert calculator_tools.evaluate(expression, variables)["result"] == pytest.approx(expected)


@pytest.mark.parametrize("expression", ["().__class__", "math.sqrt.__self__", "9**9**9", "open('x')", "name"])
def test_calculator_tools_refuse_other_python(calculator_tools, expression):
    assert "Error evaluating" in calculator_tools.evaluate(expression, {"name": None})["error"]


def test_solve_equation_checks_the_text_before_sympy_reads_it(calculator_tools):
    sys.modules["sympy"].sympify = sympify = MagicMock()
    sys.modules["sympy"].Symbol = MagicMock()
    sys.modules["sympy"].solve = lambda *a: [MagicMock(is_real=True, __float__=lambda self: 2.0)]
    for equation in ("x^2 - 5*x + 6 = 0", "sin(x) = 1/2", "x - 5! = 0", "2*x + ln(2)**2", "Rational(1, 3)*x = y",
                     "1000*(1 + 0.05/365)**(365*x) = 2000", "x**2.5 = 3", "root(x, 3) = 2", "x*factorial(1000) = 1", f"{10**309}*x = {10**309}"):
        assert calculator_tools.solve_equation(equation) == {"solutions": [2.0]}
    assert sympify.call_count == 10
    for equation in ("open('x') = 0", "x.__class__", "9**9**9*x", "x - 9999999999!", "S('x')", "lambda: 1", "[x]", "exp() = x",
                     "2**(x - x + 10**9) = 1", "2**abs(10**9) = x", "factorial(0*x + 10**7) = x", "x**(10**9) = 1",
                     "floor(exp(10**9)) = x", "root(2, 1/10**9) = x", "(x + 1)**5000 * (x + 2)**5000 = 1", "1 << abs(10**9)",
                     "2**floor(csc(1/10**9)) = x", "floor(E**E**E**E**E) = x", "floor(pi**pi**pi**pi) = x", f"2**{10**309} = x", f"x**{10**309} = 1"):
        assert "Error solving" in calculator_tools.solve_equation(equation)["error"]
    assert sympify.call_count == 10


def test_with_sympy_and_pint():
    pytest.importorskip("sympy")
    pytest.importorskip("pint")
    from praisonai_tools.tools import calculator_tools

    solve, convert = calculator_tools.solve_equation, calculator_tools.convert_units
    for equation, solutions in [
        ("x^2 - 5*x + 6 = 0", [2, 3]), ("2*x + 3 = 7", [2]), ("x**2 = 2", [-math.sqrt(2), math.sqrt(2)]), ("x - 5! = 0", [120]),
        ("exp(x) = 5", [math.log(5)]), ("root(x, 3) = 2", [8]), ("1000*1.05**x = 2000", [math.log(2) / math.log(1.05)]),
        ("x = 0.1 + 0.2", [0.3]), (f"{10**309}*x = {10**309}", [1]), ("4/3*pi*x**3 = 100", [(75 / math.pi) ** (1 / 3)]),
    ]:
        assert sorted(solve(equation)["solutions"]) == pytest.approx(solutions), equation
    assert solve("y*2 = 8", "y") == {"solutions": [4.0]}
    assert "too large" in solve("2**(x - x + 10**9) = 1")["error"]
    assert calculator_tools.evaluate("2 + 2 * 3") == {"result": 8.0}
    assert convert(100, "meters", "kilometers")["result"] == pytest.approx(0.1)
    assert convert(5, "kg*m/s**2", "newton")["result"] == pytest.approx(5)
    for unit, other, expected in (("in", "cm", 2.54), ("m\u00b2", "square foot", 10.7639), ("km per hour", "m s^-1", 0.277778), ("10**6 m", "km", 1000)):
        assert convert(1, unit, other)["result"] == pytest.approx(expected, rel=1e-4)
    assert convert(1, "km", pytest.importorskip("pint").Unit("m"))["result"] == pytest.approx(1000)


UNITS = ["m", "in", "kg*m/s**2", "kg m / s^2", "m\u00b2", "meters per second", "square meter", "\u00b0C", "%", "1/cm", "5 km", "m**(1/2)",
         "m**0.5", "10**6 m", "m s\u207b\u00b9", "mile per hour squared", "m**2*s**2*kg**2*A**2", "1e3 m", "(m/s)**2"]
LONG_UNITS = ["9**9**9 m", "m**(9*9*9*9)", "((9**99)**99)**99", "10**(10**9)", "m**1e9", "9**(9)**9", "9**-9**9", "2^999999999", "9**m", "9\u2079\u2079\u2079\u2079\u2079", "9*" * 300 + "9", "9" * 480 + "**14000 m"]


@pytest.mark.parametrize("unit", UNITS)
def test_units_are_accepted(unit):
    from praisonai_tools.tools._expression import check_unit
    superscripts = str.maketrans({"\u00b2": "**2", "\u2079": "**9", "\u207b": "**-", "\u00b9": "1", "^": "**"})
    check_unit(unit.translate(superscripts))
    pint = pytest.importorskip("pint")
    check_unit(pint.util.string_preprocessor(unit))


@pytest.mark.parametrize("unit", LONG_UNITS)
def test_units_with_a_huge_power_are_refused(unit):
    from praisonai_tools.tools._expression import ExpressionError, check_unit
    if unit.isascii():
        with pytest.raises(ExpressionError):
            check_unit(unit.replace("^", "**"))
    pytest.importorskip("pint")
    pytest.importorskip("sympy")
    from praisonai_tools.tools import calculator_tools
    started = time.monotonic()
    for units in ((unit, "m"), ("m", unit)):
        assert "error" in calculator_tools.convert_units(1, *units)
    assert time.monotonic() - started < 20


# --- through an agent, and in the documentation ---

@pytest.mark.parametrize("asynchronous", [False, True])
def test_an_agent_gets_the_answers(asynchronous):
    from praisonaiagents import Agent

    agent = Agent(name="a", instructions="x", tools=[CalculatorTool()])

    def call(name, **arguments):
        if asynchronous:
            return str(asyncio.run(agent.execute_tool_async(name, arguments)))
        return str(agent.execute_tool(name, arguments))

    assert "14" in call("calculator", action="evaluate", expression="2 * (3 + 4)")
    assert "Not supported" in call("calculator", action="evaluate", expression="().__class__")
    assert "42285779" in call("calculator", action="factorial", n=5000)


def test_the_examples_use_the_calculator():
    root = Path(__file__).resolve().parents[3]
    for name in ("README.md", "test_integration.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "eval(" not in text and "CalculatorTool().evaluate(" in text
