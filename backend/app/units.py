"""Dimensional and unit-consistency check of a model spec.

Claude writes units as free text ("1/day", "mV", "individuals", "m/s^2"). This
module turns them into pint quantities, walks every expression of the spec the
same way the whitelist parser does (Python's ast, nothing is executed), works
out the units of each term, and checks the usual rules:

- terms that are added or compared have the same dimension (mismatch), and the
  same scale: 1/day + 1/hour has the right dimension but is wrong by 24
  (conversion);
- each right-hand side has the units of [state] / [time] (ODE, DDE, PDE, SDE
  drift), [state] (map), [state] / sqrt([time]) (SDE noise); H has units of
  [q][p] / [time]; boundary values and initial profiles match their field;
- arguments of exp, sin, ... are dimensionless; exponents are dimensionless;
- a check against the paper is in the units of what it measures (a period in
  time units, a frequency in 1/time, a front speed in length/time), and a paper
  value in ms against a simulation in s gets the conversion factor.

Everything it finds is a warning (UnitIssue). It never blocks a simulation and
never sends anything back to Claude: unit labels are often loose, and a model
can be right while its labels are not.

Units of time and space are taken from the spec when given; otherwise they are
inferred from the equations by solving for placeholder units (tplace, xplace):
in dS/dt = -beta*S*I with beta in 1/day, every term must equal [S]/T, so T = day.

Unit strings are cleaned up first (aliases, "per", unicode, generic words like
"time"), limited to a small character set and length, and only then handed to
pint, whose parser tokenises and evaluates units itself without Python's eval.
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable, Optional

from .schemas import ModelSpec, UnitIssue, UnitReport

MAX_ISSUES = 40
REL_TOL = 1e-6

# ---- registry ----------------------------------------------------------------------------

_DEFS = [
    "individual = [population]",  # counted things: people, cells, molecules
    # Generic dimension words ("time", "length"): right dimension, no fixed scale.
    "generic_time = second",
    "generic_length = meter",
    "generic_energy = joule",
    "generic_mass = kilogram",
    # Placeholders for unknown time / space units, solved for from the equations.
    "tplace = [tplace]",
    "xplace = [xplace]",
]
_REG: Any = None


def ureg() -> Any:
    global _REG
    if _REG is None:
        import pint

        reg = pint.UnitRegistry(autoconvert_offset_to_baseunit=True)
        for d in _DEFS:
            reg.define(d)
        _REG = reg
    return _REG


def Q(value: float = 1.0, units: str = "") -> Any:
    return ureg().Quantity(value, units)


# ---- parsing unit strings ------------------------------------------------------------------

_DIMLESS = {
    "", "-", "1", "none", "n/a", "dimensionless", "nondimensional", "non-dimensional", "unitless",
    "fraction", "ratio", "probability", "proportion", "dimensionless fraction", "dimensionless ratio",
    "normalized", "normalised", "pure number", "dimensionless number",
}
_ARBITRARY = {"a.u.", "au", "arb. units", "arb.", "arbitrary units", "arbitrary", "scaled", "various", "varies", "mixed"}
_COUNT = {
    "individual", "individuals", "people", "person", "persons", "cell", "cells", "host", "hosts", "animal",
    "animals", "organism", "organisms", "particle", "particles", "molecule", "molecules", "case", "cases",
    "death", "deaths", "infected", "prey", "predator", "predators", "bacteria", "virion", "virions",
    "copies", "copy", "agent", "agents", "plant", "plants", "insect", "insects", "fish", "bird", "birds",
}
_ONE = {
    "iteration", "iterations", "step", "steps", "generation", "generations", "cycle", "cycles", "spike",
    "spikes", "event", "events", "oscillation", "oscillations", "beat", "beats", "count", "counts",
    "dimensionless", "fraction", "unitless", "times",
    # Radians are dimensionless with scale 1; mapping them to 1 keeps "rad/s" = "1/s" and stops
    # pint from carrying a radian factor into inferred units (rad·s). Degrees stay degrees.
    "rad", "radian", "radians",
}
_GENERIC = {
    "time": "generic_time",
    "length": "generic_length",
    "distance": "generic_length",
    "energy": "generic_energy",
    "mass": "generic_mass",
}
_UNICODE = [
    ("·", "*"), ("×", "*"), ("−", "-"), ("–", "-"), ("⁻¹", "**-1"), ("⁻²", "**-2"), ("⁻³", "**-3"),
    ("²", "**2"), ("³", "**3"), ("µ", "u"), ("μ", "u"), ("°C", "delta_degC"), ("°F", "delta_degF"),
    ("°", "degree"), ("%", "percent"), ("^", "**"),
]
_SAFE = re.compile(r"^[A-Za-z0-9_ .*/()+\-]*$")
_TRAILING_NOTE = re.compile(r"\s+\([^()]*\)\s*$")  # "m/s (scaled)" -> "m/s"


@dataclass(frozen=True)
class Parsed:
    q: Any  # pint Quantity, or None
    why: str = ""  # why it could not be parsed


@lru_cache(maxsize=512)
def parse_units(text: Optional[str]) -> Parsed:
    if text is None:
        return Parsed(None, "no units given")
    s = text.strip()
    if len(s) > 80:
        return Parsed(None, "unit string too long")
    while _TRAILING_NOTE.search(s):
        s = _TRAILING_NOTE.sub("", s)
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()
    low = s.lower()
    if low in _DIMLESS:
        return Parsed(Q(1.0)) if text.strip() else Parsed(None, "no units given")
    if low in _ARBITRARY or "arbitrary" in low or "scaled" in low:
        return Parsed(None, "arbitrary or scaled units")
    for a, b in _UNICODE:
        s = s.replace(a, b)
    s = re.sub(r"(?i)^\s*per\s+", "1/", s)
    s = re.sub(r"(?i)\s+per\s+", "/", s)

    def word(m: re.Match) -> str:
        w = m.group(0)
        lw = w.lower()
        if lw in _COUNT:
            return "individual"
        if lw in _ONE:
            return "1"
        if lw in _GENERIC:
            return _GENERIC[lw]
        return w

    s = re.sub(r"[A-Za-z_]+", word, s)
    if not _SAFE.match(s):
        return Parsed(None, "unexpected characters")
    if re.search(r"\d{7,}", s) or re.search(r"\*\*\s*-?\s*\d{3,}", s):
        return Parsed(None, "number too large")
    try:
        val = ureg().parse_expression(s)
    except Exception:
        return Parsed(None, "not a unit pint knows")
    if not hasattr(val, "units"):
        val = Q(float(val))
    try:
        mag = float(val.magnitude)
    except Exception:
        return Parsed(None, "not a plain unit")
    if not math.isfinite(mag) or mag <= 0:
        return Parsed(None, "not a plain unit")
    return Parsed(val)


# ---- helpers on quantities ----------------------------------------------------------------

_PLACE_DIMS = {"T": "[tplace]", "X": "[xplace]"}
_PLACE_UNITS = {"T": "tplace", "X": "xplace"}


def place_exps(q: Any) -> dict[str, float]:
    d = q.dimensionality
    return {k: float(d.get(v, 0)) for k, v in _PLACE_DIMS.items()}


def resolved(q: Any) -> bool:
    return q is not None and all(e == 0 for e in place_exps(q).values())


def is_generic(q: Any) -> bool:
    return "generic_" in str(q.units)


def is_dimless(q: Any) -> bool:
    return bool(q.dimensionless)


def same_dim(a: Any, b: Any) -> bool:
    return a.dimensionality == b.dimensionality


def factor(a: Any, b: Any) -> float:
    """How many b one a is (a and b have the same dimension)."""
    return float((a / b).to("dimensionless").magnitude)


def scale_ok(a: Any, b: Any) -> bool:
    if is_generic(a) or is_generic(b):
        return True
    return abs(factor(a, b) - 1.0) <= REL_TOL


def fmt(q: Any) -> str:
    if q is None:
        return "unknown units"
    u = f"{q.units:~P}"
    for long, short in (("generic_time", "time"), ("generic_length", "length"),
                        ("generic_energy", "energy"), ("generic_mass", "mass")):
        u = u.replace(long, short)
    # pint's short forms that read badly on their own
    u = re.sub(r"\bd\b", "day", u)
    u = re.sub(r"\ba\b", "year", u)
    mag = float(q.magnitude)
    if not u:
        return "dimensionless" if abs(mag - 1) < 1e-12 else f"{mag:g} (dimensionless)"
    return u if abs(mag - 1) < 1e-12 else f"{mag:g} {u}"


def equals(a: Any, f: float, b: Any) -> str:
    """'1 h = 0.0416667 day', or for rates '1/h = 24/day'."""
    fa, fb = fmt(a), fmt(b)
    if fa.startswith("1/") and fb.startswith("1/"):
        return f"{fa} = {f:.6g}/{fb[2:]}"
    return f"1 {fa} = {f:.6g} {fb}"


def _short(node: ast.AST) -> str:
    try:
        s = ast.unparse(node)
    except Exception:
        s = "?"
    return s if len(s) <= 60 else s[:57] + "..."


def _tree(text: str) -> Optional[ast.AST]:
    try:
        return ast.parse(text.replace("^", "**"), mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return None


def _terms(node: ast.AST) -> list[ast.AST]:
    """Top-level terms of a sum or difference."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        return _terms(node.left) + _terms(node.right)
    return [node]


