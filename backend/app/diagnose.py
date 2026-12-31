"""Why might a check fail? Tests a fixed list of reasons by running the model again.

Order: moved sliders, our own solver, rounding of the printed parameters, the starting values, the paper's
own numerical method. Rules:
- The check stays failed. A test can say "can explain", never "caused by": finding values that would work
  does not show that the paper used them.
- Every sentence comes from a template filled with computed numbers. Claude is not asked.
- At most MAX_RUNS runs and BUDGET_S seconds, in the worker pool the sweeps use.
"""

from __future__ import annotations

import math
import re
import time
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from itertools import combinations
from typing import Optional

import numpy as np
from scipy.optimize import linprog

from .schemas import MAX_POINTS, Diagnosis, DiagnosisTest, ModelSpec

MAX_RUNS = 100
BUDGET_S = 40.0
RUN_TIMEOUT_S = 25.0  # a more precise run may take longer than the 10 s a slider move gets
TIGHTER = 1000.0
TIGHTER_PDE = 100.0  # on top of the finer grid
ASSUMED_SPREAD = 0.10
MARGIN = 0.98  # aim just inside the tolerance and just inside the rounding interval
TITLES = {
    "sliders": "Moved sliders",
    "solver": "The app's solver",
    "rounding": "Rounding of the paper's parameters",
    "start": "Starting values",
    "method": "The paper's own method",
}


# ---------- printed numbers ---------------------------------------------------------

_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")


def half_unit(printed: Optional[str], value: float) -> Optional[float]:
    """Half a unit of the last printed digit: '0.70' -> 0.005. None if the text is not a plain number, is not
    this value (converted units, an edited default), or is a small whole number, which is a choice far more
    often than a rounded measurement: reading l = 2 as 2 ± 0.5 would explain almost anything."""
    if not printed or value == 0:
        return None
    text = printed.strip().replace("−", "-").replace(",", "").translate(_SUPERSCRIPT)
    text = re.sub(r"\s*(?:x|×|\*|·)\s*10\s*(?:\^|\*\*)?\s*\{?([-+]?\d+)\}?$", r"e\1", text)
    m = re.fullmatch(r"([-+]?(?:\d+\.?\d*|\.\d+))(?:[eE]([-+]?\d+))?", text)
    if not m:
        return None
    decimals = len(m[1].split(".")[1]) if "." in m[1] else 0
    exp = int(m[2] or 0)
    h = 0.5 * 10.0 ** (exp - decimals)
    if abs(float(text) - value) > 1e-6 * abs(value):
        return None
    if decimals == 0 and not exp and abs(value) < 10:
        return None
    return h


_NUMBER = re.compile(r"(?<![\w.])[-−+]?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[x×·]\s*10\s*\^?\s*[-−+]?\d+|[eE][-+]?\d+)?")


def printed_text(item, value: float) -> Optional[str]:
    """The number as printed: what Claude copied, else the same number inside the quote it gave as the source."""
    if half_unit(item.printed_value, value):
        return item.printed_value.strip()
    quote = item.citation.quote_snippet if item.citation else None
    found = [m.group().strip() for m in _NUMBER.finditer(quote or "")]
    usable = [(half_unit(t, value), t) for t in found]
    return min(((h, t) for h, t in usable if h), default=(0, None))[1]  # the most precise one


@dataclass(frozen=True)
class Knob:
    """One value to vary: `value` ± `half`."""

    name: str
    value: float
    half: float
    kind: str  # "param" or "initial"
    printed: Optional[str]  # None: assumed, not printed
    chosen: bool = False  # marked as an exact, chosen value

    def at(self, u: float) -> float:
        return self.value + u * self.half


