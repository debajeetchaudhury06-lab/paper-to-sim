"""solve_ivp with two switches that only the diagnosis of a failed check uses.

Every solver in the app calls `solve_ivp` from here. Normally it is SciPy's. Inside `using(...)` it can
- solve with tighter tolerances ("is our own numerical error the reason?"), or
- take fixed steps with a simple textbook scheme ("is the paper's own method the reason?").

A context variable carries the choice, so the solvers need no extra arguments and nothing leaks into
other requests.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

import numpy as np
from scipy.integrate import solve_ivp as _scipy_solve_ivp

SCHEMES = ("euler", "symplectic_euler", "leapfrog", "midpoint", "heun", "rk4")
SPLIT_SCHEMES = ("symplectic_euler", "leapfrog")
MAX_FIXED_STEPS = 200_000
MAX_SPLIT_STATES = 1000


@dataclass(frozen=True)
class Override:
    tighter: float = 1.0
    scheme: Optional[str] = None
    step: Optional[float] = None


_override: ContextVar[Override] = ContextVar("solver_override", default=Override())


@contextmanager
def using(override: Override) -> Iterator[None]:
    token = _override.set(override)
    try:
        yield
    finally:
        _override.reset(token)


@dataclass
class FixedStepResult:
    """The parts of SciPy's result that the solvers read."""

    t: np.ndarray
    y: np.ndarray
    nfev: int
    success: bool = True
    status: int = 0
    message: str = ""
    t_events: list = field(default_factory=list)
    y_events: list = field(default_factory=list)


def solve_ivp(fun: Callable, t_span, y0, *, rtol: float, atol: float, t_eval=None, events=None, **kw):
    o = _override.get()
    if o.scheme is not None:
        if kw.get("dense_output"):
            raise ValueError("a fixed-step scheme is not available for this kind of model")
        return _fixed(fun, t_span, np.asarray(y0, dtype=float), o.scheme, float(o.step), t_eval, events)
    if o.tighter > 1:
        # SciPy refuses rtol below about 2e-14.
        rtol, atol = max(rtol / o.tighter, 3e-14), atol / o.tighter
    return _scipy_solve_ivp(fun, t_span, y0, rtol=rtol, atol=atol, t_eval=t_eval, events=events, **kw)


def split_states(f: Callable, t: float, y: np.ndarray) -> np.ndarray:
    """True for the states a leapfrog scheme kicks (velocities), False for those it drifts (positions).

    Leapfrog needs two groups where each group's rate depends only on the other. Which state depends on
    which is read off by nudging one state at a time around a generic point.
    """
    n = y.size
    if n > MAX_SPLIT_STATES:
        raise ValueError(f"leapfrog is limited to {MAX_SPLIT_STATES} states here")
    scale = 1.0 + np.abs(y)
    base_y = y + scale * np.random.default_rng(1).uniform(0.01, 0.1, n)
    base = np.asarray(f(t, base_y), dtype=float)
    dep = np.zeros((n, n), bool)  # dep[i, j]: the rate of i depends on j
    for j in range(n):
        z = base_y.copy()
        z[j] += 1e-3 * scale[j]
        d = np.abs(np.asarray(f(t, z), dtype=float) - base)
        dep[:, j] = ~(d <= 1e-13 * (1.0 + np.abs(base)))
    link = dep | dep.T
    side = np.full(n, -1)
    kicked = np.zeros(n, bool)
    for start in range(n):
        if side[start] >= 0:
            continue
        side[start], todo, part = 0, [start], [start]
        while todo:
            i = todo.pop()
            for j in np.flatnonzero(link[i]):
                if side[j] < 0:
                    side[j] = 1 - side[i]
                    todo.append(j)
                    part.append(j)
                elif side[j] == side[i]:
                    raise ValueError("this scheme needs forces that do not depend on velocity, and this model has some that do")
        g = [np.array([i for i in part if side[i] == s], dtype=int) for s in (0, 1)]
        # Positions have the simple rate x' = v. On a tie (a harmonic oscillator) the later group is the velocity.
        kicked[g[0] if g[1].size == 0 or dep[g[0]].sum() > dep[g[1]].sum() else g[1]] = True
    return kicked


def _fixed(fun, t_span, y0, scheme, h, t_eval, events) -> FixedStepResult:
    if scheme not in SCHEMES or not h > 0:
        raise ValueError(f"unknown scheme '{scheme}' or a step that is not positive")
    a, b = map(float, t_span)
    n = max(1, int(np.ceil((b - a) / h - 1e-9)))
    if n > MAX_FIXED_STEPS:
        raise ValueError(f"the paper's step needs {n:,} steps, more than the limit of {MAX_FIXED_STEPS:,}")
    calls = 0

    def f(t, y):
        nonlocal calls
        calls += 1
        return np.asarray(fun(t, y), dtype=float)

    t, y = a, y0.copy()
    if scheme in SPLIT_SCHEMES:
        v = split_states(f, a, y0)
        x = ~v
        force = f(a, y)[v]
    ts, ys = [a], [y.copy()]
    g_old = [g(a, y) for g in events or []]
    hit = None
    for k in range(1, n + 1):
        t_new = min(a + k * h, b)
        d = t_new - t
        if scheme == "euler":
            y = y + d * f(t, y)
        elif scheme == "midpoint":
            y = y + d * f(t + d / 2, y + d / 2 * f(t, y))
        elif scheme == "heun":
            k1 = f(t, y)
            y = y + d / 2 * (k1 + f(t_new, y + d * k1))
        elif scheme == "rk4":
            k1 = f(t, y)
            k2 = f(t + d / 2, y + d / 2 * k1)
            k3 = f(t + d / 2, y + d / 2 * k2)
            y = y + d / 6 * (k1 + 2 * k2 + 2 * k3 + f(t_new, y + d * k3))
        else:
            y = y.copy()
            y[v] += (d if scheme == "symplectic_euler" else d / 2) * force
            y[x] += d * f(t, y)[x]
            force = f(t_new, y)[v]
            if scheme == "leapfrog":
                y[v] += d / 2 * force
        if not np.all(np.isfinite(y)):
            raise ValueError(f"the scheme blew up at t = {t_new:.4g}")
        for i, g in enumerate(events or []):
            new, way = g(t_new, y), getattr(g, "direction", 0)
            if (g_old[i] < 0 <= new and way >= 0) or (g_old[i] > 0 >= new and way <= 0):
                w = g_old[i] / (g_old[i] - new)
                if hit is None or w < hit[1]:
                    hit = (i, w)
            g_old[i] = new
        if hit is not None:
            i, w = hit
            y = ys[-1] + w * (y - ys[-1])
            t_new = t + w * d
        t = t_new
        ts.append(t)
        ys.append(y.copy())
        if hit is not None:
            break
    T, Y = np.array(ts), np.array(ys).T
    out = FixedStepResult(T, Y, calls)
    if t_eval is not None:
        # Straight lines between steps: a peak then lands on a step, as it does in a table of steps.
        keep = np.asarray(t_eval, dtype=float)
        keep = keep[keep <= t]
        out.t = keep
        out.y = np.array([np.interp(keep, T, row) for row in Y]).reshape(len(y0), -1)
    if events:
        out.t_events = [np.array([t]) if hit and i == hit[0] else np.array([]) for i in range(len(events))]
        out.y_events = [y[None, :].copy() if hit and i == hit[0] else np.empty((0, len(y0))) for i in range(len(events))]
        out.status = 1 if hit else 0
    return out