def _const(node: ast.AST) -> Optional[float]:
    """Value of an expression made only of numbers (exponents like 1/2 or -3)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in ("pi", "E"):
        return math.pi if node.id == "pi" else math.e
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _const(node.operand)
        return None if v is None else (-v if isinstance(node.op, ast.USub) else v)
    if isinstance(node, ast.BinOp):
        a, b = _const(node.left), _const(node.right)
        if a is None or b is None:
            return None
        try:
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, ast.Div):
                return a / b if b else None
            if isinstance(node.op, ast.Pow) and abs(b) <= 12 and abs(a) < 1e6:
                return a**b
        except (OverflowError, ValueError, ZeroDivisionError):
            return None
    return None


# ---- the expression walker -----------------------------------------------------------------


def _hidden_numbers(nodes: Iterable[ast.AST]) -> list[float]:
    """Literals that look like physical constants: 288, 0.0065, 11000. Small whole numbers, simple
    fractions (0.5, 1.5) and exponents are ordinary mathematics and are left out."""
    out: list[float] = []

    def walk(n: ast.AST) -> None:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            v = abs(float(n.value))
            if not (v <= 12 and (v * 8).is_integer()) and v not in out:
                out.append(v)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow):
            walk(n.left)
        elif isinstance(n, ast.Subscript):
            pass  # x[i+1], x[31]: a node number, not a physical constant
        else:
            for c in ast.iter_child_nodes(n):
                walk(c)

    for n in nodes:
        walk(n)
    return out


@dataclass
class V:
    q: Any  # Quantity or None (unknown)
    bare: bool = False  # a plain number (no symbols)
    value: Optional[float] = None


class Walker:
    """Works out units of expressions and records issues. silent=True for the inference pass."""

    def __init__(self, symbols: dict[str, Any], T: Any, silent: bool = False):
        self.symbols = symbols
        self.T = T
        self.silent = silent
        self.issues: list[UnitIssue] = []
        self.checked = 0
        self.unchecked = 0
        self.ratios: list[Any] = []  # term / expected, collected for inference
        self._seen: set[tuple[str, str]] = set()
        self.hidden: dict[str, list[float]] = {}  # place -> numbers that seem to carry units
        # Initial profiles, boundary values and histories often hide a scale inside a number
        # (exp(-200*(x-0.3)**2) means a width of 0.07 length units). There a mismatch is a note.
        self.soft = False

    # -- bookkeeping
    def issue(self, severity: str, where: str, message: str, suggestion: Optional[str] = None,
              nodes: Iterable[ast.AST] = ()) -> None:
        """nodes: the expressions behind a mismatch. If they contain numbers that look like physical
        constants, the mismatch proves nothing (the number may carry the missing units), so it is
        collected and reported once as "unnamed" instead."""
        if self.silent or (where, message) in self._seen or len(self.issues) >= MAX_ISSUES:
            return
        if severity == "mismatch" and not self.soft:
            numbers = _hidden_numbers(nodes)
            if numbers:
                self._seen.add((where, message))
                self.unchecked += 1
                self.hidden.setdefault(where, []).extend(n for n in numbers if n not in self.hidden.get(where, []))
                return
        if self.soft and severity == "mismatch":
            severity = "note"
            message += (" Profiles like this often carry units inside their numbers (a width, an amplitude); "
                        "if so, this is fine.")
        self._seen.add((where, message))
        self.issues.append(UnitIssue(severity=severity, where=where, message=message, suggestion=suggestion))

    def ok(self) -> None:
        if not self.silent:
            self.checked += 1

    def skip(self) -> None:
        if not self.silent:
            self.unchecked += 1

    # -- comparing two quantities that must agree
    def compare(self, a: V, b: Any, where: str, a_text: str, b_text: str, purpose: str = "sum",
                nodes: Iterable[ast.AST] = ()) -> None:
        """a is a term, b the units it must have. purpose 'sum' (added terms) or 'rhs' (required units)."""
        if a.q is None or b is None or not resolved(a.q) or not resolved(b):
            self.skip()
            return
        if a.bare:
            if not is_dimless(b) and a.value not in (None, 0.0) and not self.soft:
                self.issue(
                    "note", where,
                    f"'{a_text}' is a plain number next to a quantity in {fmt(b)}. If it stands for a value with "
                    "units, those units are not declared anywhere.",
                    "Make it a parameter with units so the check (and a slider) can see it.",
                )
            else:
                self.ok()
            return
        if not same_dim(a.q, b):
            if purpose == "rhs":
                msg = f"'{a_text}' has units {fmt(a.q)}, but {b_text} needs {fmt(b)}."
            else:
                msg = f"'{a_text}' has units {fmt(a.q)} but is added to '{b_text}' in {fmt(b)}; the dimensions differ."
            self.issue("mismatch", where, msg, "Check this term and the declared units of the symbols in it.", nodes)
            return
        if not scale_ok(a.q, b):
            f = factor(a.q, b)
            if purpose == "rhs":
                msg = (f"'{a_text}' is in {fmt(a.q)} but {b_text} is in {fmt(b)}: same dimension, different scale "
                       f"({equals(a.q, f, b)}). A conversion factor of {f:.6g} is missing.")
            else:
                msg = (f"'{a_text}' is in {fmt(a.q)} and '{b_text}' in {fmt(b)}; they are added as if equal, but "
                       f"{equals(a.q, f, b)}.")
            self.issue("conversion", where, msg,
                       "Convert the parameters so they share one unit (e.g. all rates per day).")
            return
        self.ok()

    # -- evaluation
    def ev(self, node: ast.AST, where: str) -> V:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return V(Q(1.0), True, float(node.value))
            return V(None)
        if isinstance(node, ast.Name):
            if node.id in self.symbols:
                return V(self.symbols[node.id])
            if node.id in ("pi", "E"):
                return V(Q(1.0), True, math.pi if node.id == "pi" else math.e)
            return V(None)
        if isinstance(node, ast.UnaryOp):
            v = self.ev(node.operand, where)
            neg = isinstance(node.op, ast.USub)
            return V(v.q, v.bare, (-v.value if neg else v.value) if v.value is not None else None)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Add, ast.Sub)):
                return self.sum(_terms(node), where)
            a, b = self.ev(node.left, where), self.ev(node.right, where)
            if isinstance(node.op, ast.Pow):
                return self.power(a, b, node, where)
            if a.q is None or b.q is None:
                return V(None)
            value = None
            if a.bare and b.bare and a.value is not None and b.value is not None:
                try:
                    value = a.value * b.value if isinstance(node.op, ast.Mult) else a.value / b.value
                except ZeroDivisionError:
                    value = None
            if isinstance(node.op, ast.Mult):
                return V(a.q * b.q, a.bare and b.bare, value)
            if isinstance(node.op, ast.Div):
                return V(a.q / b.q, a.bare and b.bare, value)
            return V(None)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            return V(self.symbols.get(node.value.id))  # theta[i], A[i,j]: units of the whole array
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self.call(node.func.id, node, where)
        return V(None)

    def sum(self, nodes: list[ast.AST], where: str) -> V:
        vals = [(n, self.ev(n, where)) for n in nodes]
        ref = next(((n, v) for n, v in vals if v.q is not None and not v.bare and resolved(v.q)), None)
        if ref is None:
            if all(v.bare for _, v in vals):
                total = sum(v.value or 0.0 for _, v in vals)
                return V(Q(1.0), True, total)
            known = [v for _, v in vals if v.q is not None and not v.bare]
            return V(known[0].q) if known else V(None)
        rn, rv = ref
        for n, v in vals:
            if n is rn:
                continue
            self.compare(v, rv.q, where, _short(n), _short(rn), "sum", (n, rn))
        return V(rv.q)

    def power(self, a: V, b: V, node: ast.BinOp, where: str) -> V:
        if b.q is not None and resolved(b.q) and not is_dimless(b.q):
            self.issue("mismatch", where, f"the exponent in '{_short(node)}' has units {fmt(b.q)}; exponents must be "
                       "dimensionless.")
        c = _const(node.right)
        if a.q is None:
            return V(None)
        if c is not None and abs(c) > 50:
            return V(Q(1.0)) if is_dimless(a.q) else V(None)
        if is_dimless(a.q):
            q = a.q**c if c is not None else Q(1.0)
            val = None
            if a.bare and c is not None and a.value is not None:
                try:
                    val = a.value**c
                except (OverflowError, ZeroDivisionError, ValueError):
                    val = None
            return V(q, a.bare and b.bare, val if isinstance(val, float) else None)
        if c is None:
            if resolved(a.q):
                self.issue("mismatch", where, f"'{_short(node)}' raises a quantity with units ({fmt(a.q)}) to a "
                           "power that is not a fixed number, so its units are undefined.",
                           "Divide the base by a reference value with the same units first.")
            return V(None)
        return V(a.q**c)

    def _dimless_arg(self, fn: str, v: V, node: ast.AST, where: str) -> None:
        if v.q is None or not resolved(v.q):
            self.skip()
            return
        if not is_dimless(v.q):
            if fn == "log":
                self.issue("note", where, f"log() of '{_short(node)}', which has units {fmt(v.q)}. That is only "
                           f"meaningful as log of a ratio to 1 {fmt(v.q)}.",
                           "Divide by a reference value with the same units, e.g. log(N/K).")
                return
            self.issue("mismatch", where, f"the argument of {fn}() is '{_short(node)}' with units {fmt(v.q)}; it "
                       "must be dimensionless.", nodes=(node,))
            return
        scale = float(v.q.to("dimensionless").magnitude)
        if abs(scale - 1) > REL_TOL and fn != "log":
            what = "in degrees" if abs(scale - math.pi / 180) < 1e-9 else f"scaled by {scale:.6g}"
            self.issue("note", where, f"the argument of {fn}() is {what} ({fmt(v.q)}); the solver applies {fn}() "
                       "to the plain number, so the factor is ignored." + (" sin, cos and tan expect radians."
                                                                           if fn in ("sin", "cos", "tan") else ""),
                       "Convert the angle to radians or include the factor in the equation.")
            return
        self.ok()

    def call(self, fn: str, node: ast.Call, where: str) -> V:
        args = node.args
        if fn in ("sum", "mean") and len(args) == 2 and isinstance(args[0], ast.Name):
            # A sum over nodes has the units of its terms; the summed index is a plain count.
            before = dict(self.symbols)
            self.symbols[args[0].id] = Q(1.0)
            try:
                return V(self.ev(args[1], where).q)
            finally:
                self.symbols = before
        if fn == "lag" and len(args) == 2:
            target = self.ev(args[0], where)
            tau = self.ev(args[1], where)
            self.compare(tau, self.T, where, _short(args[1]), "a delay (time units)", "rhs")
            return V(target.q)
        vals = [self.ev(a, where) for a in args]
        if fn in ("sin", "cos", "tan", "sinh", "cosh", "tanh", "exp", "asin", "acos", "atan", "log") and vals:
            self._dimless_arg(fn, vals[0], args[0], where)
            return V(Q(1.0))
        if fn == "sqrt" and vals:
            v = vals[0]
            return V(v.q**0.5 if v.q is not None else None)
        if fn in ("abs", "Abs") and vals:
            return V(vals[0].q)
        if fn in ("sign", "Heaviside"):
            return V(Q(1.0))
        if fn in ("min", "max", "Min", "Max", "atan2") and len(args) == 2:
            res = self.sum(list(args), where)
            return V(Q(1.0)) if fn == "atan2" else res
        return V(None)

    # -- requirements
    def require(self, text: str, expected: Any, where: str, need: str, soft: bool = False,
                consistency_only: bool = False) -> None:
        """Every top-level term of text must have the expected units.

        expected None means the required units are unknown (a state without units, time not known):
        the terms are counted as unchecked. consistency_only: there are no required units (an event
        condition), only the sums inside are checked.
        """
        node = _tree(text)
        if node is None:
            self.skip()
            return
        self.soft = soft
        try:
            if expected is None:
                self.ev(node, where)  # sums inside are still checked for consistency
                if not consistency_only:
                    for _ in _terms(node):
                        self.skip()
                return
            for term in _terms(node):
                v = self.ev(term, where)
                if v.q is not None and not v.bare and not soft:
                    try:
                        self.ratios.append(v.q / expected)
                    except Exception:
                        pass
                self.compare(v, expected, where, _short(term), need, "rhs", (term,))
        finally:
            self.soft = False

    def value(self, text: Optional[str], where: str) -> Any:
        if not text:
            return None
        node = _tree(text)
        return None if node is None else self.ev(node, where).q


# ---- inference of time / space units -----------------------------------------------------


def _agree(a: Any, b: Any) -> bool:
    return same_dim(a, b) and scale_ok(a, b)


def _pick(cands: list[Any], plausible: Iterable[dict]) -> tuple[Any, Any]:
    """(best plausible candidate, best implausible one if there was no plausible one)."""
    if not cands:
        return None, None
    good = [c for c in cands if dict(c.dimensionality) in list(plausible)]
    pool = good or cands
    best = max(pool, key=lambda c: sum(1 for d in cands if _agree(c, d)))
    return (best, None) if good else (None, best)


def infer(ratios: list[Any], known: dict[str, Any], implausible: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Solve term/expected = 1 for the placeholder units T and X, majority vote over terms.

    A solution that is not a time (for T) or a length (for X), such as time·K, is not used: it
    means some declared units are wrong. It is reported through `implausible`.
    """
    sol = dict(known)
    plaus = {"T": [{"[time]": 1}, {}], "X": [{"[length]": 1}, {}]}
    for _ in range(2):
        cands: dict[str, list[Any]] = {"T": [], "X": []}
        for r in ratios:
            try:
                for k, v in sol.items():
                    e = place_exps(r)[k]
                    if e and v is not None:
                        r = r / Q(1.0, _PLACE_UNITS[k]) ** e * v**e
                exps = place_exps(r)
                open_ = [k for k, e in exps.items() if e]
                if len(open_) != 1:
                    continue
                k = open_[0]
                rest = r / Q(1.0, _PLACE_UNITS[k]) ** exps[k]
                if not resolved(rest):
                    continue
                cands[k].append(rest ** (-1.0 / exps[k]))
            except Exception:
                continue
        for k in ("T", "X"):
            if sol.get(k) is None and cands[k]:
                best, odd = _pick(cands[k], plaus[k])
                sol[k] = best
                if odd is not None and implausible is not None:
                    implausible[k] = odd
    return sol