def rounded_params(spec: ModelSpec) -> list[Knob]:
    out = []
    for p in spec.parameters:
        text = printed_text(p, p.default)
        # "Taken to be 0.7" can be a choice or a rounded value, and the label is a judgement by Claude. So a value
        # marked exact is still tested if it has decimals, but only after the others and with an "if" in the
        # answer. Whole numbers marked exact (sigma = 10) stay fixed.
        if text and not (p.exact and "." not in text):
            out.append(Knob(p.name, p.default, half_unit(text, p.default), "param", text, bool(p.exact)))
    return out


def _is_assumed(spec: ModelSpec, s) -> bool:
    """The starting value is listed as an assumption: by the state's name, or by a word of its description."""
    words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", s.description)} - {"initial", "value", "values", "number", "state"}
    for a in spec.assumptions:
        t = a.target
        if not re.search(r"\binitial|\bstart|\(0\)|\bat t ?= ?0", t, re.I):
            continue
        if re.search(rf"(?<!\w){re.escape(s.name)}(?:_?0)?(?!\w)", t) or words & {w.lower() for w in re.findall(r"[A-Za-z]{4,}", t)}:
            return True
    return False


def start_values(spec: ModelSpec) -> tuple[list[Knob], list[str]]:
    """What to vary, and the assumed values that are zero (10% of nothing is nothing)."""
    out, zero = [], []
    for s in spec.state_variables:
        text = printed_text(s, s.initial_value)
        if text or s.printed_value:
            if text and not s.exact:
                out.append(Knob(s.name, s.initial_value, half_unit(text, s.initial_value), "initial", text))
        elif _is_assumed(spec, s):
            if s.initial_value == 0:
                zero.append(s.name)
            else:
                out.append(Knob(s.name, s.initial_value, ASSUMED_SPREAD * abs(s.initial_value), "initial", None))
    return out, zero


# ---------- running -----------------------------------------------------------------

def run_one(spec_json: dict, run: dict) -> dict:
    """One simulation, measured by every check. Runs in a worker process."""
    from .analysis import analyze
    from .integrate import Override, using
    from . import solver
    from .chaos import assess
    from .solver import SimulationError, simulate
    from .validation import compare_curves, validate

    spec = ModelSpec.model_validate(spec_json)
    if run.get("n_grid"):
        part = "pde" if spec.kind == "pde1d" else "eigen"
        # model_copy skips validation, so a grid above the normal limit is allowed here on purpose.
        spec = spec.model_copy(update={part: getattr(spec, part).model_copy(update={"n_grid": run["n_grid"]})})
    if run.get("scheme") and spec.kind == "hamiltonian":
        spec = spec.model_copy(update={"kind": "ode", "hamiltonian": None})  # its equations are already derived
    usual = solver.SOLVE_TIMEOUT_S
    solver.SOLVE_TIMEOUT_S = max(usual, RUN_TIMEOUT_S)  # this process does one run at a time
    try:
        with using(Override(run.get("tighter", 1.0), run.get("scheme"), run.get("step"))):
            r = simulate(spec, params=run.get("params"), initial=run.get("initial"), t_end=run.get("t_end"),
                         n_points=run.get("n_points"))
        need = any(t.metric == "equilibrium_value" for t in spec.validation_targets)
        checks = validate(spec, r, analyze(spec, r.params_used, r) if need else None, assess(spec, r) if run.get("chaos") else None)
    except (SimulationError, ValueError, ArithmeticError) as exc:
        return {"error": str(exc)}
    finally:
        solver.SOLVE_TIMEOUT_S = usual
    for i in run.get("skip", []):
        checks[i].counted = False
    return {
        "late": [i for i, c in enumerate(checks) if not c.comparable],
        # A check that does not count (a figure value, a number without a source) must not steer the search.
        "computed": [c.computed if c.checkable and c.counted else None for c in checks],
        "passed": [c.passed if c.checkable and c.counted else None for c in checks],
        "expected": [c.expected for c in checks],
        "tol": [None if c.tolerance is None else c.tolerance * (abs(c.expected) if c.error_kind == "relative" else 1.0) for c in checks],
        "tables": [c.passed for c in compare_curves(spec, r) if c.is_check and c.checkable],
    }


