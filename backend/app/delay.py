"""Delay differential equations by the method of steps.

dx/dt = f(t, x(t), x(t - tau_1), ..., params) with constant delays tau_k > 0.

The run is cut into pieces no longer than the shortest delay. Inside a piece
that starts at a, every delayed time t - tau is <= a, so the delayed values are
already known: from the history before t_start, or from the dense output of an
earlier piece. Each piece is an ordinary ODE solve. Piece boundaries fall on
multiples of the shortest delay, which is where the solution's derivative jumps
for a constant history, so the solver never steps across those kinks.
"""

from __future__ import annotations

import bisect
import time
from typing import Optional

import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp

from .parser import make_symbols, parse_equation
from .schemas import ModelSpec

MAX_PIECES = 20000


def _compile_dde(spec: ModelSpec):
    names = [s.name for s in spec.state_variables]
    params = [p.name for p in spec.parameters]
    tvar = spec.independent_var
    syms = make_symbols([tvar, *names, *params])
    rhs_by = {e.state: e.rhs for e in spec.equations}
    lags: dict[sp.Symbol, tuple[str, sp.Expr]] = {}
    exprs = [
        parse_equation(rhs_by[n], syms, context=f"equation for d{n}/d{tvar}", lag_states=set(names), lags=lags)
        for n in names
    ]
    placeholders = list(lags)
    args = [syms[tvar], *(syms[n] for n in names), *placeholders, *(syms[p] for p in params)]
    rhs = sp.lambdify(args, exprs, "numpy")
    delay_fns = [sp.lambdify([syms[p] for p in params], lags[ph][1], "numpy") for ph in placeholders]
    lag_index = [names.index(lags[ph][0]) for ph in placeholders]

    hist_syms = make_symbols([tvar, *params])
    hist = {}
    for h in spec.history:
        e = parse_equation(h.rhs, hist_syms, context=f"history of {h.state}")
        hist[h.state] = sp.lambdify([hist_syms[tvar], *(hist_syms[p] for p in params)], e, "numpy")
    return names, params, rhs, delay_fns, lag_index, hist


def simulate_dde(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
):
    from .solver import SOLVE_TIMEOUT_S, SimulationError, SimulationResult, _merge_overrides, _Timeout

    names, pnames, rhs, delay_fns, lag_index, hist = _compile_dde(spec)
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides({s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value")
    pv = [p[n] for n in pnames]
    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    taus = [float(f(*pv)) for f in delay_fns]
    if any(not np.isfinite(d) or d <= 0 for d in taus):
        raise SimulationError(f"every delay must be a positive number (got {taus})")
    step = min(taus)
    if (t1 - t0) / step > MAX_PIECES:
        raise SimulationError(
            f"the shortest delay ({step:g}) is too small for this run length: {(t1 - t0) / step:.0f} pieces "
            f"(limit {MAX_PIECES})"
        )
    y0 = np.array([y0_map[n] for n in names], dtype=float)
    hist_fns = [hist.get(n) for n in names]

    # Dense outputs of finished pieces, for looking up the past.
    starts: list[float] = []
    sols: list = []

    def past(i: int, s: float) -> float:
        if s <= t0:
            h = hist_fns[i]
            return float(h(s, *pv)) if h is not None else y0[i]
        k = bisect.bisect_right(starts, s) - 1
        return float(sols[max(k, 0)](s)[i])

    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    calls = 0

    def f(t: float, y: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        if calls % 500 == 0 and time.monotonic() > deadline:
            raise _Timeout
        delayed = [past(i, t - d) for i, d in zip(lag_index, taus)]
        return np.asarray(rhs(t, *y, *delayed, *pv), dtype=float)

    method = spec.solver_hints.method or ("LSODA" if spec.solver_hints.stiff else "RK45")
    if method in ("LSODA",):
        method = "BDF"  # needs dense output with a stable interface
    a, y = t0, y0
    with np.errstate(all="ignore"):
        while a < t1 - 1e-12 * (t1 - t0):
            b = min(a + step, t1)
            try:
                sol = solve_ivp(f, (a, b), y, method=method, dense_output=True, rtol=1e-8, atol=1e-10)
            except _Timeout:
                raise SimulationError(f"solver stopped after {SOLVE_TIMEOUT_S:g} s at t = {a:.4g}") from None
            except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
                raise SimulationError(f"solver crashed: {exc}") from None
            if not sol.success:
                raise SimulationError(f"solver failed at t = {a:.4g}: {sol.message}")
            starts.append(a)
            sols.append(sol.sol)
            a, y = b, sol.y[:, -1]
            if not np.all(np.isfinite(y)):
                raise SimulationError(f"the solution blew up near t = {a:.4g}")

    t_out = np.linspace(t0, t1, n_points or spec.time_span.n_points)
    Y = np.array([[past(i, t) if t > t0 else y0[i] for i in range(len(names))] for t in t_out])
    return SimulationResult(
        success=True,
        message=f"method of steps with {method}, {len(sols)} pieces of length {step:g}",
        t=t_out,
        states={n: Y[:, i] for i, n in enumerate(names)},
        params_used=p,
        initial_used=y0_map,
    )
