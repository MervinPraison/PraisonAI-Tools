"""Expressions written as text: arithmetic and equations.

The text is parsed with ``ast`` and only the listed operators and functions
are used. Everything else is refused with an ``ExpressionError``.
"""

import ast
import math
import operator
import re
from fractions import Fraction
from numbers import Number
from typing import Any, Dict, Optional

MAX_BITS = 14_000  # longest whole number an expression may produce: about 4,200 digits, which str() can print


class ExpressionError(ValueError):
    """The expression uses something that is not supported."""


class NumberTooLargeError(ExpressionError):
    """The expression would produce a very long number."""


def _limit(bits: int) -> None:
    if bits > MAX_BITS:
        raise NumberTooLargeError("The result is too large")


def _bits(*values: Any) -> int:
    return max((abs(v).bit_length() for v in values if isinstance(v, int)), default=0)


def _power(base, exp, mod=None):
    if mod is not None:
        _limit(8 * _bits(base, exp, mod))
        return pow(base, exp, mod)
    if isinstance(base, int) and isinstance(exp, int) and exp > 0 and abs(base) > 1:
        _limit(exp if exp > MAX_BITS else math.ceil(exp * math.log2(abs(base))))
    return base ** exp


def _shift_left(value, count):
    if value:
        _limit(_bits(value) + count)
    return value << count


def _round(number, ndigits=None):
    if ndigits is not None:
        _limit(4 * abs(ndigits))
    return round(number, ndigits)


def _counting(function):
    """factorial, comb and perm: check the size of the result before computing it."""
    def limited(n, k=None):
        steps = n if k is None else min(k, n - k) if function is math.comb else k
        _limit(steps * _bits(n))
        return function(n) if k is None else function(n, k)
    return limited


def _product(values, *, start=1):
    for value in values:
        start *= value
        _limit(_bits(start))
    return start


def _lcm(*values):
    result = 1
    for value in values:
        result = math.lcm(result, value)
        _limit(_bits(result))
    return result


_MATH = {name: value for name, value in vars(math).items() if not name.startswith("_")}
_MATH.update({name: _counting(_MATH[name]) for name in ("factorial", "comb", "perm")}, prod=_product, lcm=_lcm)
_FUNCTIONS = {**{name: value for name, value in _MATH.items() if callable(value)},
              "abs": abs, "round": _round, "min": min, "max": max, "sum": sum, "pow": _power, "len": len}
_CONSTANTS = {name: value for name, value in _MATH.items() if isinstance(value, float)}

_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: _power,
    ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor,
    ast.LShift: _shift_left, ast.RShift: operator.rshift,
    ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Invert: operator.invert, ast.Not: operator.not_,
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
}


def evaluate(expression: str, variables: Optional[Dict[str, float]] = None) -> Any:
    """Return the value of an arithmetic expression such as ``2 * sqrt(16)``."""
    return _value(ast.parse(expression.strip(), mode="eval").body, variables or {})


def _value(node: ast.AST, variables: Dict[str, float]) -> Any:
    def number(child):
        value = _value(child, variables)
        if not isinstance(value, Number):
            raise ExpressionError("Operators work on numbers only")
        return value

    if isinstance(node, (ast.List, ast.Tuple)):
        return [_value(item, variables) for item in node.elts]
    if isinstance(node, ast.BoolOp):
        stop = isinstance(node.op, ast.Or)
        for child in node.values:
            value = number(child)
            if bool(value) is stop:
                break
        return value
    if isinstance(node, ast.IfExp):
        return _value(node.body if number(node.test) else node.orelse, variables)
    if isinstance(node, ast.Compare):
        left = number(node.left)
        for op, child in zip(node.ops, node.comparators):
            right = number(child)
            if not _operator(op)(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.UnaryOp):
        return _operator(node.op)(number(node.operand))
    if isinstance(node, ast.BinOp):
        chain = []  # a loop, so that a sum may have thousands of terms
        while isinstance(node, ast.BinOp):
            chain.append(node)
            node = node.left
        value = number(node)
        for step in reversed(chain):
            value = _operator(step.op)(value, number(step.right))
            _limit(_bits(value))
    elif isinstance(node, ast.Constant) and isinstance(node.value, Number):
        value = node.value
    elif isinstance(node, ast.Call):
        function = _function(node.func)
        args = [_value(arg, variables) for arg in node.args]
        options = {kw.arg: _value(kw.value, variables) for kw in node.keywords}
        for arg in (*args, *options.values()):
            if not all(isinstance(item, Number) for item in (arg if isinstance(arg, (list, tuple)) else [arg])):
                raise ExpressionError("Functions work on numbers and lists of numbers only")
        value = function(*args, **options)
    else:
        name = _name(node)
        value = variables[name] if name in variables else _CONSTANTS.get(name)
        if value is None:
            raise ExpressionError(f"Not supported in an expression: {ast.unparse(node)[:80]}")
    _limit(_bits(value))
    return value