def _tidy(q: Any) -> Any:
    """Units with float exponents like m**1.0 back to m, keeping the scale."""
    try:
        return Q(float(q.magnitude), str(q.units))
    except Exception:
        return q


# ---- the check ---------------------------------------------------------------------------

_VALUE_METRICS = {"max", "min", "first_local_max", "final_value", "value_at", "equilibrium_value", "amplitude",
                  "time_average", "rms"}
_TIME_METRICS = {"time_of_max", "time_of_min", "time_of_first_local_max", "period", "mean_event_interval",
                 "first_event_time", "last_event_time"}
_RATE_METRICS = {"frequency", "angular_frequency", "spectral_peak", "growth_rate", "decay_rate", "event_rate", "lyapunov"}
_COUNT_METRICS = {"oscillation_count", "event_count", "orbit_period"}


class _Ctx:
    def __init__(self, spec: ModelSpec):
        self.spec = spec
        self.notes: list[UnitIssue] = []
        self.units: dict[str, Any] = {}
        g = spec.network
        for kind, items in (("node field", g.fields if g else []), ("node parameter", g.node_parameters if g else []),
                            ("coupling", g.couplings if g else []), ("observable", g.observables if g else []),
                            ("state", spec.state_variables), ("parameter", spec.parameters),
                            ("field", spec.pde.fields if spec.pde else [])):
            for it in items:
                p = parse_units(it.units)
                self.units[it.name] = p.q
                if p.q is None:
                    self.notes.append(UnitIssue(
                        severity="note", where=f"{kind} {it.name}",
                        message=(f"no units given for {it.name}" if p.why == "no units given" else
                                 f"units '{it.units}' of {it.name}: {p.why}") + "; terms with it are not checked.",
                        suggestion="Give its units (or 'dimensionless') in the spec.",
                    ))

    def symbols(self, T: Any, X: Any) -> dict[str, Any]:
        s = self.spec
        sym = dict(self.units)
        sym[s.independent_var] = T
        if s.pde:
            sym[s.pde.space_var] = X
            for f in s.pde.fields:
                u = self.units.get(f.name)
                sym[f"{f.name}_x"] = u / X if u is not None and X is not None else None
                sym[f"{f.name}_xx"] = u / X**2 if u is not None and X is not None else None
        if s.eigen:
            sym[s.eigen.space_var] = X
        if s.network:
            sym[s.network.index] = sym[s.network.size_name] = Q(1.0)
        return sym


