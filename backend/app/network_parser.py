"""Safe parser for indexed equations: sums over nodes, node arrays, coupling matrices.

    theta[i]      a node field or node parameter at node i
    x[i+1]        a neighbour, resolved by the network's boundary rule
    x[1]          one fixed node (1-based, as papers write it)
    A[i,j]        the weight with which node j acts on node i
    sum(j, body)  sum over all nodes j;  mean(j, body) is the same divided by N

The text goes through ast.parse, which builds a syntax tree and runs nothing. We walk
that tree against a whitelist and build our own small tree (Node). Two things are made
from it, and neither generates Python source:

    compile_node(...)  nested numpy closures working on whole arrays (used by the solver)
    expand(...)        scalar SymPy expressions, one per node (small N: tests, display)

No eval, exec or sympify on model text, and no lambdify in this path.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import scipy.sparse as sps
import sympy as sp

from .parser import ALLOWED_CONSTANTS, ALLOWED_FUNCS, ParseError

MAX_LEN = 2000      # characters in one expression
MAX_NODES_AST = 400  # syntax tree nodes in one expression
MAX_SHIFT = 4       # largest k in x[i+k]
MAX_PAIRS = 16      # products kept when a sum is separated into (i part) * (j part)
MAX_PAIR_EVAL = 160_000  # (i, j) pairs evaluated one by one when a sum cannot be separated
MAX_EXPAND_TERMS = 20_000

_NP = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan,
    "atan2": np.arctan2, "sinh": np.sinh, "cosh": np.cosh, "tanh": np.tanh, "exp": np.exp, "log": np.log,
    "sqrt": np.sqrt, "abs": np.abs, "Abs": np.abs, "sign": np.sign, "min": np.minimum, "Min": np.minimum,
    "max": np.maximum, "Max": np.maximum, "Heaviside": lambda x: np.heaviside(x, 0.5),
}
assert set(_NP) == set(ALLOWED_FUNCS)  # both parsers accept exactly the same functions

_BIN = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**"}
_NPOP: dict[str, Callable] = {
    "+": np.add, "-": np.subtract, "*": np.multiply, "/": np.divide, "**": np.power,
}


@dataclass(frozen=True)
class Node:
    kind: str  # num | scalar | index | elem | op | neg | call | reduce
    value: object = None  # number, name, operator or function name
    args: tuple["Node", ...] = ()
    idx: Optional[str] = None  # elem: index name (None for a fixed node); reduce: the summed index
    shift: int = 0  # elem: k in x[i+k], or the 1-based node for a fixed one
    outer: Optional[str] = None  # reduce: index left free by the sum
    coupling: Optional[str] = None  # reduce: name of the A in A[i,j]
    deps: frozenset[str] = field(default=frozenset())  # free indices


def _num(v: float) -> Node:
    return Node("num", float(v))


ONE, ZERO = _num(1), _num(0)


def _op(o: str, a: Node, b: Node) -> Node:
    if o == "*":
        if a == ONE:
            return b
        if b == ONE:
            return a
    if o == "/" and b == ONE:
        return a
    if o in "+-" and b == ZERO:
        return a
    if o == "+" and a == ZERO:
        return b
    return Node("op", o, (a, b), deps=a.deps | b.deps)


def _neg(a: Node) -> Node:
    return Node("neg", None, (a,), deps=a.deps)


def _call(f: str, *args: Node) -> Node:
    return Node("call", f, args, deps=frozenset().union(*(a.deps for a in args)))


@dataclass(frozen=True)
class Names:
    """Every name an indexed expression may use."""

    scalars: frozenset[str]  # parameters and the independent variable
    arrays: frozenset[str] = frozenset()  # node fields and node parameters
    couplings: frozenset[str] = frozenset()
    size: int = 1
    size_name: str = "N"


def parse_indexed(text: str, names: Names, free: Optional[str], context: str = "") -> Node:
    """Parse one expression. `free` is the index left open ("i" in an equation, None for a single number)."""
    where = f" in {context}" if context else ""

    def fail(msg: str) -> ParseError:
        return ParseError(f"{msg}{where}")

    if len(text) > MAX_LEN:
        raise fail(f"expression is longer than {MAX_LEN} characters")
    try:
        tree = ast.parse(text.strip().replace("^", "**"), mode="eval")
    except SyntaxError as exc:
        raise fail(f"syntax error: {exc.msg} in '{text}'") from None
    except (RecursionError, MemoryError, ValueError):
        raise fail("expression could not be read (nested too deeply or bad characters)") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES_AST:
        raise fail(f"expression has more than {MAX_NODES_AST} parts")

    reserved = names.scalars | names.arrays | names.couplings | set(ALLOWED_FUNCS) | set(ALLOWED_CONSTANTS)
    reserved |= {names.size_name, "sum", "mean", "lag"}

    def build(n: ast.AST, scope: tuple[str, ...], pair: bool) -> Node:
        """scope: indices in reach. pair: inside a sum that already leaves an index free."""
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise fail(f"only numeric constants are allowed, got {n.value!r}")
            return _num(n.value)
        if isinstance(n, ast.Name):
            if n.id in scope:
                return Node("index", n.id, deps=frozenset({n.id}))
            if n.id == names.size_name:
                return _num(names.size)
            if n.id in names.scalars:
                return Node("scalar", n.id)
            if n.id in names.arrays:
                raise fail(f"'{n.id}' has one value per node: write {n.id}[{scope[-1] if scope else 1}]")
            if n.id in names.couplings:
                raise fail(f"'{n.id}' is a coupling: use it as {n.id}[i,j] inside sum(j, ...)")
            if n.id in ALLOWED_CONSTANTS:
                return _num(float(ALLOWED_CONSTANTS[n.id]))
            raise fail(f"unknown symbol '{n.id}'")
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            a = build(n.operand, scope, pair)
            return _neg(a) if isinstance(n.op, ast.USub) else a
        if isinstance(n, ast.BinOp):
            o = _BIN.get(type(n.op))
            if o is None:
                raise fail(f"operator {type(n.op).__name__} is not allowed")
            return _op(o, build(n.left, scope, pair), build(n.right, scope, pair))
        if isinstance(n, ast.Subscript):
            return build_elem(n, scope)
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name):
                raise fail("only plain function calls like sin(x) are allowed")
            if n.keywords:
                raise fail("keyword arguments are not allowed")
            f = n.func.id
            if f in ("sum", "mean"):
                return build_sum(n, f, scope, pair)
            if f not in ALLOWED_FUNCS:
                raise fail(f"function '{f}' is not allowed")
            if len(n.args) not in ALLOWED_FUNCS[f][1]:
                raise fail(f"{f}() takes {sorted(ALLOWED_FUNCS[f][1])} argument(s), got {len(n.args)}")
            return _call(f, *(build(a, scope, pair) for a in n.args))
        # Attributes, comprehensions, lambdas, strings, slices, starred args, ... all end here.
        raise fail(f"'{type(n).__name__}' is not allowed in equations")

    def build_elem(n: ast.Subscript, scope: tuple[str, ...]) -> Node:
        if not isinstance(n.value, ast.Name):
            raise fail("only a declared name can be indexed")
        name, s = n.value.id, n.slice
        if name in names.couplings:
            raise fail(f"{name}[i,j] must be a plain factor of the whole sum: write sum(j, {name}[i,j]*(...))")
        if name not in names.arrays:
            raise fail(f"'{name}' is not a node field or node parameter, so it cannot be indexed")
        if isinstance(s, ast.Constant) and type(s.value) is int:
            if not 1 <= s.value <= names.size:
                raise fail(f"{name}[{s.value}] is outside 1..{names.size}")
            return Node("elem", name, shift=s.value)
        k = 0
        if isinstance(s, ast.BinOp) and isinstance(s.op, (ast.Add, ast.Sub)):
            if not (isinstance(s.right, ast.Constant) and type(s.right.value) is int):
                raise fail(f"an index must look like i, i+1 or i-1 ({name})")
            k = s.right.value if isinstance(s.op, ast.Add) else -s.right.value
            s = s.left
        if not isinstance(s, ast.Name) or s.id not in scope:
            raise fail(f"an index must be one of {list(scope)}, optionally +/- a whole number ({name})")
        if abs(k) > MAX_SHIFT:
            raise fail(f"index offsets go up to {MAX_SHIFT} ({name})")
        return Node("elem", name, idx=s.id, shift=k, deps=frozenset({s.id}))

    def build_sum(n: ast.Call, f: str, scope: tuple[str, ...], pair: bool) -> Node:
        if len(n.args) != 2 or not isinstance(n.args[0], ast.Name):
            raise fail(f"write {f}(j, expression)")
        if pair:
            raise fail("a sum inside a pair sum (three or more indices) is not supported")
        j = n.args[0].id
        if j in scope or j in reserved:
            raise fail(f"'{j}' is already in use; pick another index name for {f}()")
        outer = scope[-1] if scope else None
        inner = (*scope, j)

        # Take a single A[outer, j] factor out of the product.
        found: list[str] = []

        def strip(m: ast.AST) -> Node:
            if isinstance(m, ast.UnaryOp) and isinstance(m.op, ast.USub):
                return _neg(strip(m.operand))
            if isinstance(m, ast.BinOp) and isinstance(m.op, ast.Mult):
                return _op("*", strip(m.left), strip(m.right))
            if isinstance(m, ast.BinOp) and isinstance(m.op, ast.Div):
                return _op("/", strip(m.left), build(m.right, inner, outer is not None))
            if isinstance(m, ast.Subscript) and isinstance(m.value, ast.Name) and m.value.id in names.couplings:
                ij = m.slice.elts if isinstance(m.slice, ast.Tuple) else []
                if [getattr(e, "id", None) for e in ij] != [outer, j] or outer is None:
                    raise fail(f"write the coupling as {m.value.id}[{outer or 'i'},{j}] (effect of {j} on {outer or 'i'})")
                found.append(m.value.id)
                return ONE
            return build(m, inner, outer is not None)

        body = strip(n.args[1])
        if len(found) > 1:
            raise fail("use one coupling matrix per sum")
        node = Node("reduce", "sum", (body,), idx=j, outer=outer, coupling=found[0] if found else None,
                    deps=frozenset({outer}) if outer and (found or outer in body.deps) else frozenset())
        return _op("/", node, _num(names.size)) if f == "mean" else node

    try:
        return build(tree.body, (free,) if free else (), False)
    except RecursionError:
        raise fail("expression is nested too deeply") from None


# ---- separating a pair sum into products -------------------------------------------------
# sum_j A_ij g(i) f(j) = g(i) * (A @ f)(i), which costs one matrix product instead of N^2
# evaluations. sin(a_j - b_i) splits by the addition formula, so Kuramoto is O(N) per call.


def _split_angle(n: Node, i: str, j: str) -> Optional[tuple[Node, Node]]:
    """n = a(i) + b(j), or None."""
    if j not in n.deps:
        return n, ZERO
    if i not in n.deps:
        return ZERO, n
    if n.kind == "neg":
        s = _split_angle(n.args[0], i, j)
        return s and (_neg(s[0]), _neg(s[1]))
    if n.kind == "op":
        a, b = n.args
        if n.value in ("+", "-"):
            sa, sb = _split_angle(a, i, j), _split_angle(b, i, j)
            return (_op(n.value, sa[0], sb[0]), _op(n.value, sa[1], sb[1])) if sa and sb else None
        if n.value == "*" and not a.deps:
            s = _split_angle(b, i, j)
            return s and (_op("*", a, s[0]), _op("*", a, s[1]))
        if n.value in ("*", "/") and not b.deps:
            s = _split_angle(a, i, j)
            return s and (_op(n.value, s[0], b), _op(n.value, s[1], b))
    return None


def separate(n: Node, i: str, j: str) -> Optional[list[tuple[Node, Node]]]:
    """n = sum over pairs of g(i) * f(j), or None if it has no such short form."""
    if j not in n.deps:
        return [(n, ONE)]
    if i not in n.deps:
        return [(ONE, n)]
    out: Optional[list[tuple[Node, Node]]] = None
    if n.kind == "neg":
        s = separate(n.args[0], i, j)
        out = s and [(_neg(g), f) for g, f in s]
    elif n.kind == "op" and n.value in ("+", "-"):
        a, b = separate(n.args[0], i, j), separate(n.args[1], i, j)
        if a and b:
            out = a + (b if n.value == "+" else [(_neg(g), f) for g, f in b])
    elif n.kind == "op" and n.value == "*":
        a, b = separate(n.args[0], i, j), separate(n.args[1], i, j)
        if a and b and len(a) * len(b) <= MAX_PAIRS:
            out = [(_op("*", g, h), _op("*", f, k)) for g, f in a for h, k in b]
    elif n.kind == "op" and n.value == "/":
        a, b = separate(n.args[0], i, j), separate(n.args[1], i, j)
        if a and b and len(b) == 1:
            out = [(_op("/", g, b[0][0]), _op("/", f, b[0][1])) for g, f in a]
    elif n.kind == "call" and n.value in ("sin", "cos"):
        s = _split_angle(n.args[0], i, j)
        if s:
            (sa, ca), (sb, cb) = ((_call("sin", x), _call("cos", x)) for x in s)
            out = [(sa, cb), (ca, sb)] if n.value == "sin" else [(ca, cb), (_neg(sa), sb)]
    return out if out and len(out) <= MAX_PAIRS else None


# ---- numpy backend -----------------------------------------------------------------------


@dataclass
class Coupling:
    """Weights A. all_to_all is stored as one number, everything else as a sparse matrix."""

    size: int
    matrix: Optional[sps.csr_array] = None  # None: every pair i != j has weight `weight`
    weight: float = 1.0

    def apply(self, f: np.ndarray) -> np.ndarray:
        if self.matrix is not None:
            return self.matrix @ f
        return self.weight * (f.sum(axis=0, keepdims=True) - f)

    def edges(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self.matrix is not None:
            m = self.matrix.tocoo()
            return m.row, m.col, m.data
        i, j = np.nonzero(~np.eye(self.size, dtype=bool))
        return i, j, np.full(i.size, self.weight)


@dataclass
class Env:
    """Values for one evaluation. Arrays are (N, T): T = 1 in the solver, T = all times for observables."""

    scalars: dict[str, object]
    arrays: dict[str, np.ndarray]


Sel = dict  # index name -> None (all nodes) or an array of node numbers
Fn = Callable[[Env, Sel], object]


def compile_node(
    n: Node, size: int, couplings: dict[str, Coupling], boundary: str, fixed_zero: frozenset[str], stats: Optional[list] = None
) -> Fn:
    """Turn a Node into nested closures. `fixed_zero`: arrays that read 0 past a 'fixed' end (the fields)."""

    def rec(m: Node) -> Fn:
        return compile_node(m, size, couplings, boundary, fixed_zero, stats)

    if n.kind == "num":
        v = n.value
        return lambda e, s: v
    if n.kind == "scalar":
        name = n.value
        return lambda e, s: e.scalars[name]
    if n.kind == "index":
        ids, ix = np.arange(1.0, size + 1)[:, None], n.value
        return lambda e, s: ids if s[ix] is None else ids[s[ix]]
    if n.kind == "elem":
        name, ix, k = n.value, n.idx, n.shift
        if ix is None:
            return lambda e, s: e.arrays[name][k - 1 : k]
        if k == 0:
            return lambda e, s: e.arrays[name] if s[ix] is None else e.arrays[name][s[ix]]
        raw = np.arange(size) + k
        outside = (raw < 0) | (raw >= size)
        take = raw % size if boundary == "periodic" else np.clip(raw, 0, size - 1)
        blank = boundary == "fixed" and name in fixed_zero

        def elem(e: Env, s: Sel):
            a = e.arrays[name][take]  # fancy indexing copies, so writing below is safe
            if blank:
                a[outside] = 0.0
            return a if s[ix] is None else a[s[ix]]

        return elem
    if n.kind == "neg":
        a = rec(n.args[0])
        return lambda e, s: np.negative(a(e, s))
    if n.kind == "op":
        f = _NPOP[n.value]
        a, b = (rec(x) for x in n.args)
        if n.value == "**" and n.args[1] == _num(2):
            return lambda e, s: np.square(a(e, s))
        return lambda e, s: f(a(e, s), b(e, s))
    if n.kind == "call":
        f, args = _NP[n.value], [rec(x) for x in n.args]
        return lambda e, s: f(*(a(e, s) for a in args))

    # reduce
    body, j, i = n.args[0], n.idx, n.outer

    def full(x: object) -> np.ndarray:  # one row per node, even if the value is the same for all
        x = np.asarray(x, dtype=float)
        if x.ndim < 2:
            x = x.reshape(1, -1)
        return np.broadcast_to(x, (size, x.shape[1])) if x.shape[0] == 1 else x

    if i is None or (n.coupling is None and i not in body.deps):  # one number: sum over the nodes
        f = rec(body)
        return lambda e, s: full(f(e, {**s, j: None})).sum(axis=0, keepdims=True)

    c = couplings[n.coupling] if n.coupling else None
    pairs = separate(body, i, j)
    if pairs is not None:
        fns = [(None if g == ONE else rec(g), rec(f)) for g, f in pairs]
        if stats is not None:
            stats.append(f"separated into {len(pairs)} product(s)")

        def product_sum(e: Env, s: Sel):
            sel, total = {i: None, j: None}, 0.0
            for g, f in fns:
                v = full(f(e, sel))
                v = c.apply(v) if c else v.sum(axis=0, keepdims=True)
                total = total + (v if g is None else g(e, sel) * v)
            return total

        return product_sum

    if c is not None:
        rows, cols, w = c.edges()
    else:
        rows, cols = (a.ravel() for a in np.indices((size, size)))
        w = np.ones(rows.size)
    if rows.size > MAX_PAIR_EVAL:
        raise ParseError(
            f"a sum over {rows.size} pairs cannot be split into products of an i part and a j part; "
            f"use fewer nodes (the limit is {MAX_PAIR_EVAL} pairs) or a sparse coupling"
        )
    if stats is not None:
        stats.append(f"evaluated on {rows.size} pairs")
    f, gather = rec(body), sps.csr_array((w, (rows, np.arange(rows.size))), shape=(size, rows.size))

    def edge_sum(e: Env, s: Sel):
        v = np.asarray(f(e, {i: rows, j: cols}), dtype=float)
        if v.ndim < 2 or v.shape[0] != rows.size:
            v = np.broadcast_to(v, (rows.size, v.shape[-1] if v.ndim == 2 else 1))
        return gather @ v

    return edge_sum


def neighbours(n: Node) -> tuple[set[int], set[str], bool]:
    """What an equation reads: index offsets, couplings, and whether it reads every node (dense Jacobian)."""
    shifts: set[int] = set()
    coup: set[str] = set()
    dense = False
    if n.kind == "elem":
        dense = n.idx is None
        shifts.add(n.shift)
    if n.kind == "reduce":
        if n.coupling:
            coup.add(n.coupling)
        else:
            dense = True
    for a in n.args:
        s, c, d = neighbours(a)
        if n.kind == "reduce" and n.coupling and s - {0}:
            d = True  # x[j+1] inside a coupled sum: pattern not tracked
        shifts, coup, dense = shifts | s, coup | c, dense or d
    return shifts, coup, dense


# ---- scalar expansion (small N) ----------------------------------------------------------


def expand(
    n: Node, bind: dict[str, int], symbol: Callable[[str, Optional[int]], sp.Expr], size: int,
    couplings: dict[str, Coupling], boundary: str, fixed_zero: frozenset[str],
) -> sp.Expr:
    """The expression for one node, all sums written out. `bind`: index name -> node (0-based).

    `symbol(name, node)` supplies the SymPy symbol or number for a parameter (node None) or array entry.
    """
    if size * size > MAX_EXPAND_TERMS:
        raise ParseError(f"writing out the sums for {size} nodes would give more than {MAX_EXPAND_TERMS} terms")

    def go(m: Node, b: dict[str, int]) -> sp.Expr:
        if m.kind == "num":
            return sp.Float(m.value)
        if m.kind == "scalar":
            return symbol(m.value, None)
        if m.kind == "index":
            return sp.Integer(b[m.value] + 1)
        if m.kind == "elem":
            if m.idx is None:
                return symbol(m.value, m.shift - 1)
            k = b[m.idx] + m.shift
            if not 0 <= k < size:
                if boundary == "periodic":
                    k %= size
                elif boundary == "fixed" and m.value in fixed_zero:
                    return sp.Integer(0)
                else:
                    k = min(max(k, 0), size - 1)
            return symbol(m.value, k)
        if m.kind == "neg":
            return -go(m.args[0], b)
        if m.kind == "op":
            x, y = (go(a, b) for a in m.args)
            return {"+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y, "/": lambda: x / y,
                    "**": lambda: x**y}[m.value]()
        if m.kind == "call":
            return ALLOWED_FUNCS[m.value][0](*(go(a, b) for a in m.args))
        if m.coupling:
            r, c, w = couplings[m.coupling].edges()
            here = r == b[m.outer]
            return sp.Add(*(sp.Float(wk) * go(m.args[0], {**b, m.idx: int(jk)}) for jk, wk in zip(c[here], w[here])))
        return sp.Add(*(go(m.args[0], {**b, m.idx: k}) for k in range(size)))

    return go(n, bind)