class _Stop(Exception):
    """Out of time or runs."""


class Runner:
    def __init__(self, spec: ModelSpec):
        self.spec_json = spec.model_dump()
        self.deadline = time.monotonic() + BUDGET_S
        self.runs = 0
        self.skip: list[int] = []  # late values of a chaotic run: found once, then left out of every run

    def __call__(self, runs: list[dict]) -> list[dict]:
        from .sweep import pool

        if self.runs + len(runs) > MAX_RUNS:
            raise _Stop(f"stopped at the limit of {MAX_RUNS} runs")
        self.runs += len(runs)
        futs = [pool().submit(run_one, self.spec_json, {"skip": self.skip, **r}) for r in runs]
        try:
            return [f.result(timeout=max(0.01, self.deadline - time.monotonic())) for f in futs]
        except FutureTimeout:
            for f in futs:
                f.cancel()
            raise _Stop(f"stopped after {BUDGET_S:g} s") from None


# ---------- searching the box of allowed values ---------------------------------------

def _overrides(knobs: list[Knob], values: dict[str, float]) -> dict:
    return {
        "params": {k.name: values[k.name] for k in knobs if k.kind == "param" and k.name in values},
        "initial": {k.name: values[k.name] for k in knobs if k.kind == "initial" and k.name in values},
    }


def _solve(c0: np.ndarray, S: np.ndarray, expected: np.ndarray, tol: np.ndarray) -> Optional[np.ndarray]:
    """The smallest move u (in rounding widths, |u| <= 1) that brings every listed check inside its tolerance,
    if the checks respond in straight lines. Prefers moving few values, because that is the simplest story."""
    n = S.shape[1]
    room = MARGIN * tol
    A = np.vstack([S, -S])
    b = np.concatenate([expected + room - c0, c0 - expected + room])
    scale = np.concatenate([tol, tol])
    A, b = A / scale[:, None], b / scale
    res = linprog(np.ones(2 * n), A_ub=np.hstack([A, -A]), b_ub=b, bounds=[(0, MARGIN)] * (2 * n), method="highs")
    return res.x[:n] - res.x[n:] if res.status == 0 else None


def _fewest(c0: np.ndarray, S: np.ndarray, expected: np.ndarray, tol: np.ndarray) -> Optional[np.ndarray]:
    """As _solve, but first with one value, then with two, then with all: one moved value is a far stronger
    explanation than three."""
    n = S.shape[1]
    for size in (1, 2):
        best = None
        for idx in combinations(range(n), size) if size < n else ():
            u = _solve(c0, S[:, idx], expected, tol)
            if u is not None and (best is None or np.abs(u).sum() < np.abs(best).sum()):
                best = np.zeros(n)
                best[list(idx)] = u
        if best is not None:
            return best
    return _solve(c0, S, expected, tol)


def _good(r: dict, check: int, base: dict) -> tuple[bool, bool, bool]:
    """(this check passes, and nothing that passed before broke, and everything passes)."""
    if r.get("error") or not r["passed"][check]:
        return False, False, False
    now, was = [*r["passed"], *r["tables"]], [*base["passed"], *base["tables"]]
    keeps = len(now) == len(was) and all(n or not w for n, w in zip(now, was))
    return True, keeps, keeps and all(x is not False for x in now)