def _run(ctx: _Ctx, T: Any, X: Any, silent: bool) -> tuple[Walker, Any]:
    """All requirements of the model. Returns the walker and, for eigenproblems, the eigenvalue units."""
    s = ctx.spec
    w = Walker(ctx.symbols(T, X), T, silent)
    t = s.independent_var
    u = ctx.units
    per_t = lambda q: q / T if q is not None and T is not None else None  # noqa: E731
    lam = None

    if s.kind in ("ode", "dde", "sde"):
        for eq in s.equations:
            w.require(eq.rhs, per_t(u.get(eq.state)), f"d{eq.state}/d{t}", f"d{eq.state}/d{t}")
        for z in s.noise:
            q = u.get(z.state)
            exp = q / T**0.5 if q is not None and T is not None else None
            w.require(z.rhs, exp, f"noise on {z.state}", f"the noise coefficient of {z.state} ([{z.state}]/√time)")
        for h in s.history:
            w.require(h.rhs, u.get(h.state), f"history of {h.state}", h.state, soft=True)
        for ev in s.events:
            w.require(ev.condition, None, f"event '{ev.name}' condition", "", consistency_only=True)
            for r in ev.reset:
                w.require(r.value, u.get(r.state), f"event '{ev.name}' reset of {r.state}", r.state)
    elif s.kind == "network" and s.network:
        g = s.network
        for eq in g.equations:
            d = f"d{eq.state}[{g.index}]/d{t}"
            w.require(eq.rhs, per_t(u.get(eq.state)), d, d)
        for what, items in (("initial value of", [(f.name, f.initial) for f in g.fields]),
                            ("values of", [(p.name, p.value) for p in g.node_parameters])):
            for name, v in items:
                for text in ([v.expr] if v.expr else [v.dist.a, v.dist.b] if v.dist else []):
                    w.require(text, u.get(name), f"{what} {name}", name, soft=True)
        for o in g.observables:
            w.require(o.expression, u.get(o.name), f"observable {o.name}", o.name)
    elif s.kind == "map":
        for eq in s.equations:
            w.require(eq.rhs, u.get(eq.state), f"{eq.state}[{t}+1]", eq.state)
    elif s.kind == "hamiltonian" and s.hamiltonian:
        actions = [(pr, u.get(pr.q) * u.get(pr.p)) for pr in s.hamiltonian.pairs
                   if u.get(pr.q) is not None and u.get(pr.p) is not None]
        if actions:
            pr0, a0 = actions[0]
            for pr, a in actions[1:]:
                w.compare(V(a), a0, "canonical pairs", f"{pr.q}·{pr.p}", f"{pr0.q}·{pr0.p}", "sum")
            w.require(s.hamiltonian.H, a0 / T if T is not None else None, "Hamiltonian H",
                      f"H ([{pr0.q}][{pr0.p}]/time)")
        else:
            w.require(s.hamiltonian.H, None, "Hamiltonian H", "")
    elif s.kind == "pde1d" and s.pde:
        for eq in s.pde.equations:
            w.require(eq.rhs, per_t(u.get(eq.field)), f"∂{eq.field}/∂{t}", f"∂{eq.field}/∂{t}")
        for f in s.pde.fields:
            fq = u.get(f.name)
            w.require(f.initial, fq, f"initial profile of {f.name}", f.name, soft=True)
            for side, bc in (("left", f.left), ("right", f.right)):
                if bc.type == "dirichlet":
                    w.require(bc.value, fq, f"{side} boundary of {f.name}", f.name, soft=True)
                elif bc.type == "neumann":
                    exp = fq / X if fq is not None and X is not None else None
                    w.require(bc.value, exp, f"{side} boundary of {f.name} (slope)", f"∂{f.name}/∂{s.pde.space_var}",
                              soft=True)
    elif s.kind == "eigen" and s.eigen:
        e = s.eigen
        sides = {}
        for label, terms in (("A", e.A), ("B", e.B)):
            full = []
            for term in terms:
                c = w.value(term.coef, f"eigenproblem coefficient of y^({term.order})")
                full.append((term, c / X**term.order if c is not None and X is not None else None))
            first = next(((tm, q) for tm, q in full if q is not None), None)
            if first:
                for tm, q in full:
                    if tm is first[0]:
                        continue
                    exp = first[1] * X**tm.order if X is not None else None
                    w.require(tm.coef, exp, f"eigenproblem side {label}",
                              f"the coefficient of y^({tm.order}) (to match the y^({first[0].order}) term)")
            sides[label] = first[1] if first else None
        if sides.get("A") is not None and sides.get("B") is not None:
            lam = sides["A"] / sides["B"]
    return w, lam


