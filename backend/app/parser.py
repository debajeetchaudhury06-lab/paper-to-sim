"""Safe conversion of equation strings into SymPy expressions.

We never call eval, sympify, or parse_expr on model text. Instead we parse the
string with Python's `ast` module (which only builds a syntax tree and never
executes anything), walk the tree, and build the SymPy expression ourselves
from a small whitelist of node types, names and functions. Anything outside
the whitelist raises ParseError.
"""

from __future__ import annotations

import ast
from typing import Iterable

import sympy as sp


class ParseError(ValueError):
    """Raised when an equation string can't be safely turned into SymPy."""


# Function name in the spec -> (SymPy callable, allowed argument counts)
ALLOWED_FUNCS: dict[str, tuple[object, set[int]]] = {
    "sin": (sp.sin, {1}),
    "cos": (sp.cos, {1}),
    "tan": (sp.tan, {1}),
    "asin": (sp.asin, {1}),
    "acos": (sp.acos, {1}),
    "atan": (sp.atan, {1}),
    "atan2": (sp.atan2, {2}),
    "sinh": (sp.sinh, {1}),
    "cosh": (sp.cosh, {1}),
    "tanh": (sp.tanh, {1}),
    "exp": (sp.exp, {1}),
    "log": (sp.log, {1}),
    "sqrt": (sp.sqrt, {1}),
    "abs": (sp.Abs, {1}),
    "Abs": (sp.Abs, {1}),
    "sign": (sp.sign, {1}),
    "min": (sp.Min, {2}),
    "Min": (sp.Min, {2}),
    "max": (sp.Max, {2}),
    "Max": (sp.Max, {2}),
    "Heaviside": (sp.Heaviside, {1}),
}

ALLOWED_CONSTANTS: dict[str, sp.Expr] = {
    "pi": sp.pi,
    "E": sp.E,
}

_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.Pow: lambda a, b: a ** b,
}

_UNARYOPS = {
    ast.USub: lambda a: -a,
    ast.UAdd: lambda a: a,
}


def parse_equation(text: str, symbols: dict[str, sp.Symbol], context: str = "") -> sp.Expr:
    """Turn one rhs string into a SymPy expression.

    `symbols` maps every allowed variable name (states, parameters, t) to its
    SymPy Symbol. Any other bare name is an error.
    """
    where = f" in {context}" if context else ""

    # Accept ^ as power, since papers and LLMs both use it.
    source = text.replace("^", "**")

    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise ParseError(f"syntax error{where}: {exc.msg} in '{text}'") from None

    def build(node: ast.AST) -> sp.Expr:
        if isinstance(node, ast.Expression):
            return build(node.body)

        if isinstance(node, ast.Constant):
            # bool is a subclass of int, so reject it explicitly.
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ParseError(f"only numeric constants are allowed{where}, got {node.value!r}")
            # Floats (not exact integers) so things like 9**9**9 can't make
            # SymPy compute a gigantic exact integer.
            return sp.Float(node.value)

        if isinstance(node, ast.Name):
            if node.id in symbols:
                return symbols[node.id]
            if node.id in ALLOWED_CONSTANTS:
                return ALLOWED_CONSTANTS[node.id]
            if node.id in ALLOWED_FUNCS:
                raise ParseError(f"'{node.id}' is a function and needs arguments{where}")
            raise ParseError(
                f"unknown symbol '{node.id}'{where}; it is not a declared state, parameter or constant"
            )

        if isinstance(node, ast.BinOp):
            op = _BINOPS.get(type(node.op))
            if op is None:
                raise ParseError(f"operator {type(node.op).__name__} is not allowed{where}")
            return op(build(node.left), build(node.right))

        if isinstance(node, ast.UnaryOp):
            op = _UNARYOPS.get(type(node.op))
            if op is None:
                raise ParseError(f"operator {type(node.op).__name__} is not allowed{where}")
            return op(build(node.operand))

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ParseError(f"only plain function calls like sin(x) are allowed{where}")
            name = node.func.id
            if name not in ALLOWED_FUNCS:
                raise ParseError(f"function '{name}' is not allowed{where}")
            if node.keywords:
                raise ParseError(f"keyword arguments are not allowed{where}")
            func, arities = ALLOWED_FUNCS[name]
            if len(node.args) not in arities:
                raise ParseError(
                    f"{name}() takes {sorted(arities)} argument(s), got {len(node.args)}{where}"
                )
            return func(*[build(a) for a in node.args])  # type: ignore[operator]

        # Attribute access, subscripts, lambdas, comprehensions, strings,
        # comparisons, etc. all land here.
        raise ParseError(f"'{type(node).__name__}' is not allowed in equations{where}")

    try:
        expr = build(tree)
    except RecursionError:
        raise ParseError(f"expression is nested too deeply{where}") from None

    return sp.sympify(expr)  # wraps plain numbers; input is already a SymPy object


def make_symbols(names: Iterable[str]) -> dict[str, sp.Symbol]:
    return {n: sp.Symbol(n, real=True) for n in names}