def search(run: Runner, knobs: list[Knob], check: int, base: dict) -> dict:
    """Is there a set of allowed values at which the check passes? Returns range, witness and what else passes."""
    ends = run([_overrides(knobs, {k.name: k.at(s * MARGIN)}) for k in knobs for s in (-1, 1)])
    seen = [base["computed"][check]]
    rows = [i for i, c in enumerate(base["computed"]) if c is not None]
    S = np.zeros((len(base["computed"]), len(knobs)))
    for j in range(len(knobs)):
        lo, hi = ends[2 * j], ends[2 * j + 1]
        for r in (lo, hi):
            if not r.get("error") and r["computed"][check] is not None:
                seen.append(r["computed"][check])
        for i in rows:
            a, b = (None if r.get("error") else r["computed"][i] for r in (lo, hi))
            c = base["computed"][i]
            if a is not None and b is not None:
                S[i, j] = (b - a) / (2 * MARGIN)
            elif a is not None or b is not None:
                S[i, j] = ((c - a) if a is not None else (b - c)) / MARGIN

    # The two corners that move this check furthest.
    way = np.where(S[check] >= 0, 1.0, -1.0) * MARGIN
    corners = run([_overrides(knobs, {k.name: k.at(s * w) for k, w in zip(knobs, way)}) for s in (-1, 1)]) if len(knobs) > 1 else []
    seen += [r["computed"][check] for r in corners if not r.get("error") and r["computed"][check] is not None]

    exp = np.array([np.nan if e is None else e for e in base["expected"]], dtype=float)
    tol = np.array([np.nan if t is None else max(t, 1e-300) for t in base["tol"]], dtype=float)
    keep = [i for i in rows if i == check or base["passed"][i]]
    goals = [rows, keep, [check]]
    best: Optional[tuple[int, dict, dict]] = None  # rank (2: all pass, 1: nothing breaks, 0: only this one), values, result

    def consider(values: dict, r: dict) -> int:
        nonlocal best
        here, keeps, every = _good(r, check, base)
        rank = 2 if every else 1 if keeps else 0 if here else -1
        if not r.get("error") and r["computed"][check] is not None:
            seen.append(r["computed"][check])
        if rank >= 0 and (best is None or rank > best[0]):
            best = (rank, values, r)
        return rank

    for level, goal in enumerate(goals):
        if best is not None and best[0] >= 2 - level:
            break
        if level and goal == goals[level - 1]:
            continue
        # The response is not quite straight: correct the prediction with the true run and solve again.
        c0 = np.array([np.nan if c is None else c for c in base["computed"]], dtype=float)
        for _ in range(4):
            u = _fewest(c0[goal], S[goal], exp[goal], tol[goal])
            if u is None:
                break
            values = {k.name: k.at(x) for k, x in zip(knobs, u) if abs(x) > 1e-3}
            r = run([_overrides(knobs, values)])[0]
            if consider(values, r) >= 2 - level or r.get("error") or any(r["computed"][i] is None for i in goal):
                break
            c0[goal] = [r["computed"][i] for i in goal] - S[goal] @ u

    if best is not None and best[1]:
        # Shorter numbers read better: 0.67, not 0.669812. Keep them only if they do as well.
        tries = []
        for digits in (1, 2, 3):
            v = {}
            for k in knobs:
                if k.name in best[1]:
                    unit = 2 * k.half if k.printed else 0.1 * abs(k.value)
                    x = round(best[1][k.name], digits - math.floor(math.log10(unit) + 1e-9))
                    v[k.name] = x if abs(x - k.value) <= MARGIN * k.half else best[1][k.name]
            tries.append(v)
        for v, r in zip(tries, run([_overrides(knobs, v) for v in tries])):
            here, keeps, every = _good(r, check, base)
            if (2 if every else 1 if keeps else 0 if here else -1) >= best[0]:
                best = (best[0], v, r)
                break
    vals = [v for v in seen if v is not None and math.isfinite(v)]
    return {"low": min(vals), "high": max(vals), "best": best}


# ---------- sentences -----------------------------------------------------------------

def _n(x: float) -> str:
    return f"{x:.6g}"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _count(r: dict) -> int:
    return sum(p is not None for p in r["passed"]) + len(r["tables"])