def _measured(w: Walker, spec: ModelSpec, vt: Any, T: Any, X: Any, lam: Any) -> tuple[Any, bool]:
    """Units of what a check measures; (units, known)."""
    m = vt.metric.value if vt.metric is not None else None
    if m is None:
        return None, False
    if m == "eigenvalue":
        if lam is None:
            return None, False
        w2 = Walker({**w.symbols, (spec.eigen.eigenvalue_name if spec.eigen else "lam"): lam}, T, silent=True)
        q = w2.value(vt.expression, "check") if vt.expression else lam
        return q, q is not None
    if m in _COUNT_METRICS:
        return Q(1.0), True
    if m in _TIME_METRICS:
        return T, T is not None
    if m in _RATE_METRICS:
        return (1 / T, True) if T is not None else (None, False)
    if m == "front_speed":
        return (X / T, True) if X is not None and T is not None else (None, False)
    if m in _VALUE_METRICS:
        q = Walker(w.symbols, T, silent=True).value(vt.expression, "check")
        if q is not None and getattr(vt, "statistic", None) == "variance":
            q = q**2
        return q, q is not None
    return None, False


def _check_value(w: Walker, where: str, declared: str, measured: Any, expected: Optional[float],
                 what: str, metric: Optional[str], expression: Optional[str] = None) -> None:
    if measured is None or not resolved(measured):
        w.skip()
        return
    p = parse_units(declared) if declared and declared.strip() else Parsed(None, "blank")
    if p.why == "blank":
        if is_dimless(measured):
            w.ok()
        else:
            w.issue("note", where, f"no units given for the paper's value; the simulation measures {what} in "
                    f"{fmt(measured)}, so the check assumes the paper uses the same units.",
                    f"Add units to the check (e.g. '{fmt(measured)}').")
        return
    if p.q is None:
        w.issue("note", where, f"units '{declared}' of the paper's value: {p.why}; not checked.")
        w.skip()
        return
    d = p.q
    if metric == "angular_frequency" and "hz" in declared.lower():
        w.issue("note", where, "the paper's value is in Hz (cycles per time) but the check measures an angular "
                "frequency (radians per time); they differ by 2π.", "Use metric 'frequency', or rad/s.")
    if metric == "frequency" and "rad" in declared.lower():
        w.issue("note", where, "the paper's value is in rad/time but the check measures cycles per time; they "
                "differ by 2π.", "Use metric 'angular_frequency'.")
    if not same_dim(d, measured):
        w.issue("mismatch", where, f"the check measures {what} in {fmt(measured)}, but the paper's value is in "
                f"{fmt(d)}; the dimensions differ.", "Check the metric, the expression, or the units of the check.",
                [n for n in [_tree(expression) if expression else None] if n is not None])
        return
    if not scale_ok(d, measured):
        f = factor(d, measured)
        conv = f" The paper's {expected:g} {fmt(d)} is {expected * f:.6g} {fmt(measured)}." if expected is not None else ""
        w.issue("conversion", where, f"the paper's value is in {fmt(d)} but the simulation measures {what} in "
                f"{fmt(measured)} ({equals(d, f, measured)}).{conv} As written, the check compares "
                "the numbers without converting.",
                f"Set the expected value to {expected * f:.6g} in {fmt(measured)}, or change the model's units."
                if expected is not None else "Convert one of them.")
        return
    w.ok()


