"""Find everything wrong with a spec at once, and say it in few words Claude can act on.

Pydantic stops at the first cross-field problem, and the parser at the first bad equation. With two
retries, every hidden error would cost one. So the raw spec is also scanned expression by expression,
even when the schema already failed. One line per error:

    where | what was sent | what is wrong | what to do
"""

from __future__ import annotations

import copy
import difflib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from pydantic import ValidationError

from .parser import ALLOWED_CONSTANTS, ALLOWED_FUNCS, ParseError, make_symbols, parse_equation
from .schemas import IDENT_RE, ModelSpec

MAX_LINES = 8
MAX_GOT = 70
MAX_EDITS = 30


@dataclass(frozen=True)
class SpecError:
    path: str
    got: str
    problem: str
    fix: str

    def line(self) -> str:
        return " | ".join((self.path, self.got or "-", self.problem, self.fix))


def path_text(loc: Iterable[Any]) -> str:
    """('equations', 0, 'rhs') -> 'equations[0].rhs', the form patches use too."""
    out = ""
    for p in loc:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out or "(whole spec)"


def _short(v: Any) -> str:
    s = v if isinstance(v, str) else json.dumps(v, default=str, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= MAX_GOT else s[: MAX_GOT - 3] + "..."


# ---- parser problems -----------------------------------------------------------------------


def _explain(message: str, names: list[str]) -> tuple[str, str]:
    """(problem, fix) for a ParseError message."""
    m = re.search(r"unknown symbol '(\w+)'", message)
    if m:
        name = m[1]
        if re.fullmatch(r"\w+_x{3,}", name) or re.fullmatch(r"\w+_(y|yy|xy|xt)", name):
            what = "space derivatives above 2nd order" if name.endswith("xxx") else "derivatives in y or mixed derivatives"
            return (f"{what} ('{name}') are not supported",
                    "if the model cannot do without it, set extractable=false with this as the reason")
        near = difflib.get_close_matches(name, names, n=1, cutoff=0.6)
        hint = f"did you mean '{near[0]}'? Otherwise add" if near else "add"
        return f"unknown symbol '{name}'", f"{hint} '{name}' to parameters with its value and units"
    m = re.search(r"function '(\w+)' is not allowed", message)
    if m:
        return f"function '{m[1]}' is not allowed", "rewrite it with: " + ", ".join(sorted(ALLOWED_FUNCS))
    if "syntax error" in message:
        detail = re.search(r"syntax error[^:]*: (.*?)(?: in '|$)", message)
        return f"syntax error: {detail[1] if detail else 'cannot be read'}", "send the complete expression again"
    if "lag()" in message:
        return message, "write lag(state, delay) with a constant delay, and kind 'dde'"
    return message, "use only numbers, declared names, + - * / **, parentheses and the allowed functions"


def _names(raw: dict, key: str) -> tuple[list[str], bool]:
    """Names declared in a list of the raw spec, and whether every entry had a usable one."""
    items = raw.get(key)
    if not isinstance(items, list):
        return [], items is None
    good = [i["name"] for i in items if isinstance(i, dict) and isinstance(i.get("name"), str) and IDENT_RE.match(i["name"])]
    return good, len(good) == len(items)


def _get(raw: Any, *path: Any) -> Any:
    for p in path:
        try:
            raw = raw[p]
        except (KeyError, IndexError, TypeError):
            return None
    return raw


def _expressions(raw: dict) -> Iterable[tuple[tuple, Any, str, bool]]:
    """(path, text, which names it may use, whether it is only a check) for every expression."""
    kind = raw.get("kind", "ode")

    def each(root: tuple, field: str, scope: str, soft: bool = False):
        for i, item in enumerate(_get(raw, *root) or []):
            if isinstance(item, dict) and item.get(field) is not None:
                yield (*root, i, field), item[field], scope, soft

    if kind in ("ode", "dde", "sde", "map"):
        yield from each(("equations",), "rhs", "model")
        yield from each(("noise",), "rhs", "model")
        yield from each(("history",), "rhs", "params")
        yield from each(("events",), "condition", "model")
        for i, ev in enumerate(raw.get("events") or []):
            yield from each(("events", i, "reset"), "value", "model")
    elif kind == "hamiltonian":
        if _get(raw, "hamiltonian", "H") is not None:
            yield ("hamiltonian", "H"), raw["hamiltonian"]["H"], "model", False
    elif kind == "pde1d":
        yield from each(("pde", "equations"), "rhs", "pde")
        yield from each(("pde", "fields"), "initial", "space")
    elif kind == "eigen":
        for side in ("A", "B"):
            yield from each(("eigen", side), "coef", "space")
    elif kind == "network":
        yield from each(("network", "equations"), "rhs", "node")
        yield from each(("network", "observables"), "expression", "nodes")
    checks = {"pde1d": "pde", "eigen": "", "network": "observables"}.get(kind, "model")
    if checks:
        yield from each(("validation_targets",), "expression", checks, True)
        yield from each(("conserved",), "expression", checks, True)
        yield from each(("reference_curves",), "expression", checks, True)
        for i, _ in enumerate(raw.get("threshold_checks") or []):
            e = _get(raw, "threshold_checks", i, "measure", "expression")
            if e is not None:
                yield ("threshold_checks", i, "measure", "expression"), e, checks, True


def scan_expressions(raw: dict) -> tuple[list[SpecError], list[SpecError]]:
    """(errors in the model, errors only in its checks). Works on a spec that failed the schema."""
    if raw.get("extractable") is False:
        return [], []
    kind = raw.get("kind", "ode")
    t = raw.get("independent_var") or "t"
    params, ok_p = _names(raw, "parameters")
    states, ok_s = _names(raw, "state_variables")
    fields, ok_f = _names(raw.get("pde") or {}, "fields")
    net = raw.get("network") if isinstance(raw.get("network"), dict) else {}
    net_names = {k: _names(net, k) for k in ("fields", "node_parameters", "couplings", "observables")}
    if _get(net, "couplings"):
        net_names["couplings"] = ([c.get("name", "A") for c in net["couplings"] if isinstance(c, dict)], True)
    space = _get(raw, "pde", "space_var") or _get(raw, "eigen", "space_var") or "x"
    # With a nameless entry the list of names is incomplete, and "unknown symbol" could be wrong.
    complete = ok_p and ok_s and ok_f and all(ok for _, ok in net_names.values())
    scopes = {
        "model": [t, *states, *params],
        "params": [t, *params],
        "space": [space, *params],
        "pde": [t, space, *params, *(f + d for f in fields for d in ("", "_x", "_xx"))],
        "observables": [t, *params, *net_names["observables"][0]],
    }

    def parse(text: Any, scope: str) -> None:
        if not isinstance(text, str):
            return  # the schema reports it
        if scope in ("node", "nodes"):
            from .network_parser import Names, parse_indexed

            size = net.get("size") if isinstance(net.get("size"), int) else 2
            parse_indexed(text, Names(frozenset([t, *params]), frozenset(net_names["fields"][0] + net_names["node_parameters"][0]),
                                      frozenset(net_names["couplings"][0]), size, net.get("size_name") or "N"),
                          (net.get("index") or "i") if scope == "node" else None)
        else:
            lags = {"lag_states": set(states), "lags": {}} if kind == "dde" else {}
            parse_equation(text, make_symbols(scopes[scope]), **lags)

    hard, soft = [], []
    for path, text, scope, is_check in _expressions(raw):
        try:
            parse(text, scope)
        except ParseError as exc:
            message = str(exc)
            if "unknown symbol" in message and not complete:
                continue
            names = scopes.get(scope, [t, *params, *net_names["fields"][0], *net_names["node_parameters"][0]])
            problem, fix = _explain(message, names + list(ALLOWED_CONSTANTS))
            (soft if is_check else hard).append(SpecError(path_text(path), _short(text), problem, fix))

    if kind in ("ode", "dde", "sde", "map") and ok_s and isinstance(raw.get("equations"), list):
        have = [e.get("state") for e in raw["equations"] if isinstance(e, dict)]
        for s in states:
            if s not in have:
                hard.append(SpecError("equations", "-", f"no equation for state '{s}'",
                                      f"add {{\"state\": \"{s}\", \"rhs\": ...}}, or make '{s}' a parameter if it is constant"))
    return hard, soft


# ---- schema problems -----------------------------------------------------------------------

_FIXES = [
    (r"min <= default <= max", "change min or max so the paper's value lies between them"),
    (r"tolerance", "keep the paper's precision, or add tolerance_reason"),
    (r"valid name|reserved|keyword", "use letters, digits and _ only, and rename it in every equation"),
    (r"duplicate names|used twice", "give each one its own name"),
]


def _schema_errors(exc: ValidationError) -> list[SpecError]:
    out = []
    for err in exc.errors():
        msg = err["msg"].removeprefix("Value error, ")
        path = path_text(err["loc"])
        if err["type"] == "missing":
            out.append(SpecError(path, "-", "missing", "add it" + (
                "; if the paper gives no value, choose one and list it in assumptions" if "initial" in path or "default" in path else "")))
            continue
        fix = next((f for pattern, f in _FIXES if re.search(pattern, msg)), "correct it")
        got = "" if isinstance(err.get("input"), (dict, list)) else _short(err.get("input"))
        out.append(SpecError(path, got, msg, fix))
    return out


def find_errors(raw: Any) -> tuple[Optional[ModelSpec], list[SpecError], list[SpecError]]:
    """(the spec if it is valid, errors, problems only in checks)."""
    if not isinstance(raw, dict):
        return None, [SpecError("(whole spec)", _short(raw), "not a JSON object", "send the full spec")], []
    spec, schema = None, []
    try:
        spec = ModelSpec.model_validate(raw)
    except ValidationError as exc:
        schema = _schema_errors(exc)
    except (TypeError, AttributeError, RecursionError) as exc:
        schema = [SpecError("(whole spec)", "-", f"cannot be read ({type(exc).__name__})", "send the full spec")]
    try:
        hard, soft = scan_expressions(raw)
    except (TypeError, AttributeError, ValueError):
        hard, soft = [], []  # too malformed to scan; the schema errors say so
    # A cross-field rule can report the same thing as the scan, without saying where.
    said = [re.sub(r"\W+", " ", h.problem.split("(")[0]).strip() for h in hard]
    schema = [e for e in schema if not (
        e.path == "(whole spec)" and hard
        and any(s and s in re.sub(r"\W+", " ", e.problem) for s in said)
    ) and not (e.path == "(whole spec)" and "no equation for states" in e.problem and any("no equation for" in h.problem for h in hard))]
    errors = schema + hard
    return (spec if not errors else None), errors, soft


def error_text(errors: list[SpecError]) -> str:
    lines = [e.line() for e in errors[:MAX_LINES]]
    if len(errors) > MAX_LINES:
        lines.append(f"... and {len(errors) - MAX_LINES} more")
    return "\n".join(lines)


# ---- patches -------------------------------------------------------------------------------

_STEP = re.compile(r"([A-Za-z_]\w*)|\[(\d+)\]")


def _steps(path: str) -> list[Any]:
    steps: list[Any] = []
    pos = 0
    while pos < len(path):
        if path[pos] == "." and steps:
            pos += 1
        m = _STEP.match(path, pos)
        if not m:
            raise ValueError(f"'{_short(path)}' is not a path like equations[0].rhs")
        steps.append(m[1] if m[1] is not None else int(m[2]))
        pos = m.end()
    if not steps:
        raise ValueError("a path is empty")
    return steps


def apply_patch(raw: dict, edits: Any) -> dict:
    """The spec with each edit made. Values are plain data; the result goes through every check again.

    [{"path": "equations[1].rhs", "value": "..."}] sets a value. An index one past the end of a list adds
    an entry. "remove": true takes an entry or field out.
    """
    if not isinstance(edits, list) or len(edits) > MAX_EDITS:
        raise ValueError(f"edits must be a list of at most {MAX_EDITS} entries")
    out = copy.deepcopy(raw)
    removals = []
    for e in edits:
        if not isinstance(e, dict) or not isinstance(e.get("path"), str):
            raise ValueError("each edit needs a path")
        steps = _steps(e["path"])
        node: Any = out
        for i, s in enumerate(steps[:-1]):
            try:
                node = node[s]
            except (KeyError, IndexError, TypeError):
                raise ValueError(f"'{e['path']}': there is nothing at '{path_text(steps[: i + 1])}'") from None
        last = steps[-1]
        if isinstance(node, list) != isinstance(last, int) or not isinstance(node, (list, dict)):
            raise ValueError(f"'{e['path']}' does not fit the spec")
        if e.get("remove") is True:
            removals.append((node, last))
        elif "value" not in e:
            raise ValueError(f"'{e['path']}' has no value")
        elif isinstance(last, int) and last == len(node):
            node.append(copy.deepcopy(e["value"]))
        elif isinstance(last, int) and last > len(node):
            raise ValueError(f"'{e['path']}': the list has only {len(node)} entries")
        else:
            node[last] = copy.deepcopy(e["value"])
    # Last, and from the end, so an earlier index still means what Claude saw.
    for node, last in sorted(removals, key=lambda r: r[1] if isinstance(r[1], int) else -1, reverse=True):
        if isinstance(node, dict):
            node.pop(last, None)
        elif last < len(node):
            node.pop(last)
    return out
