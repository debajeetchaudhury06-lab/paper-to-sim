"""Parameter sweeps, bifurcation diagrams and threshold checks.

A sweep runs the same model at many values of one parameter. The runs are
independent, so they are split into chunks and spread over worker processes;
each chunk compiles the spec once and solves its values in order. Results are
yielded chunk by chunk so the browser can draw the plot while it fills in.

Workers get the spec as plain JSON and rebuild it with Pydantic, so every
expression goes through the same whitelisted parser as everywhere else.
"""

from __future__ import annotations

import math
import multiprocessing
import os
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from typing import Iterator, Optional

import numpy as np

from .schemas import ModelSpec, SweepMeasure, ThresholdCheck

MAX_SWEEP_POINTS = 200
SWEEP_TIMEOUT_S = float(os.getenv("SWEEP_TIMEOUT_S", "120"))
MAX_BRANCH_POINTS = 150  # values of the variable kept per parameter value in a bifurcation diagram
BISECTIONS = 14  # after the first pass, halve the bracket this many times

_pool: Optional[ProcessPoolExecutor] = None


def _workers() -> int:
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def pool() -> ProcessPoolExecutor:
    """Worker processes, started with 'spawn' rather than 'fork'.

    A forked worker inherits the server's listening socket and can outlive the server, keeping the
    port busy ("address already in use" on the next start). Spawned workers start clean; the cost is
    a second or two the first time a sweep runs.
    """
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(max_workers=_workers(), mp_context=multiprocessing.get_context("spawn"))
    return _pool


def shutdown_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


# ---------- one run, measured -------------------------------------------------

def _run(spec: ModelSpec, param: str, value: float, params: dict, initial: dict, t_end: Optional[float]):
    from .solver import simulate

    return simulate(spec, params={**params, param: value}, initial=initial, t_end=t_end)


def measure_value(spec: ModelSpec, result, measure: SweepMeasure) -> float:
    """The measured number, or ValueError with the reason it could not be measured."""
    from .validation import validate_target

    v = validate_target(spec, measure.as_target("sweep"), result)
    if not v.checkable or v.computed is None or not math.isfinite(v.computed):
        raise ValueError(v.note or "could not be measured")
    return float(v.computed)


def branch_values(spec: ModelSpec, result, variable: str) -> list[float]:
    """Points for a bifurcation diagram: the long-run values a variable visits.

    Maps: the iterates in the second half of the run. Flows: the local maxima of
    the variable in the second half (a stable equilibrium gives its final value,
    a limit cycle one value, period doubling two, chaos a smear).
    """
    y = np.asarray(result.states[variable], dtype=float)
    t = np.asarray(result.t, dtype=float)
    tail = t >= t[0] + 0.5 * (t[-1] - t[0])
    y = y[tail]
    if spec.kind == "map":
        vals = y
    else:
        i = np.where((y[1:-1] > y[:-2]) & (y[1:-1] >= y[2:]))[0] + 1
        span = float(np.ptp(y)) if y.size else 0.0
        if i.size == 0 or span <= 1e-9 * (1 + float(np.max(np.abs(y)))):
            vals = y[-1:]  # settled: one point
        else:
            vals = y[i]
    if vals.size > MAX_BRANCH_POINTS:
        vals = vals[-MAX_BRANCH_POINTS:]
    return [float(v) for v in vals if math.isfinite(v)]


def _chunk(spec_json: dict, param: str, values: list[float], mode: str, measure_json: Optional[dict],
           variable: Optional[str], params: dict, initial: dict, t_end: Optional[float]) -> list[dict]:
    """Runs in a worker process."""
    from .solver import SimulationError

    spec = ModelSpec.model_validate(spec_json)
    measure = SweepMeasure.model_validate(measure_json) if measure_json else None
    out = []
    for v in values:
        point: dict = {"value": v}
        try:
            r = _run(spec, param, v, params, initial, t_end)
            if mode == "bifurcation":
                point["points"] = branch_values(spec, r, variable)
            else:
                point["y"] = measure_value(spec, r, measure)
        except (SimulationError, ValueError) as exc:
            point["error"] = str(exc)
        out.append(point)
    return out


def sweep(spec: ModelSpec, param: str, lo: float, hi: float, n: int, mode: str,
          measure: Optional[SweepMeasure] = None, variable: Optional[str] = None,
          params: Optional[dict] = None, initial: Optional[dict] = None, t_end: Optional[float] = None,
          timeout_s: float = SWEEP_TIMEOUT_S) -> Iterator[dict]:
    """Yield {"type": "points", "points": [...]} per finished chunk, then {"type": "done", ...}."""
    values = np.linspace(lo, hi, n).tolist()
    params = {k: v for k, v in (params or {}).items() if k != param}
    w = _workers()
    size = max(1, math.ceil(n / (4 * w)))  # several chunks per worker: smoother progress
    chunks = [values[i : i + size] for i in range(0, n, size)]
    spec_json = spec.model_dump()
    measure_json = measure.model_dump() if measure else None
    t0 = time.monotonic()
    ex = pool()
    chunk_of: dict[Future, list[float]] = {
        ex.submit(_chunk, spec_json, param, c, mode, measure_json, variable, params, initial or {}, t_end): c
        for c in chunks
    }
    pending: set[Future] = set(chunk_of)
    done_n = 0
    stopped = ""
    while pending:
        left = timeout_s - (time.monotonic() - t0)
        if left <= 0:
            for f in pending:
                f.cancel()
            stopped = f"stopped after {timeout_s:g} s with {done_n} of {n} values done"
            break
        finished, pending = wait(pending, timeout=left, return_when=FIRST_COMPLETED)
        for f in finished:
            try:
                pts = f.result()
            except Exception as exc:  # a worker crash should not take down the sweep
                pts = [{"value": v, "error": f"worker failed: {exc!r}"} for v in chunk_of[f]]
            done_n += len(pts)
            yield {"type": "points", "points": pts, "done": done_n, "total": n}
    yield {"type": "done", "elapsed": round(time.monotonic() - t0, 2), "stopped": stopped, "done": done_n, "total": n}