def _check(spec: ModelSpec) -> UnitReport:
    if not spec.extractable:
        return UnitReport(status="unchecked")
    ctx = _Ctx(spec)
    info: list[UnitIssue] = []

    # Declared time and space units.
    T: Any = None
    X: Any = None
    t_inferred = x_inferred = False
    if spec.kind == "map":
        T = Q(1.0)  # iterations
    elif spec.kind != "eigen" and spec.time_units:
        p = parse_units(spec.time_units)
        T = p.q
        if p.q is None:
            info.append(UnitIssue(severity="note", where="time units",
                                  message=f"time units '{spec.time_units}': {p.why}; trying to infer them instead."))
    space_decl = spec.pde.space_units if spec.pde else spec.eigen.space_units if spec.eigen else None
    needs_x = spec.kind in ("pde1d", "eigen")
    if needs_x and space_decl:
        p = parse_units(space_decl)
        X = p.q
        if p.q is None:
            info.append(UnitIssue(severity="note", where="space units",
                                  message=f"space units '{space_decl}': {p.why}; trying to infer them instead."))

    # Infer what is missing from a silent pass with placeholders.
    need_t = T is None and spec.kind != "eigen"
    need_x = X is None and needs_x
    if need_t or need_x:
        w0, _ = _run(ctx, T if not need_t else Q(1.0, "tplace"), X if not need_x else Q(1.0, "xplace"), silent=True)
        odd: dict[str, Any] = {}
        sol = infer(w0.ratios, {"T": None if need_t else T, "X": None if need_x else X}, odd)
        for k, name, kind in (("T", "time", "a time"), ("X", "space", "a length")):
            if k in odd:
                info.append(UnitIssue(
                    severity="mismatch", where=f"{name} units",
                    message=f"the equations imply {name} units of {fmt(_tidy(odd[k]))}, which is not {kind}. The "
                    "declared units of some states or parameters are probably wrong.",
                    suggestion=f"Check the units of the rates and states, and set {name}_units explicitly.",
                ))
        if need_t and sol.get("T") is not None:
            T, t_inferred = _tidy(sol["T"]), True
        if need_x and sol.get("X") is not None:
            X, x_inferred = _tidy(sol["X"]), True
        if need_t:
            info.append(UnitIssue(
                severity="info", where="time units",
                message=(f"time units not declared; inferred as {fmt(T)} from the equations." if t_inferred else
                         "time units not declared and could not be inferred; checks that need them are skipped."),
                suggestion="Set time_units in the spec." if not t_inferred else None,
            ))
        if need_x:
            info.append(UnitIssue(
                severity="info", where="space units",
                message=(f"space units not declared; inferred as {fmt(X)} from the equations." if x_inferred else
                         "space units not declared and could not be inferred; checks that need them are skipped."),
                suggestion="Set space_units in the spec." if not x_inferred else None,
            ))
    Tq = T if T is not None else (None if spec.kind == "eigen" else Q(1.0, "tplace"))
    Xq = X if X is not None else (Q(1.0, "xplace") if needs_x else None)

    w, lam = _run(ctx, Tq, Xq, silent=False)

    # Checks against the paper.
    for i, vt in enumerate(spec.validation_targets):
        meas, known = _measured(w, spec, vt, Tq, Xq, lam)
        if not known:
            w.skip()
            continue
        what = vt.metric.value.replace("_", " ") if vt.metric else "it"
        _check_value(w, f"check '{vt.quantity}'", vt.units, meas, vt.expected_value, what,
                     vt.metric.value if vt.metric else None, vt.expression)
    for tc in spec.threshold_checks:
        _check_value(w, f"threshold '{tc.quantity}'", tc.units, ctx.units.get(tc.parameter), tc.expected_value,
                     f"the parameter {tc.parameter}", None)

    if w.hidden:
        # One cause, one issue: fold in the "plain number" notes from the same places.
        w.issues = [i for i in w.issues if not (i.where in w.hidden and "is a plain number next to" in i.message)]
        numbers = list(dict.fromkeys(n for ns in w.hidden.values() for n in ns))
        shown = ", ".join(f"{n:g}" for n in numbers[:8]) + (", ..." if len(numbers) > 8 else "")
        info.append(UnitIssue(
            severity="unnamed", where=", ".join(w.hidden),
            message=f"The units here cannot be checked, because the numbers {shown} are written straight into the "
            "expression and seem to carry units of their own. The equation may well be right.",
            suggestion="Make each one a parameter with its units (for example T0 = 288 K). Then the check, and a "
            "slider, can see it.",
        ))
    issues = info + ctx.notes + w.issues
    order = {"mismatch": 0, "conversion": 1, "unnamed": 2, "note": 3, "info": 4}
    issues.sort(key=lambda i: order[i.severity])
    known_units = [q for q in ctx.units.values() if q is not None]
    all_dimless = bool(known_units) and all(is_dimless(q) for q in known_units) and (T is None or is_dimless(T))
    bad = any(i.severity in ("mismatch", "conversion", "unnamed") for i in issues)
    status = "warnings" if bad else ("ok" if w.checked else "unchecked")
    return UnitReport(
        status=status,
        time_units=fmt(T) if T is not None else None,
        time_units_inferred=t_inferred,
        space_units=fmt(X) if X is not None else None,
        space_units_inferred=x_inferred,
        all_dimensionless=all_dimless,
        checked=w.checked,
        unchecked=w.unchecked,
        issues=issues[:MAX_ISSUES],
    )