def _search_test(id_: str, knobs: list[Knob], found: dict, base: dict, check: int, runs: int, extra: str) -> DiagnosisTest:
    lo, hi, best = found["low"], found["high"], found["best"]
    out = {"id": id_, "title": TITLES[id_], "low": lo, "high": hi, "runs": runs}
    names = _join([k.name for k in knobs])
    if best is None:
        still = abs(hi - lo) <= 1e-6 * max(abs(hi), abs(lo), 1e-300)
        moved = "does not change the result" if still else f"moves the result only between {_n(lo)} and {_n(hi)}"
        text = f"Varying {names} {moved}. The paper says {_n(base['expected'][check])}."
        return DiagnosisTest(status="not_enough", text=text + extra, **out)
    rank, values, r = best
    by = {k.name: k for k in knobs}
    where = _join([
        f"{n} = {_n(v)}" + (f" (prints as {by[n].printed})" if by[n].printed else f" (assumed {_n(by[n].value)})")
        for n, v in values.items()
    ])
    total = _count(r)
    failed = sum(p is False for p in [*base["passed"], *base["tables"]])
    # With as many free values as failed checks, a fit is nearly guaranteed and shows little.
    weak = len(values) >= 2 and len(values) >= failed
    if rank == 2 and weak:
        text = (f"At {where}, {'this check passes' if total == 1 else 'every check passes'}. But {len(values)} values had to be shifted together to fix "
                f"{failed} failed check{'s' if failed > 1 else ''}. With that much freedom almost anything can be made to fit, so this is weak evidence.")
    elif rank == 2:
        all_ = {1: "this check passes", 2: "both checks pass"}.get(total, f"all {total} checks pass")
        text = f"{_join(list(values))} can explain this. At {where}, {all_}."
    elif rank == 1:
        text = (f"At {where} this check passes, but another check still fails. No allowed values were found that fix every "
                "failed check at once, so this is at most part of the reason.")
    else:
        text = f"At {where} this check passes, but a check that passed before then fails. So this cannot be the whole reason."
    return DiagnosisTest(status="can_explain" if rank == 2 and not weak else "partly", text=text + extra, witness=values, **out)


def _single(id_: str, r: dict, base: dict, check: int, yes: str, no: str) -> DiagnosisTest:
    got = None if r.get("error") else r["computed"][check]
    if got is None:
        why = r.get("error") or "the quantity could not be measured"
        return DiagnosisTest(id=id_, title=TITLES[id_], status="not_tested", text=f"The run did not work: {why}.", runs=1)
    here, keeps, every = _good(r, check, base)
    text = (yes if here else no).format(got=_n(got), was=_n(base["computed"][check]), want=_n(base["expected"][check]))
    if here and not keeps:
        text += " But a check that passed before then fails."
    elif here and every and _count(r) > 1:
        text += " Both checks pass." if _count(r) == 2 else f" All {_count(r)} checks pass."
    return DiagnosisTest(id=id_, title=TITLES[id_], low=got, high=got, runs=1, text=text,
                         status=("can_explain" if keeps else "partly") if here else "not_enough")


# ---------- the tests -----------------------------------------------------------------

def _skip(id_: str, text: str) -> DiagnosisTest:
    return DiagnosisTest(id=id_, title=TITLES[id_], status="not_tested", text=text)


def test_solver(run: Runner, spec: ModelSpec, check: int, base: dict) -> DiagnosisTest:
    if spec.kind == "map":
        return _skip("solver", "A map is computed step by step with no approximation, so there is nothing to refine.")
    if spec.kind == "sde":
        return _skip("solver", "A stochastic model has sampling noise. Raise the number of paths to see how much it matters.")
    if spec.kind == "eigen":
        n = spec.eigen.points()
        other = min(2 * n, 64 if spec.eigen.order() == 4 else 400)
        job, how = {"n_grid": other}, f"with {other} grid points instead of {n}"
    elif spec.kind == "pde1d":
        n = 2 * spec.pde.n_grid - 1
        job, how = {"n_grid": n, "tighter": TIGHTER_PDE}, f"{TIGHTER_PDE:g} times more precisely, on {n} grid points instead of {spec.pde.n_grid}"
    else:
        job, how = {"tighter": TIGHTER, "n_points": min(MAX_POINTS, 4 * spec.time_span.n_points)}, f"{TIGHTER:g} times more precisely"
    return _single(
        "solver", run([job])[0], base, check,
        f"Solving {how} gives {{got}} instead of {{was}}, and the check passes. The app's usual precision is the reason.",
        f"Solving {how} gives {{got}}. It was {{was}}, and the paper says {{want}}. So the solver is not the reason.",
    )