def _operator(op: ast.AST):
    if type(op) not in _OPERATORS:
        raise ExpressionError(f"Operator not supported: {type(op).__name__}")
    return _OPERATORS[type(op)]


def _name(node: ast.AST) -> Optional[str]:
    """``sqrt`` for both ``sqrt`` and ``math.sqrt``."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "math":
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _function(node: ast.AST):
    function = (_MATH if isinstance(node, ast.Attribute) else _FUNCTIONS).get(_name(node))
    if not callable(function):
        raise ExpressionError(f"Function not supported: {ast.unparse(node)[:80]}")
    return function


_EQUATION_FUNCTIONS = set("""sin cos tan cot sec csc asin acos atan sinh cosh tanh exp log ln sqrt cbrt root abs Abs
    sign floor ceiling factorial gamma Min Max Rational""".split())


def check_equation(text: str) -> None:
    """Raise unless ``text`` holds only numbers, symbols, operators and the listed functions."""
    text = re.sub(r"(\w+)\s*!(?!=)", r"factorial(\1)", text.replace("^", "**"))
    tree = ast.parse(text.strip(), mode="eval").body
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            known = getattr(node.func, "id", None) in _EQUATION_FUNCTIONS and node.args and not node.keywords
        elif isinstance(node, ast.Constant):
            known = isinstance(node.value, (int, float)) and math.isfinite(node.value)
        else:
            known = isinstance(node, (ast.BinOp, ast.operator, ast.UnaryOp, ast.unaryop, ast.Name, ast.Load))
        if not known:
            raise ExpressionError(f"Not supported in an equation: {ast.unparse(node)[:80]}")
    sizes: Dict[ast.AST, Any] = {}
    for node in reversed(list(ast.walk(tree))):  # each part comes after the parts it is made of
        sizes[node] = _equation_size(node, sizes)
        _limit(sizes[node][0])


def _equation_size(node: ast.AST, sizes: Dict[ast.AST, Any]) -> Any:
    """Upper limits for the numbers in a part of an equation, also after SymPy has simplified it.

    Returns the length in bits and the absolute value. A symbol counts as 1 and nothing cancels out,
    so that ``2**(x - x + 10**9)`` is seen as a long number.
    """
    if isinstance(node, ast.Constant):
        above, below = Fraction(repr(node.value)).as_integer_ratio()
        return math.log2(above or 1) + math.log2(below) + 1, _cap(above / below)
    if isinstance(node, ast.UnaryOp):
        return sizes[node.operand]
    if isinstance(node, ast.BinOp):
        left, right, kind = node.left, node.right, type(node.op)
    elif isinstance(node, ast.Call):
        name = node.func.id
        if name in ("root", "Rational") and len(node.args) == 2:
            (left, right), kind = node.args, name
        else:
            bits, value = sum(sizes[arg][0] for arg in node.args), _cap(sum(sizes[arg][1] for arg in node.args))
            if name in ("factorial", "gamma"):
                bits += value * math.log2(value + 2)
            elif name in ("exp", "sinh", "cosh"):
                bits = 1.5 * value
            elif name not in ("tan", "cot", "sec", "csc"):
                return bits, max(1, value)
            return bits, _power_of_two(bits)
    else:
        return 1, {"pi": 4, "E": 3, "GoldenRatio": 2, "TribonacciConstant": 2}.get(getattr(node, "id", None), 1)
    (bits, value), (right_bits, right_value) = sizes[left], sizes[right]
    if kind in (ast.Pow, "root"):
        times = _power_of_two(right_bits) if kind == "root" else right_value
        while isinstance(right, ast.UnaryOp):
            right = right.operand
        if isinstance(right, ast.Constant):  # x**2.5 is solved as x**5, and root(x, 3) as it is
            times = max(Fraction(repr(right.value)).as_integer_ratio()) if kind is ast.Pow else 1 / (right_value or 1)
        bits *= max(1, times)
        return bits, _power_of_two(bits)
    if kind is ast.LShift:
        return bits + right_value, _power_of_two(bits + right_value)
    if kind in (ast.Add, ast.Sub):
        return bits + right_bits + 1, _cap(value + right_value)
    if kind is ast.Mult:
        return bits + right_bits, _cap(value * right_value)
    divided = value / right_value if isinstance(right, ast.Constant) and right_value else value * _power_of_two(right_bits)
    return bits + right_bits, value if value >= _HUGE else _cap(divided)


_HUGE = 1e150  # a value from here on counts as this one


def _cap(value: float) -> float:
    return min(value, _HUGE)


def _power_of_two(bits: float) -> float:
    return _cap(2.0 ** min(bits, 1000))