# ---------- threshold checks ----------------------------------------------------

def _f(spec: ModelSpec, tc: ThresholdCheck, value: float, params: dict, initial: dict) -> Optional[float]:
    """Measure minus level, or None if this run could not be measured."""
    from .solver import SimulationError

    try:
        r = _run(spec, tc.parameter, value, params, initial, tc.t_end)
        return measure_value(spec, r, tc.measure) - tc.crosses
    except (SimulationError, ValueError):
        return None


def _coarse(spec_json: dict, tc_json: dict, values: list[float], params: dict, initial: dict) -> list[Optional[float]]:
    spec = ModelSpec.model_validate(spec_json)
    tc = ThresholdCheck.model_validate(tc_json)
    return [_f(spec, tc, v, params, initial) for v in values]


def _crosses(a: float, b: float, direction: str) -> bool:
    if direction == "rising":
        return a < 0 <= b
    if direction == "falling":
        return a >= 0 > b
    return (a < 0) != (b < 0)


def find_threshold(spec: ModelSpec, tc: ThresholdCheck, params: Optional[dict] = None,
                   initial: Optional[dict] = None) -> dict:
    """Coarse sweep for the first crossing, then bisection. Returns a plain dict (see ThresholdResult)."""
    params = {k: v for k, v in (params or {}).items() if k != tc.parameter}
    initial = {**(initial or {}), **tc.initial}
    lo, hi = tc.search_range
    xs = np.linspace(lo, hi, tc.samples).tolist()
    w = _workers()
    size = max(1, math.ceil(len(xs) / w))
    parts = [xs[i : i + size] for i in range(0, len(xs), size)]
    spec_json, tc_json = spec.model_dump(), tc.model_dump()
    futs = [pool().submit(_coarse, spec_json, tc_json, p, params, initial) for p in parts]
    fs: list[Optional[float]] = []
    for f in futs:
        fs.extend(f.result(timeout=SWEEP_TIMEOUT_S))
    failed = sum(v is None for v in fs)

    bracket = None
    for i in range(len(xs) - 1):
        a, b = fs[i], fs[i + 1]
        if a is not None and b is not None and _crosses(a, b, tc.direction):
            bracket = [xs[i], xs[i + 1], a, b]
            break
    from .provenance import COUNTED, level_of

    level, level_text = level_of(spec, tc)
    base = {"quantity": tc.quantity, "parameter": tc.parameter, "expected": tc.expected_value,
            "level": level, "level_text": level_text, "counted": level in COUNTED,
            "coarse": [[x, (None if v is None else v + tc.crosses)] for x, v in zip(xs, fs)]}
    if bracket is None:
        note = f"the measure never crosses {tc.crosses:g} in [{lo:g}, {hi:g}]"
        if failed:
            note += f" ({failed} of {len(xs)} runs could not be measured)"
        return {**base, "found": False, "passed": None, "note": note}

    a, b, fa, fb = bracket
    unmeasured = 0
    for _ in range(BISECTIONS):
        if b - a <= 1e-5 * (hi - lo):
            break
        m = 0.5 * (a + b)
        fm = _f(spec, tc, m, params, initial)
        if fm is None:
            unmeasured += 1  # near a threshold runs settle slowly; stop refining rather than guess
            break
        if _crosses(fa, fm, tc.direction) or (tc.direction == "either" and (fa < 0) != (fm < 0)):
            b, fb = m, fm
        else:
            a, fa = m, fm
    value = 0.5 * (a + b)
    half = 0.5 * (b - a)

    from .validation import printed_tolerance

    floor = printed_tolerance(tc.printed_value, tc.expected_value) or 0.0
    tol = tc.tolerance if tc.tolerance is not None else max(2 * floor, 0.002)
    tol = max(tol, floor)
    err = abs(value - tc.expected_value) / max(abs(tc.expected_value), 1e-12)
    # The bracket's half width is the search's own uncertainty: never fail on less than that.
    passed = err <= tol + half / max(abs(tc.expected_value), 1e-12)
    note = f"crossing found between {a:.6g} and {b:.6g}"
    if unmeasured:
        note += " (refinement stopped: a run near the threshold could not be measured)"
    return {**base, "found": True, "value": value, "uncertainty": half, "error": err, "tolerance": tol,
            "passed": bool(passed), "note": note}