def test_rounding(run: Runner, spec: ModelSpec, check: int, base: dict) -> DiagnosisTest:
    knobs = rounded_params(spec)
    if not knobs:
        if not any(p.printed_value or p.exact is not None for p in spec.parameters):
            return _skip("rounding", "This spec does not hold the parameters as printed. Upload the paper again to test this.")
        fixed = [p.name for p in spec.parameters if p.exact]
        other = [p.name for p in spec.parameters if not p.exact]
        why = [f"{_join(fixed)}: marked as exact values"] if fixed else []
        why += [f"{_join(other)}: no matching printed number with rounded digits"] if other else []
        return _skip("rounding", f"There is no rounded parameter to vary ({'; '.join(why)}).")
    limited = ""
    if len(knobs) > 12:
        limited = f" Only the 12 least precise of {len(knobs)} values were varied."
        knobs = sorted(knobs, key=lambda k: -k.half / abs(k.value))[:12]
    before = run.runs
    rounded = [k for k in knobs if not k.chosen]
    found = search(run, rounded, check, base) if rounded else None
    if len(rounded) < len(knobs) and (found is None or found["best"] is None or found["best"][0] == 0):
        wider = search(run, knobs, check, base)
        if found is None or found["best"] is None or wider["best"] is not None:
            found, rounded = wider, knobs
        used = [k.name for k in knobs if k.chosen and found["best"] and k.name in found["best"][1]]
        if used:
            limited += (f" This holds only if {_join(used)} was rounded: the extraction marked "
                        f"{'it as an exact value' if len(used) == 1 else 'them as exact values'}.")
    return _search_test("rounding", rounded, found, base, check, run.runs - before, limited)


def test_start(run: Runner, spec: ModelSpec, check: int, base: dict) -> DiagnosisTest:
    if not spec.state_variables:
        return _skip("start", "This kind of model has a starting profile or none at all, not single starting values.")
    if spec.validation_targets[check].metric == "equilibrium_value":
        return _skip("start", "This check is a resting point, which does not depend on where the run starts.")
    knobs, zero = start_values(spec)
    extra = f" {_join(zero)} is assumed to start at 0, which has no size to vary." if len(zero) == 1 else (
        f" {_join(zero)} are assumed to start at 0, which has no size to vary." if zero else "")
    if not knobs:
        return _skip("start", ("No starting value is rounded or assumed." if not zero else "Nothing to vary.") + extra)
    before = run.runs
    found = search(run, knobs, check, base)
    if any(k.printed is None for k in knobs):
        extra = f" Assumed values were varied by {ASSUMED_SPREAD:.0%}." + extra
    return _search_test("start", knobs, found, base, check, run.runs - before, extra)


