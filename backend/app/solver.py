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
