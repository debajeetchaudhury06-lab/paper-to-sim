"""1D PDEs by the method of lines.

Space is discretised on a uniform grid with second-order central differences:
    u_x  ~ (u[i+1] - u[i-1]) / 2h
    u_xx ~ (u[i+1] - 2u[i] + u[i-1]) / h^2
which turns each field into one ODE per grid point. Boundaries:
    dirichlet  the end value is prescribed, so that node is not a state
    neumann    the end node is a state; a ghost node u[-1] = u[1] - 2h g
               makes the centred difference give slope g exactly
    periodic   the grid wraps (x_max is the same point as x_min)
The resulting system is stiff (diffusion couples neighbours with rates ~ D/h^2),
so it is solved with BDF and a sparse Jacobian pattern: each node only talks to
its neighbours, so finite-difference Jacobians cost a handful of RHS calls
instead of one per unknown.

Every expression (rhs, initial profile, boundary value) goes through the same
AST-whitelist parser as the ODE path.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp
from scipy.sparse import lil_matrix

from . import solver as ode_solver
from .parser import make_symbols, parse_equation
from .schemas import ModelSpec, PDEField
from .solver import SimulationError, _merge_overrides

MAX_CELLS = 60_000  # saved values per field returned to the browser (times x grid points)
MAX_SAVED_TIMES = 400


@dataclass
class PDESimResult:
    """Duck-types SimulationResult where the API layer needs it."""

    success: bool
    message: str
    t: np.ndarray
    x: np.ndarray
    fields: dict[str, np.ndarray]  # name -> (n_t, n_x)
    params_used: dict[str, float]
    initial_used: dict[str, float] = field(default_factory=dict)
    states: dict[str, np.ndarray] = field(default_factory=dict)


@dataclass
class _Compiled:
    names: list[str]
    x: np.ndarray
    h: float
    periodic: list[bool]
    rhs: list[Callable[..., object]]
    initial: list[Callable[..., object]]
    left: list[tuple[str, Callable[..., object]]]
    right: list[tuple[str, Callable[..., object]]]


def pde_symbols(spec: ModelSpec) -> dict[str, sp.Symbol]:
    p = spec.pde
    assert p is not None
    names = [f.name for f in p.fields]
    return make_symbols(
        [spec.independent_var, p.space_var, *names, *p.derivative_names(), *[q.name for q in spec.parameters]]
    )


def _compile(spec: ModelSpec) -> _Compiled:
    p = spec.pde
    assert p is not None
    syms = pde_symbols(spec)
    names = [f.name for f in p.fields]
    params = [q.name for q in spec.parameters]
    tv, xv = syms[spec.independent_var], syms[p.space_var]

    rhs_args = [tv, xv, *(syms[n] for n in names), *(syms[f"{n}_x"] for n in names), *(syms[f"{n}_xx"] for n in names)]
    rhs_args += [syms[q] for q in params]
    by_field = {e.field: e.rhs for e in p.equations}
    rhs = [
        sp.lambdify(rhs_args, parse_equation(by_field[n], syms, context=f"PDE equation for d{n}/d{spec.independent_var}"), "numpy")
        for n in names
    ]

    # Initial profiles may use x and parameters only; boundary values t and parameters only.
    init_syms = {k: v for k, v in syms.items() if k in (p.space_var, *params)}
    bc_syms = {k: v for k, v in syms.items() if k in (spec.independent_var, *params)}

    def compile_bc(f: PDEField, side: str) -> tuple[str, Callable[..., object]]:
        bc = getattr(f, side)
        expr = parse_equation(bc.value or "0", bc_syms, context=f"{side} boundary of {f.name}")
        return bc.type, sp.lambdify([tv, *(syms[q] for q in params)], expr, "numpy")

    initial = [
        sp.lambdify([xv, *(syms[q] for q in params)], parse_equation(f.initial, init_syms, context=f"initial profile of {f.name}"), "numpy")
        for f in p.fields
    ]
    periodic = [f.left.type == "periodic" for f in p.fields]
    if any(periodic) and not all(periodic):
        raise SimulationError("mixing periodic and non-periodic fields on one domain is not supported")

    if all(periodic):
        x = np.linspace(p.x_min, p.x_max, p.n_grid, endpoint=False)  # x_max wraps onto x_min
    else:
        x = np.linspace(p.x_min, p.x_max, p.n_grid)
    h = float(x[1] - x[0])

    return _Compiled(
        names=names,
        x=x,
        h=h,
        periodic=periodic,
        rhs=rhs,
        initial=initial,
        left=[compile_bc(f, "left") for f in p.fields],
        right=[compile_bc(f, "right") for f in p.fields],
    )


def _as_grid(v: object, n: int) -> np.ndarray:
    """lambdify returns a scalar for constant expressions; broadcast to the grid."""
    return np.broadcast_to(np.asarray(v, dtype=float), (n,)).astype(float, copy=True)


def simulate_pde(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
    t_eval: Optional[np.ndarray] = None,
) -> PDESimResult:
    if not spec.extractable or spec.pde is None:
        raise SimulationError("model is not a simulatable PDE")
    assert spec.time_span is not None
    c = _compile(spec)
    p_used = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    pv = [p_used[q.name] for q in spec.parameters]

    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")

    nx, nf, h = len(c.x), len(c.names), c.h
    per = c.periodic[0]
    # Which grid nodes are unknowns: everything except Dirichlet ends.
    evolve = []
    for k in range(nf):
        m = np.ones(nx, dtype=bool)
        if not per:
            if c.left[k][0] == "dirichlet":
                m[0] = False
            if c.right[k][0] == "dirichlet":
                m[-1] = False
        evolve.append(m)
    sizes = [int(m.sum()) for m in evolve]
    offsets = np.concatenate([[0], np.cumsum(sizes)])

    def bc(k: int, side: str, t: float) -> float:
        return float(np.asarray((c.left if side == "left" else c.right)[k][1](t, *pv), dtype=float))

    def full_fields(t: float, y: np.ndarray) -> list[np.ndarray]:
        out = []
        for k in range(nf):
            u = np.empty(nx)
            u[evolve[k]] = y[offsets[k] : offsets[k + 1]]
            if not per:
                if c.left[k][0] == "dirichlet":
                    u[0] = bc(k, "left", t)
                if c.right[k][0] == "dirichlet":
                    u[-1] = bc(k, "right", t)
            out.append(u)
        return out

    def derivatives(k: int, u: np.ndarray, t: float) -> tuple[np.ndarray, np.ndarray]:
        if per:
            up, um = np.roll(u, -1), np.roll(u, 1)
        else:
            ext = np.empty(nx + 2)
            ext[1:-1] = u
            lt, lf = c.left[k]
            rt, rf = c.right[k]
            # Neumann: ghost node so the centred slope at the end equals g.
            # Dirichlet: the end node is not evolved, so any finite ghost will do.
            ext[0] = u[1] - 2 * h * bc(k, "left", t) if lt == "neumann" else 2 * u[0] - u[1]
            ext[-1] = u[-2] + 2 * h * bc(k, "right", t) if rt == "neumann" else 2 * u[-1] - u[-2]
            up, um = ext[2:], ext[:-2]
        return (up - um) / (2 * h), (up - 2 * u + um) / (h * h)

    deadline = time.monotonic() + ode_solver.SOLVE_TIMEOUT_S
    calls = 0

    def rhs(t: float, y: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        if calls % 50 == 0 and time.monotonic() > deadline:
            raise ode_solver._Timeout
        us = full_fields(t, y)
        ders = [derivatives(k, us[k], t) for k in range(nf)]
        args = [t, c.x, *us, *(d[0] for d in ders), *(d[1] for d in ders), *pv]
        return np.concatenate([_as_grid(c.rhs[k](*args), nx)[evolve[k]] for k in range(nf)])

    # Sparsity: node i of any field depends on nodes i-1, i, i+1 of every field.
    n = int(offsets[-1])
    pattern = lil_matrix((n, n), dtype=np.int8)
    idx = [np.flatnonzero(m) for m in evolve]
    pos = [{g: j for j, g in enumerate(ix)} for ix in idx]
    for a in range(nf):
        for row, gi in enumerate(idx[a]):
            for b in range(nf):
                for d in (-1, 0, 1):
                    gj = (gi + d) % nx if per else gi + d
                    if 0 <= gj < nx and gj in pos[b]:
                        pattern[offsets[a] + row, offsets[b] + pos[b][gj]] = 1

    with np.errstate(all="ignore"):
        u0 = [_as_grid(c.initial[k](c.x, *pv), nx) for k in range(nf)]
    if not all(np.all(np.isfinite(u)) for u in u0):
        raise SimulationError("an initial profile is NaN or infinite somewhere on the grid")
    y0 = np.concatenate([u0[k][evolve[k]] for k in range(nf)])

    if t_eval is None:
        n_t = min(n_points or spec.time_span.n_points, MAX_SAVED_TIMES, max(2, MAX_CELLS // nx))
        t_eval = np.linspace(t0, t1, n_t)
    else:
        # Exact output times (used by the grid-refinement check), kept inside the span.
        t_eval = np.clip(np.asarray(t_eval, dtype=float), t0, t1)
    method = spec.solver_hints.method or "BDF"
    kwargs = {"jac_sparsity": pattern} if method in ("BDF", "Radau") else {}

    with np.errstate(all="ignore"):
        try:
            sol = solve_ivp(rhs, (t0, t1), y0, method=method, t_eval=t_eval, rtol=1e-6, atol=1e-9, **kwargs)
        except ode_solver._Timeout:
            raise SimulationError(
                f"PDE solver stopped after {ode_solver.SOLVE_TIMEOUT_S:g} s with {method} ({calls} RHS evaluations). "
                "Try fewer grid points or a shorter time span."
            ) from None
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            raise SimulationError(f"PDE solver crashed: {exc}") from None

    if not sol.success:
        raise SimulationError(f"PDE solver failed: {sol.message}")
    if not np.all(np.isfinite(sol.y)):
        raise SimulationError("solution contains NaN or infinity (the system probably blew up)")

    frames = [full_fields(t, sol.y[:, i]) for i, t in enumerate(sol.t)]
    fields = {name: np.array([fr[k] for fr in frames]) for k, name in enumerate(c.names)}
    return PDESimResult(
        success=True,
        message=f"solved {nf} field(s) on {nx} grid points with {method}, {sol.nfev} RHS evaluations",
        t=sol.t,
        x=c.x,
        fields=fields,
        params_used=p_used,
    )