def test_method(run: Runner, spec: ModelSpec, check: int, base: dict) -> DiagnosisTest:
    m = spec.paper_method
    if m is None:
        return _skip("method", "No numerical scheme with a time step was found in the paper.")
    if spec.kind not in ("ode", "hamiltonian", "network"):
        return _skip("method", "The app cannot repeat a paper's own scheme for this kind of model.")
    name = {"rk4": "Runge-Kutta 4", "midpoint": "midpoint", "heun": "Heun", "euler": "Euler",
            "symplectic_euler": "semi-implicit Euler", "leapfrog": "leapfrog"}[m.scheme]
    out = _single(
        "method", run([{"scheme": m.scheme, "step": m.step}])[0], base, check,
        f"Solving with the {name} scheme and a step of {_n(m.step)} gives {{got}}, and the check passes. "
        "The paper's number can come from its step size.",
        f"Solving with the {name} scheme and a step of {_n(m.step)} gives {{got}}. The paper says {{want}}.",
    )
    if m.note:
        out.text += f" Note: {m.note.rstrip('.')}."
    return out


def diagnose(spec: ModelSpec, check: int, params: dict, initial: dict, t_end: Optional[float]) -> Diagnosis:
    t0 = time.monotonic()
    target = spec.validation_targets[check]
    run = Runner(spec)
    d = Diagnosis(check=check, quantity=target.quantity, expected=target.expected_value, summary="")

    def done(summary: str) -> Diagnosis:
        d.summary, d.runs, d.seconds = summary, run.runs, round(time.monotonic() - t0, 2)
        return d

    defaults = {p.name: p.default for p in spec.parameters}
    starts = {s.name: s.initial_value for s in spec.state_variables}
    moved = [k for k, v in params.items() if v != defaults.get(k)] + [f"{k}(0)" for k, v in initial.items() if v != starts.get(k)]
    if t_end is not None and spec.time_span is not None and t_end != spec.time_span.t_end:
        moved.append("t end")
    try:
        jobs = [{"chaos": True}] + ([{"params": params, "initial": initial, "t_end": t_end}] if moved else [])
        got = run(jobs)
    except _Stop as exc:
        return done(f"This model is too slow to test: {exc}.")
    base = got[0]
    if base.get("error"):
        return done(f"The model does not run at the paper's values: {base['error']}")
    run.skip = base["late"]
    now = got[-1]
    d.computed = None if now.get("error") else now["computed"][check]
    if base["passed"][check] is None:
        return done("This check cannot be measured at the paper's values, or it does not count, so there is nothing to explain.")
    if moved and base["passed"][check]:
        text = f"You changed {_join(moved)}. At the paper's own values the result is {_n(base['computed'][check])} and the check passes."
        d.tests.append(DiagnosisTest(id="sliders", title=TITLES["sliders"], status="can_explain", text=text, runs=len(jobs)))
        return done("The check fails only because values were changed. Press Reset to go back to the paper's.")
    if base["passed"][check]:
        d.failed = False
        return done("This check passes, so there is nothing to explain.")
    if moved:
        d.computed = base["computed"][check]
        d.tests.append(DiagnosisTest(
            id="sliders", title=TITLES["sliders"], status="not_enough", runs=2,
            text=f"You changed {_join(moved)}, but the check also fails at the paper's own values. The tests below use those.",
        ))

    stopped = ""
    for id_, fn in (("solver", test_solver), ("rounding", test_rounding), ("start", test_start), ("method", test_method)):
        if stopped:
            d.tests.append(_skip(id_, f"Not reached: {stopped}."))
            continue
        try:
            d.tests.append(fn(run, spec, check, base))
        except _Stop as exc:
            stopped = str(exc)
            d.tests.append(_skip(id_, f"Not finished: {stopped}."))

    yes = [t.title.lower().replace("the app's", "the app's own") for t in d.tests if t.status == "can_explain"]
    if yes:
        return done(f"Possible reason: {_join(yes)}. This is not proof, so the check stays failed.")
    open_ = [t for t in d.tests if t.status == "not_tested"]
    if any(t.status == "partly" for t in d.tests):
        return done("Only a partial or weak reason was found. The check stays failed.")
    return done(
        "None of the tested reasons explains it. The model may have been read wrongly, or the paper's number may come from something it "
        "does not say." + (f" {len(open_)} of {len(d.tests)} tests could not be done." if open_ else "")
    )
