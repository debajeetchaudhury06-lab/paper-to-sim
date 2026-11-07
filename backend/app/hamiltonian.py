"""Hamiltonian systems: symplectic integration, energy tracking and Poincare sections.

Why not solve_ivp: a general-purpose method like RK45 does not respect the
geometry of Hamiltonian flow, so the energy of a conservative system slowly
drifts away over long runs (a pendulum gains or loses amplitude, orbits spiral).
A symplectic method keeps the energy error bounded for all time, which is what
long runs, Poincare sections and energy checks need.

Method:
- separable H = T(p) + V(q): leapfrog (kick-drift-kick), explicit;
- otherwise: implicit midpoint, solved by fixed-point iteration.
Both are symmetric second-order methods. Each step is a Yoshida triple jump of
the base method, which makes the scheme 4th order while staying symplectic.

Step size: the run starts with one step per saved output point. If the
relative energy error is above ENERGY_TARGET, the method's 4th-order scaling
(error ~ dt^4) says how much smaller the step must be, so the next run jumps
straight there (rounded up to a power of 2) instead of halving repeatedly. The
energy check the user sees is a real measurement of the accuracy reached.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import sympy as sp

from .parser import make_symbols, parse_equation
from .schemas import ModelSpec

ENERGY_TARGET = 1e-6  # relative energy error the step control aims for (the sanity check allows 1e-5)
MAX_STEPS = 400_000
MAX_REFINE = 8  # step halvings

# Yoshida (1990) 4th-order triple jump: w1, w0, w1 with 2 w1 + w0 = 1.
_CBRT2 = 2.0 ** (1.0 / 3.0)
_W1 = 1.0 / (2.0 - _CBRT2)
_W0 = -_CBRT2 / (2.0 - _CBRT2)


@dataclass
class HamiltonianResult:
    success: bool
    message: str
    t: np.ndarray
    states: dict[str, np.ndarray]
    params_used: dict[str, float]
    initial_used: dict[str, float]
    energy: np.ndarray = field(default_factory=lambda: np.array([]))
    energy_error: float = 0.0
    poincare: Optional[dict] = None


@dataclass
class _Compiled:
    names: list[str]
    q_idx: list[int]
    p_idx: list[int]
    separable: bool
    rhs: object  # rhs(*y, *params) -> all derivatives
    dq: object  # dq(*y, *params) -> dH/dp (scalar math version, for the step loop)
    dp: object  # dp(*y, *params) -> -dH/dq (scalar math version)
    rhs_scalar: object  # all derivatives, scalar math version
    H: object  # H(*y, *params)
    scale: object  # sum p dH/dp: an energy scale (twice the kinetic energy for quadratic T)


def _scalar(args: list, exprs: list):
    """Fast scalar function; falls back to numpy if the math module lacks a function (e.g. sign)."""
    fast = sp.lambdify(args, exprs, "math")
    try:
        fast(*([0.5] * len(args)))
        return fast
    except (NameError, AttributeError, TypeError):
        slow = sp.lambdify(args, exprs, "numpy")
        return lambda *a: [float(v) for v in slow(*a)]
    except (ValueError, ZeroDivisionError, OverflowError):
        return fast  # the test point was just outside the domain; the function itself is fine


def _compile(spec: ModelSpec) -> _Compiled:
    h = spec.hamiltonian
    names = [s.name for s in spec.state_variables]
    params = [p.name for p in spec.parameters]
    syms = make_symbols([spec.independent_var, *names, *params])
    H = parse_equation(h.H, syms, context="Hamiltonian H")
    q_idx = [names.index(pr.q) for pr in h.pairs]
    p_idx = [names.index(pr.p) for pr in h.pairs]
    qs = [syms[names[i]] for i in q_idx]
    ps = [syms[names[i]] for i in p_idx]
    dHdp = [sp.diff(H, p) for p in ps]
    dHdq = [sp.diff(H, q) for q in qs]
    # Separable when no mixed second derivative survives: dH/dp depends only on p, dH/dq only on q.
    separable = all(not (set(qs) & e.free_symbols) for e in dHdp) and all(not (set(ps) & e.free_symbols) for e in dHdq)
    args = [syms[n] for n in names] + [syms[n] for n in params]
    rhs_by = {}
    for i, q in zip(q_idx, dHdp):
        rhs_by[i] = q
    for i, e in zip(p_idx, dHdq):
        rhs_by[i] = -e
    all_rhs = [rhs_by[i] for i in range(len(names))]
    return _Compiled(
        names=names,
        q_idx=q_idx,
        p_idx=p_idx,
        separable=separable,
        rhs=sp.lambdify(args, all_rhs, "numpy"),
        # The step loop works on a handful of floats; the math module is several times faster than
        # numpy for that, and the loop is where all the time goes.
        dq=_scalar(args, dHdp),
        dp=_scalar(args, [-e for e in dHdq]),
        rhs_scalar=_scalar(args, all_rhs),
        H=sp.lambdify(args, H, "numpy"),
        scale=sp.lambdify(args, sum(p * e for p, e in zip(ps, dHdp)), "numpy"),
    )


def _integrate(c: _Compiled, y0: np.ndarray, pv: list[float], dt: float, n_steps: int, deadline: float) -> np.ndarray:
    """Every step of the 4th-order composed method. Returns an array (n_steps + 1, n_states)."""
    n = len(y0)
    out = np.empty((n_steps + 1, n))
    out[0] = y0
    y = [float(v) for v in y0]
    qi, pi = c.q_idx, c.p_idx
    dq, dp, f = c.dq, c.dp, c.rhs_scalar
    hs = (_W1 * dt, _W0 * dt, _W1 * dt)

    def leapfrog(y: list[float], h: float) -> None:
        # In place: kick (half), drift, kick (half).
        k = dp(*y, *pv)
        for j, i in enumerate(pi):
            y[i] += 0.5 * h * k[j]
        d = dq(*y, *pv)
        for j, i in enumerate(qi):
            y[i] += h * d[j]
        k = dp(*y, *pv)
        for j, i in enumerate(pi):
            y[i] += 0.5 * h * k[j]

    def midpoint(y: list[float], h: float) -> None:
        f0 = f(*y, *pv)
        z = [y[i] + h * f0[i] for i in range(n)]
        for _ in range(60):
            fm = f(*[0.5 * (y[i] + z[i]) for i in range(n)], *pv)
            z_new = [y[i] + h * fm[i] for i in range(n)]
            if max(abs(z_new[i] - z[i]) for i in range(n)) <= 1e-13 * (1.0 + max(abs(v) for v in z_new)):
                y[:] = z_new
                return
            z = z_new
        raise ValueError("implicit midpoint iteration did not converge (step too large for this H)")

    base = leapfrog if c.separable else midpoint
    try:
        for k in range(1, n_steps + 1):
            for h in hs:
                base(y, h)
            out[k] = y
            if k % 1000 == 0:
                if not np.all(np.isfinite(out[k])):
                    raise ValueError(f"the solution blew up at t = {k * dt:.4g}")
                if time.monotonic() > deadline:
                    raise TimeoutError
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError(f"the solution blew up ({exc})") from None
    except ValueError as exc:
        if "math domain" in str(exc):
            raise ValueError("H was evaluated outside its domain (e.g. log or sqrt of a negative number)") from None
        raise
    if not np.all(np.isfinite(out)):
        raise ValueError("the solution blew up (NaN or infinity)")
    return out


def _energy(c: _Compiled, Y: np.ndarray, pv: list[float]) -> np.ndarray:
    with np.errstate(all="ignore"):
        e = c.H(*Y.T, *pv)
    return np.broadcast_to(np.asarray(e, dtype=float), (len(Y),)).copy()


def _relative_energy_error(c: _Compiled, Y: np.ndarray, pv: list[float]) -> tuple[np.ndarray, float]:
    E = _energy(c, Y, pv)
    with np.errstate(all="ignore"):
        two_t = np.abs(np.asarray(c.scale(*Y.T, *pv), dtype=float))
    # Relative to |E0|, or to the kinetic scale when E0 happens to be near zero.
    scale = max(abs(float(E[0])), float(np.max(two_t)) if two_t.size else 0.0, 1e-300)
    return E, float(np.max(np.abs(E - E[0])) / scale)


def poincare(spec: ModelSpec, t: np.ndarray, Y: np.ndarray) -> Optional[dict]:
    """Crossings of the section (variable = value, increasing), for 2+ degrees of freedom."""
    h = spec.hamiltonian
    if len(h.pairs) < 2:
        return None
    names = [s.name for s in spec.state_variables]
    sec = h.section or None
    var = sec.variable if sec else h.pairs[0].q
    val = sec.value if sec else 0.0
    # Plot the first other (q, p) pair, the classic choice (e.g. x = 0 section of Henon-Heiles -> (y, py)).
    other = next(pr for pr in h.pairs if var not in (pr.q, pr.p))
    j, a, b = names.index(var), names.index(other.q), names.index(other.p)
    s = Y[:, j] - val
    idx = np.where((s[:-1] < 0) & (s[1:] >= 0))[0]
    w = (-s[idx] / (s[idx + 1] - s[idx]))[:, None]
    pts = Y[idx] * (1 - w) + Y[idx + 1] * w
    return {
        "section": f"{var} = {val:g}, {var} increasing",
        "axes": [other.q, other.p],
        "x": pts[:, a].tolist(),
        "y": pts[:, b].tolist(),
        "t": (t[idx] * (1 - w[:, 0]) + t[idx + 1] * w[:, 0]).tolist(),
    }


def simulate_hamiltonian(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
) -> HamiltonianResult:
    from .solver import SOLVE_TIMEOUT_S, SimulationError, _merge_overrides

    c = _compile(spec)
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides({s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value")
    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    n_out = n_points or spec.time_span.n_points
    pv = [p[n] for n in (q.name for q in spec.parameters)]
    y0 = np.array([y0_map[n] for n in c.names], dtype=float)

    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    per_out = 1
    best = None
    while True:
        n_steps = (n_out - 1) * per_out
        dt = (t1 - t0) / n_steps
        try:
            Y = _integrate(c, y0, pv, dt, n_steps, deadline)
        except TimeoutError:
            if best is None:
                raise SimulationError(f"stopped after {SOLVE_TIMEOUT_S:g} s; shorten the run") from None
            break
        except ValueError as exc:
            if best is None:
                raise SimulationError(str(exc)) from None
            break
        E, err = _relative_energy_error(c, Y, pv)
        best = (Y, E, err, per_out, dt)
        if err <= ENERGY_TARGET or per_out >= 2**MAX_REFINE or 2 * n_steps > MAX_STEPS:
            break
        # error ~ dt^4: shrink the step by (err / target)^(1/4), with a 30% margin, as a power of 2.
        factor = 1.3 * (err / ENERGY_TARGET) ** 0.25 if np.isfinite(err) else 16.0
        jump = 2 ** int(np.ceil(np.log2(max(factor, 2.0))))
        per_out = min(per_out * jump, 2**MAX_REFINE, max(1, MAX_STEPS // (n_out - 1)))

    Y, E, err, per_out, dt = best
    t_all = t0 + dt * np.arange(len(Y))
    keep = slice(None, None, per_out)
    method = "leapfrog" if c.separable else "implicit midpoint"
    return HamiltonianResult(
        success=True,
        message=f"symplectic {method} (4th order), {len(Y) - 1} steps, energy error {err:.1e}",
        t=t_all[keep],
        states={n: Y[keep, i] for i, n in enumerate(c.names)},
        params_used=p,
        initial_used=y0_map,
        energy=E[keep],
        energy_error=err,
        poincare=poincare(spec, t_all, Y),
    )


def rk45_energy_drift(spec: ModelSpec, t_end: float) -> float:
    """For comparison in tests and the README: the energy error of the same run with RK45."""
    from scipy.integrate import solve_ivp

    c = _compile(spec)
    pv = [q.default for q in spec.parameters]
    y0 = np.array([s.initial_value for s in spec.state_variables], dtype=float)
    sol = solve_ivp(lambda t, y: np.asarray(c.rhs(*y, *pv), dtype=float), (0, t_end), y0, method="RK45", rtol=1e-6, atol=1e-9, dense_output=False)
    _, err = _relative_energy_error(c, sol.y.T, pv)
    return err
