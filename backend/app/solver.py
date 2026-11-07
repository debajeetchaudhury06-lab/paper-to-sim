"""Compile a ModelSpec into a numeric RHS and integrate it with solve_ivp."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp

from .parser import make_symbols, parse_equation
from .schemas import ModelSpec


class SimulationError(ValueError):
    """Raised for bad overrides or when the solver fails / blows up."""


class _Timeout(Exception):
    """Raised from inside the RHS to abort solve_ivp."""


# Wall-clock limit per solve. A stiff system integrated with an explicit method
# can take millions of steps; without this one request could tie up a worker
# for minutes. Checked inside the RHS, so it needs no threads or processes.
SOLVE_TIMEOUT_S = float(os.getenv("SOLVE_TIMEOUT_S", "10"))


@dataclass
class CompiledModel:
    state_names: list[str]
    param_names: list[str]
    exprs: list[sp.Expr]
    rhs: Callable[..., object]  # rhs(t, *states, *params) -> list of derivatives


def compile_spec(spec: ModelSpec) -> CompiledModel:
    """Parse every equation and lambdify them into one numpy function."""
    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    tvar = spec.independent_var

    symbols = make_symbols([tvar, *state_names, *param_names])

    rhs_by_state = {e.state: e.rhs for e in spec.equations}
    # Same order as state_names so y[i] lines up with d(state_i)/dt.
    exprs = [
        parse_equation(rhs_by_state[name], symbols, context=f"equation for d{name}/d{tvar}")
        for name in state_names
    ]

    args = [symbols[tvar], *(symbols[n] for n in state_names), *(symbols[n] for n in param_names)]
    rhs = sp.lambdify(args, exprs, modules="numpy")

    return CompiledModel(state_names, param_names, exprs, rhs)


def _merge_overrides(base: dict[str, float], overrides: dict[str, float], kind: str) -> dict[str, float]:
    unknown = set(overrides) - set(base)
    if unknown:
        raise SimulationError(f"unknown {kind} in overrides: {sorted(unknown)}")
    merged = dict(base)
    for k, v in overrides.items():
        if not np.isfinite(v):
            raise SimulationError(f"{kind} '{k}' must be a finite number")
        merged[k] = float(v)
    return merged


@dataclass
class SimulationResult:
    success: bool
    message: str
    t: np.ndarray
    states: dict[str, np.ndarray]
    params_used: dict[str, float]
    initial_used: dict[str, float]


def simulate(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
) -> SimulationResult:
    if not spec.extractable:
        raise SimulationError(f"model is not simulatable: {spec.not_extractable_reason}")
    assert spec.time_span is not None  # guaranteed by ModelSpec validation
    if spec.kind == "pde1d":
        from .pde import simulate_pde  # PDE path: method of lines

        return simulate_pde(spec, params=params, t_end=t_end, n_points=n_points)  # type: ignore[return-value]

    if spec.kind == "map":
        return _simulate_map(spec, params, initial, t_end)
    if spec.kind == "hamiltonian":
        from .hamiltonian import simulate_hamiltonian  # symplectic integrator

        return simulate_hamiltonian(spec, params, initial, t_end, n_points)  # type: ignore[return-value]

    model = compile_spec(spec)

    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides(
        {s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value"
    )

    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    n = n_points or spec.time_span.n_points

    p_vals = [p[name] for name in model.param_names]
    y0 = np.array([y0_map[name] for name in model.state_names], dtype=float)

    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    calls = 0

    def f(t: float, y: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        # time.monotonic() is cheap, but no need to call it on every step.
        if calls % 200 == 0 and time.monotonic() > deadline:
            raise _Timeout
        return np.asarray(model.rhs(t, *y, *p_vals), dtype=float)

    method = spec.solver_hints.method or ("LSODA" if spec.solver_hints.stiff else "RK45")
    t_eval = np.linspace(t0, t1, n)

    with np.errstate(all="ignore"):
        try:
            sol = solve_ivp(f, (t0, t1), y0, method=method, t_eval=t_eval, rtol=1e-8, atol=1e-10)
        except _Timeout:
            hint = (
                " The system is probably stiff: set solver_hints.stiff to true (uses LSODA)."
                if method in ("RK45", "RK23", "DOP853")
                else ""
            )
            raise SimulationError(
                f"solver stopped after {SOLVE_TIMEOUT_S:g} s with {method} ({calls} RHS evaluations).{hint}"
            ) from None
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            raise SimulationError(f"solver crashed: {exc}") from None

    if not sol.success:
        raise SimulationError(f"solver failed: {sol.message}")
    if not np.all(np.isfinite(sol.y)):
        raise SimulationError("solution contains NaN or infinity (the system probably blew up)")

    return SimulationResult(
        success=True,
        message=f"solved with {method}, {sol.nfev} RHS evaluations",
        t=sol.t,
        states={name: sol.y[i] for i, name in enumerate(model.state_names)},
        params_used=p,
        initial_used=y0_map,
    )


# An orbit this large has escaped: report it instead of returning overflowed numbers.
ESCAPE = 1e12


def _simulate_map(
    spec: ModelSpec,
    params: Optional[dict[str, float]],
    initial: Optional[dict[str, float]],
    t_end: Optional[float],
) -> SimulationResult:
    """Iterate x[n+1] = f(x[n]) and return every iterate (t holds the iteration number n)."""
    from .schemas import MAX_MAP_ITER

    model = compile_spec(spec)
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides({s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value")

    n0 = int(spec.time_span.t_start)
    n1 = int(round(spec.time_span.t_end if t_end is None else float(t_end)))
    if n1 <= n0:
        raise SimulationError(f"the number of iterations must be at least 1 (got end {n1}, start {n0})")
    if n1 - n0 > MAX_MAP_ITER:
        raise SimulationError(f"at most {MAX_MAP_ITER} iterations (asked for {n1 - n0})")

    p_vals = [p[name] for name in model.param_names]
    k = len(model.state_names)
    out = np.empty((n1 - n0 + 1, k))
    out[0] = [y0_map[name] for name in model.state_names]
    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    f = model.rhs
    with np.errstate(all="ignore"):
        for i in range(1, len(out)):
            try:
                out[i] = np.asarray(f(n0 + i - 1, *out[i - 1], *p_vals), dtype=float)
            except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
                raise SimulationError(f"map evaluation failed at n = {n0 + i - 1}: {exc}") from None
            if not np.all(np.isfinite(out[i])) or np.max(np.abs(out[i])) > ESCAPE:
                raise SimulationError(
                    f"the orbit escaped to infinity at n = {n0 + i} (for these parameters and initial values the "
                    "map has no bounded orbit; try values closer to the paper's)"
                )
            if i % 2000 == 0 and time.monotonic() > deadline:
                raise SimulationError(f"map iteration stopped after {SOLVE_TIMEOUT_S:g} s at n = {n0 + i}")

    return SimulationResult(
        success=True,
        message=f"{n1 - n0} iterations",
        t=np.arange(n0, n1 + 1, dtype=float),
        states={name: out[:, j] for j, name in enumerate(model.state_names)},
        params_used=p,
        initial_used=y0_map,
    )


def cobweb(spec: ModelSpec, result: SimulationResult, n_grid: int = 400):
    """For a 1D autonomous map: f(x) on a grid spanning the orbit, for the cobweb plot. None otherwise."""
    if spec.kind != "map" or len(spec.state_variables) != 1:
        return None
    model = compile_spec(spec)
    if spec.independent_var in {str(x) for x in model.exprs[0].free_symbols}:
        return None  # f depends on n: no single curve to draw
    name = model.state_names[0]
    orbit = result.states[name]
    lo, hi = float(orbit.min()), float(orbit.max())
    pad = 0.1 * (hi - lo) if hi > lo else max(abs(lo), 1.0) * 0.1
    xs = np.linspace(lo - pad, hi + pad, n_grid)
    p_vals = [result.params_used[n] for n in model.param_names]
    with np.errstate(all="ignore"):
        fx = np.broadcast_to(np.asarray(model.rhs(0.0, xs, *p_vals)[0], dtype=float), xs.shape)
    keep = np.isfinite(fx)
    return {"x": xs[keep].tolist(), "fx": fx[keep].tolist()}
