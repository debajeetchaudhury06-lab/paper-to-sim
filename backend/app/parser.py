"""Safe conversion of equation strings into SymPy expressions.

We never call eval, sympify, or parse_expr on model text. Instead we parse the
string with Python's `ast` module (which only builds a syntax tree and never
executes anything), walk the tree, and build the SymPy expression ourselves
from a small whitelist of node types, names and functions. Anything outside
the whitelist raises ParseError.
"""

from __future__ import annotations

import ast
from typing import Iterable, Optional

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


def parse_equation(
    text: str,
    symbols: dict[str, sp.Symbol],
    context: str = "",
    lag_states: Optional[set[str]] = None,
    lags: Optional[dict[sp.Symbol, tuple[str, sp.Expr]]] = None,
) -> sp.Expr:
    """Turn one rhs string into a SymPy expression.

    `symbols` maps every allowed variable name (states, parameters, t) to its
    SymPy Symbol. Any other bare name is an error.

    Delay equations: when `lag_states` is given, `lag(x, tau)` is allowed, where x
    must be one of `lag_states` and tau an expression of parameters and numbers
    only. Each distinct (x, tau) becomes a placeholder symbol, recorded in `lags`
    as placeholder -> (x, tau); the solver fills it with x(t - tau).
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
            if name == "lag":
                return build_lag(node)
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

    def build_lag(node: ast.Call) -> sp.Expr:
        if lag_states is None or lags is None:
            raise ParseError(f"lag() is only allowed in delay equations (kind 'dde'){where}")
        if node.keywords or len(node.args) != 2:
            raise ParseError(f"lag() takes two arguments, lag(state, delay){where}")
        target, delay_node = node.args
        if not isinstance(target, ast.Name) or target.id not in lag_states:
            raise ParseError(f"the first argument of lag() must be a state variable{where}")
        delay = build(delay_node)
        bad = {str(s_) for s_ in delay.free_symbols} & (set(lag_states) | {"t", "n"})
        if bad:
            raise ParseError(f"a delay must be constant (parameters and numbers only), got {sorted(bad)}{where}")
        for ph, (st, d) in lags.items():
            if st == target.id and sp.simplify(d - delay) == 0:
                return ph
        ph = sp.Symbol(f"lag{len(lags)}_{target.id}", real=True)
        lags[ph] = (target.id, delay)
        return ph

    try:
        expr = build(tree)
    except RecursionError:
        raise ParseError(f"expression is nested too deeply{where}") from None

    return sp.sympify(expr)  # wraps plain numbers; input is already a SymPy object


def make_symbols(names: Iterable[str]) -> dict[str, sp.Symbol]:
    return {n: sp.Symbol(n, real=True) for n in names}
