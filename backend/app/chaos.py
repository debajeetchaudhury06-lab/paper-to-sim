"""Chaos: up to when can a run be compared with the paper, and what can still be compared after that?

In a chaotic system two nearly equal starts end up in different places, so late values depend on the last
digits of the inputs, on the solver, and on the computer. A late value that differs from the paper says
nothing about the model then, and one that agrees says nothing either.

1. Run again with a start moved by about the precision of the inputs, and a more precise solver.
   `Chaos.gap` is how far the two runs have drifted apart, as a fraction of each state's range.
2. If they drift, measure the largest Lyapunov exponent on two halves of the run. Only if both are positive,
   the total growth is large and the motion stays bounded is it called chaos.
3. A check of a value later than the time where the gap passes the check's tolerance is "not comparable":
   no pass, no fail, not counted.

Without step 2 nothing is ever set aside, so an unstable but regular model cannot hide a failure.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import sympy as sp

from . import metrics
from .integrate import Override, using
from .parser import make_symbols, parse_equation
from .schemas import ChaosInfo, ChaosMeasure, ModelSpec, ValidationMetric, ValidationTarget
from .solver import SimulationError, SimulationResult, simulate

BUDGET_S = 5.0  # for the exponent. The app asks for this test after the plot is drawn, so sliders stay quick
MIN_GROWTH = 7.0  # exponent times time: small differences grew at least e^7, about 1000 times
MIN_DRIFT = 10.0  # the test run must drift this many times its first gap before the exponent is worth computing
VISIBLE_GAP = 1e-3  # and at least this far, or no check of this run is touched
SOLVER_GAP = 1e-8  # the solver's own relative error
MACHINE_GAP = 1e-15  # a map has rounding error only
MAX_GAP = 1e-3  # inputs with fewer than 3 digits change the model itself; that is the rounding test's job
SHOWN_GAP = 0.01  # the time shown on the plot: runs 1% of the range apart

M = ValidationMetric
LATE = {M.time_of_max, M.time_of_min}  # anywhere in the run: the later of the two times decides
EARLY = {M.first_local_max, M.time_of_first_local_max}  # the first of its kind: the earlier one decides
STEADY = {M.max, M.min, M.amplitude, M.time_average, M.rms, M.period, M.frequency, M.angular_frequency, M.spectral_peak}


class _OutOfTime(Exception):
    pass


@dataclass
class Chaos:
    exponent: float
    halves: tuple[float, float]
    t: np.ndarray
    gap: np.ndarray  # how far apart the runs are at each time
    lasting: np.ndarray  # the gap that stays from here on; never decreasing
    start_gap: float
    inputs: list[str] = field(default_factory=list)  # the printed values that set start_gap

    def fair_until(self, tolerance: float) -> Optional[float]:
        """When the runs part by more than `tolerance` for good. None if they never do."""
        return _parting(self.t, self.gap, self.lasting, tolerance)


def _parting(t: np.ndarray, gap: np.ndarray, lasting: np.ndarray, tolerance: float) -> Optional[float]:
    # `lasting` looks ahead, so it is early by up to its window; the gap itself gives the exact moment.
    stays = np.flatnonzero(lasting > tolerance)
    over = np.flatnonzero(gap[stays[0]:] > tolerance) if stays.size else stays
    return float(t[stays[0] + over[0]]) if over.size else None


def _start_gap(spec: ModelSpec) -> tuple[float, list[str]]:
    """Relative precision of the inputs: from printed digits where they are known, else what the solver can do."""
    from .diagnose import rounded_params, start_values

    floor = MACHINE_GAP if spec.kind == "map" else SOLVER_GAP
    knobs = [k for k in [*rounded_params(spec), *start_values(spec)[0]] if k.printed and not k.chosen]
    if not knobs:
        return floor, []
    worst = max(knobs, key=lambda k: k.half / abs(k.value))
    return min(max(worst.half / abs(worst.value), floor), MAX_GAP), [f"{worst.name} = {worst.printed}"]


def _equations(spec: ModelSpec) -> tuple[dict[str, sp.Symbol], list[sp.Expr]]:
    names = [s.name for s in spec.state_variables]
    syms = make_symbols([spec.independent_var, *names, *(p.name for p in spec.parameters)])
    rhs = {e.state: e.rhs for e in spec.equations}
    return syms, [parse_equation(rhs[n], syms, context=f"equation for {n}") for n in names]


def possible(spec: ModelSpec) -> bool:
    """Rules out what theory excludes: linear models, and flows with fewer than three dimensions, time included."""
    if not spec.extractable or spec.kind not in ("ode", "map", "hamiltonian") or spec.events:
        return False
    syms, exprs = _equations(spec)
    states, t, discrete = [syms[s.name] for s in spec.state_variables], syms[spec.independent_var], spec.kind == "map"
    n = len(states) + any(e.has(t) for e in exprs)
    if not discrete and n < 3:
        return False
    jac = sp.Matrix(exprs).jacobian(states)
    return any(e.has(s) for e in jac for s in states)


def assess(spec: ModelSpec, result: SimulationResult) -> Optional[Chaos]:
    """None: not chaotic, not a kind of model this covers, or not established within the time budget."""
    if not possible(spec) or len(result.t) < 16:
        return None
    names = [s.name for s in spec.state_variables]
    params = [p.name for p in spec.parameters]
    syms, exprs = _equations(spec)
    states, t_sym = [syms[n] for n in names], syms[spec.independent_var]
    discrete = spec.kind == "map"
    t = np.asarray(result.t, dtype=float)
    Y = np.array([result.states[n] for n in names], dtype=float)
    size = Y.max(axis=1) - Y.min(axis=1)
    if not np.all(np.isfinite(Y)) or not size.max() > 0:
        return None
    half = Y.shape[1] // 2
    reach = np.abs(Y - Y.mean(axis=1, keepdims=True))
    if np.any(reach[:, half:].max(axis=1) > 5 * reach[:, :half].max(axis=1) + 1e-12 * size.max()):
        # An unwrapped angle also grows without limit, so growth alone rules out only what blows up.
        early, late = np.ptp(Y[:, :half], axis=1), np.ptp(Y[:, half:], axis=1)
        if np.any(late > 50 * early + 1e-12 * size.max()):
            return None
    size = np.where(size > 0, size, size.max())

    first, inputs = _start_gap(spec)
    moved = {n: result.initial_used[n] + first * size[i] for i, n in enumerate(names)}
    run = {"params": result.params_used, "t_end": float(t[-1]), "n_points": len(t)}
    try:
        with using(Override(tighter=10.0)):
            other = simulate(spec, initial=moved, **run)
    except SimulationError:
        return None
    if len(other.t) != len(t):
        return None
    Z = np.array([other.states[n] for n in names], dtype=float)
    gap = np.max(np.abs(Z - Y) / size[:, None], axis=0)
    tail = slice(-max(4, len(t) // 10), None)
    if gap[tail].max() < VISIBLE_GAP or np.all(np.ptp(Y[:, tail], axis=1) < 0.01 * size):
        return None  # the runs met again, or came to rest: an irregular start, but late values are reproducible
    # Two runs can part for a moment in a fast swing and meet again. What counts is when they part for good: the
    # largest gap within the next twentieth of the run, and from there on the smallest such value still to come.
    w = max(2, len(t) // 20)
    ahead = np.lib.stride_tricks.sliding_window_view(np.pad(gap, (0, w - 1), mode="edge"), w).max(axis=1)
    ahead[-w:] = ahead[-w]  # near the end there is no full window left to look at
    lasting = np.minimum.accumulate(ahead[::-1])[::-1]
    if lasting[-1] < max(MIN_DRIFT * first, VISIBLE_GAP):
        return None

    subs = {syms[p]: result.params_used[p] for p in params}
    x0 = np.array([result.initial_used[n] for n in names], dtype=float)
    t0, end = float(t[0]), float(t[-1])
    parted = _parting(t, gap, lasting, SHOWN_GAP)
    # Six times the time two runs 1e-8 apart need to separate is enough to tell, and keeps long runs affordable.
    # Twice that time is the second try, if a slow computer runs out of time.
    halves = marks = None
    for times in (6.0, 2.0):
        t1 = end
        if parted is not None and not discrete:
            scale = max(1.0, np.log(SHOWN_GAP / SOLVER_GAP) / np.log(SHOWN_GAP / first))
            t1 = min(end, t0 + times * scale * (parted - t0) + 20.0 * (end - t0) / len(t))
        marks = [t0 + 0.1 * (t1 - t0), t0 + 0.55 * (t1 - t0), t1]
        deadline = time.monotonic() + BUDGET_S

        def check(deadline: float = deadline) -> None:
            if time.monotonic() > deadline:
                raise _OutOfTime

        try:
            if discrete:
                marks = [int(m) for m in marks]
                halves = tuple(
                    metrics.map_lyapunov(exprs, states, t_sym, subs, x0, int(t0), int(t1), [a, b]) for a, b in zip(marks, marks[1:])
                )
            else:
                acc = metrics.stretching(exprs, states, t_sym, subs, x0, t0, t1, marks, check)
                halves = tuple(float((b - a) / (v - u)) for a, b, u, v in zip(acc, acc[1:], marks, marks[1:]))
            break
        except _OutOfTime:
            continue
        except ValueError:
            return None
    if halves is None:
        return None
    exponent = 0.5 * (halves[0] + halves[1])
    if min(halves) <= 0 or exponent * (marks[-1] - marks[0]) < MIN_GROWTH:
        return None
    return Chaos(exponent, halves, t, gap, lasting, first, inputs)


def late_reason(chaos: Optional[Chaos], vt: ValidationTarget, computed: float, tolerance: float, t_end: float,
                first_time: Optional[float] = None) -> Optional[str]:
    """Why this check is not comparable, or None if it is."""
    if chaos is None:
        return None
    paper = vt.expected_value
    if vt.metric == M.value_at:
        when = vt.at_time
    elif vt.metric == M.final_value:
        when = vt.t_window[1] if vt.t_window else t_end
    elif vt.metric in LATE:
        when = max(computed, paper)
    elif vt.metric == M.time_of_first_local_max:
        # Early in one and late in the other is a real difference, not chaos.
        when = min(computed, paper)
    elif vt.metric == M.first_local_max:
        when = first_time
    else:
        return None
    fair = chaos.fair_until(max(tolerance, 1e-6))
    if when is None or fair is None or when <= fair:
        return None
    return (f"Not comparable: the motion is chaotic, and after about t = {fair:.3g} two runs with nearly the same start differ by "
            f"more than this check allows. This value is from t = {when:.4g}, so neither a match nor a difference would mean anything.")


def describe(spec: ModelSpec, result: SimulationResult, chaos: Optional[Chaos]) -> Optional[ChaosInfo]:
    """What the Checks tab and the plot show."""
    if chaos is None:
        return None
    unit = "iterations" if spec.kind == "map" else "time units"
    fair = chaos.fair_until(SHOWN_GAP)
    basis = (f"The least precise printed input is {chaos.inputs[0]}, so" if chaos.inputs else
             "No rounded inputs are known, so only the solver's own error is assumed:" if spec.kind != "map" else
             "No rounded inputs are known, so only the computer's own rounding is assumed:")
    text = f"{basis} two runs that start about 1 part in {1 / chaos.start_gap:.0e} apart ".replace("e+0", "e").replace("e+", "e")
    text += (f"differ visibly after about {fair - float(result.t[0]):.3g} {unit}." if fair is not None else "stay together to the end of this run.")
    a, b = chaos.halves
    rows = [ChaosMeasure(label="Largest Lyapunov exponent", metric="lyapunov", value=chaos.exponent, halves=[a, b])]
    t = np.asarray(result.t, dtype=float)
    keep = np.flatnonzero(t >= t[0] + metrics.DEFAULT_SKIP * (t[-1] - t[0]))
    parts = np.array_split(keep, 2)
    for s in spec.state_variables[:6]:
        y = np.asarray(result.states[s.name], dtype=float)
        drifts = abs(y[parts[0]].mean() - y[parts[1]].mean()) > 0.5 * np.ptp(y[parts[0]])
        # An angle that keeps turning has no highest value.
        for label, metric, f in () if drifts else (("Highest", "max", np.max), ("Lowest", "min", np.min)):
            rows.append(ChaosMeasure(label=f"{label} {s.name}", metric=metric, expression=s.name, value=float(f(y[keep])),
                                     halves=[float(f(y[p])) for p in parts]))
        if spec.kind != "map":
            try:
                peak = metrics.spectral_peak(t[keep], y[keep])
                rows.append(ChaosMeasure(label=f"Main frequency of {s.name}", metric="spectral_peak", expression=s.name, value=peak,
                                         halves=[metrics.spectral_peak(t[p], y[p]) for p in parts]))
            except ValueError:
                pass
    return ChaosInfo(exponent=chaos.exponent, halves=[a, b], fair_until=fair, start_gap=chaos.start_gap, text=text, measures=rows)