def check_units(spec: ModelSpec) -> UnitReport:
    """Never raises: a failure of the checker itself becomes a note."""
    try:
        return _cached(spec.model_dump_json())
    except Exception as exc:  # the checker must never break a simulation
        return UnitReport(status="unchecked", issues=[
            UnitIssue(severity="info", where="units", message=f"the unit check could not run: {exc}")])


@lru_cache(maxsize=64)
def _cached(spec_json: str) -> UnitReport:
    return _check(ModelSpec.model_validate_json(spec_json))


def summary(report: UnitReport) -> Optional[str]:
    """One line for extraction warnings, or None if nothing to flag."""
    n_mis = sum(1 for i in report.issues if i.severity == "mismatch")
    n_conv = sum(1 for i in report.issues if i.severity == "conversion")
    unnamed = any(i.severity == "unnamed" for i in report.issues)
    if not (n_mis or n_conv or unnamed):
        return None
    parts = []
    if n_mis:
        parts.append(f"{n_mis} dimension mismatch{'es' if n_mis > 1 else ''}")
    if n_conv:
        parts.append(f"{n_conv} missing unit conversion{'s' if n_conv > 1 else ''}")
    if unnamed:
        parts.append("numbers in the equations that need names and units")
    return "unit check: " + " and ".join(parts) + " (see Checks, Units)"
