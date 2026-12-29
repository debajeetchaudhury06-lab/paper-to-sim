"""Compile a ModelSpec into a numeric RHS and integrate it with solve_ivp."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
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


def equation_exprs(spec: ModelSpec, symbols: dict) -> list[sp.Expr]:
    """Parsed right-hand sides in state order.

    For delay equations, lag(x, tau) is replaced by x itself: that is the right
    model for fixed points (at an equilibrium x(t - tau) = x(t)) and for anything
    that only needs the undelayed shape of the equations. The delay solver uses
    the delayed form (see delay.py).
    """
    state_names = [s.name for s in spec.state_variables]
    rhs_by_state = {e.state: e.rhs for e in spec.equations}
    lags: dict = {}
    lag_states = set(state_names) if spec.kind == "dde" else None
    exprs = [
        parse_equation(
            rhs_by_state[name],
            symbols,
            context=f"equation for d{name}/d{spec.independent_var}",
            lag_states=lag_states,
            lags=lags if lag_states else None,
        )
        for name in state_names
    ]
    if lags:
        sub = {ph: symbols[st] for ph, (st, _) in lags.items()}
        exprs = [e.xreplace(sub) for e in exprs]
    return exprs


def compile_spec(spec: ModelSpec) -> CompiledModel:
    """Parse every equation and lambdify them into one numpy function."""
    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    tvar = spec.independent_var

    symbols = make_symbols([tvar, *state_names, *param_names])

    exprs = equation_exprs(spec, symbols)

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
    events: dict[str, list[float]] = field(default_factory=dict)
    # Stochastic models: every path, state name -> array (paths, times). `states` holds the mean.
    ensemble: dict[str, np.ndarray] = field(default_factory=dict)


def simulate(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
) -> SimulationResult:
    if not spec.extractable:
        raise SimulationError(f"model is not simulatable: {spec.not_extractable_reason}")
    if spec.kind == "eigen":
        from .eigen import simulate_eigen  # no time: an eigenproblem in x

        return simulate_eigen(spec, params)  # type: ignore[return-value]
    assert spec.time_span is not None  # guaranteed by ModelSpec validation
    if spec.kind == "pde1d":
        from .pde import simulate_pde  # PDE path: method of lines

        return simulate_pde(spec, params=params, t_end=t_end, n_points=n_points)  # type: ignore[return-value]

    if spec.kind == "network":
        from .network_solver import simulate_network

        return simulate_network(spec, params, initial, t_end, n_points)  # type: ignore[return-value]
    if spec.kind == "map":
        return _simulate_map(spec, params, initial, t_end)
    if spec.kind == "hamiltonian":
        from .hamiltonian import simulate_hamiltonian  # symplectic integrator

        return simulate_hamiltonian(spec, params, initial, t_end, n_points)  # type: ignore[return-value]

    if spec.events:
        return _simulate_with_events(spec, params, initial, t_end, n_points)
    if spec.kind == "dde":
        from .delay import simulate_dde

        return simulate_dde(spec, params, initial, t_end, n_points)
    if spec.kind == "sde":
        from .stochastic import simulate_sde

        return simulate_sde(spec, params, initial, t_end, n_points)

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


# ---------- event-driven models (impacts, spikes and resets, switches) ----------

MAX_EVENTS = 5000
# Events piling up: once the gap between consecutive events is below ZENO_SPAN * (run length) and has
# been shrinking for ZENO_COUNT events, the events accumulate at a finite time (Zeno behaviour). A
# genuinely periodic event at that rate would need 1e7 events per run, far beyond MAX_EVENTS anyway.
ZENO_SPAN = 1e-7
ZENO_COUNT = 5


def _compile_events(spec: ModelSpec, model: CompiledModel):
    names = model.state_names
    params = model.param_names
    tvar = spec.independent_var
    syms = make_symbols([tvar, *names, *params])
    args = [syms[tvar], *(syms[n] for n in names), *(syms[n] for n in params)]
    conds, resets = [], []
    for ev in spec.events:
        g = parse_equation(ev.condition, syms, context=f"condition of event '{ev.name}'")
        conds.append(sp.lambdify(args, g, modules="numpy"))
        rs = []
        for r in ev.reset:
            e = parse_equation(r.value, syms, context=f"reset of {r.state} in event '{ev.name}'")
            rs.append((names.index(r.state), sp.lambdify(args, e, modules="numpy")))
        resets.append(rs)
    return conds, resets


def _simulate_with_events(
    spec: ModelSpec,
    params: Optional[dict[str, float]],
    initial: Optional[dict[str, float]],
    t_end: Optional[float],
    n_points: Optional[int],
) -> SimulationResult:
    """Integrate piece by piece: stop at each event, apply its reset, restart.

    The state just before and just after each jump are both stored at the event
    time, so plots show the jump as vertical. Restarting right on the event
    surface would re-detect the same crossing, so each piece first takes a tiny
    step with event detection off.
    """
    model = compile_spec(spec)
    conds, resets = _compile_events(spec, model)
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides({s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value")
    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    grid = np.linspace(t0, t1, n_points or spec.time_span.n_points)
    pv = [p[n] for n in model.param_names]
    method = spec.solver_hints.method or ("LSODA" if spec.solver_hints.stiff else "RK45")
    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    calls = 0

    def f(t: float, y: np.ndarray) -> np.ndarray:
        nonlocal calls
        calls += 1
        if calls % 200 == 0 and time.monotonic() > deadline:
            raise _Timeout
        return np.asarray(model.rhs(t, *y, *pv), dtype=float)

    def make_event(k: int):
        def g(t, y):
            return float(conds[k](t, *y, *pv))

        g.terminal = True
        g.direction = {"rising": 1, "falling": -1, "both": 0}[spec.events[k].direction]
        return g

    ev_funcs = [make_event(k) for k in range(len(spec.events))]
    base_nudge = 1e-9 * (t1 - t0)

    ts: list[float] = [t0]
    ys: list[np.ndarray] = [np.array([y0_map[n] for n in model.state_names], dtype=float)]
    fired: dict[str, list[float]] = {e.name: [] for e in spec.events}
    all_times: list[float] = []
    note = ""
    t_cur, y_cur = t0, ys[0].copy()

    def solve(a, b, y, events, t_eval):
        try:
            with np.errstate(all="ignore"):
                return solve_ivp(f, (a, b), y, method=method, t_eval=t_eval, events=events, rtol=1e-9, atol=1e-11)
        except _Timeout:
            raise SimulationError(f"solver stopped after {SOLVE_TIMEOUT_S:g} s ({len(all_times)} events so far)") from None
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            raise SimulationError(f"solver crashed: {exc}") from None

    while t_cur < t1:
        if all_times:
            # Step off the event surface without event detection. Keep the step far shorter than the gap
            # between the last two events, so a whole event can never hide inside it.
            gap = all_times[-1] - all_times[-2] if len(all_times) > 1 else np.inf
            nudge = min(base_nudge, 1e-3 * gap) if gap > 0 else base_nudge
            b = min(t_cur + nudge, t1)
            sol = solve(t_cur, b, y_cur, None, None)
            t_cur, y_cur = b, sol.y[:, -1]
            if t_cur >= t1:
                break
        sol = solve(t_cur, t1, y_cur, ev_funcs, grid[grid > t_cur])
        if not sol.success:
            raise SimulationError(f"solver failed: {sol.message}")
        # With t_eval, a piece that ends at an event before the next grid point has no saved points.
        sol_t = np.asarray(sol.t, dtype=float).ravel()
        if sol_t.size:
            ts.extend(sol_t.tolist())
            ys.extend(np.asarray(sol.y, dtype=float).reshape(len(y_cur), -1).T)
        if sol.status != 1:
            break
        # Earliest event in this piece (several can fire at the same time: apply them in order).
        hits = [(float(te[0]), k) for k, te in enumerate(sol.t_events) if len(te)]
        t_e = min(h[0] for h in hits)
        k_hit = [k for te, k in hits if te - t_e <= 1e-12 * (1 + abs(t_e))]
        y_e = sol.y_events[k_hit[0]][0].copy()
        ts.append(t_e)
        ys.append(y_e.copy())
        stop = False
        for k in k_hit:
            ev = spec.events[k]
            fired[ev.name].append(t_e)
            all_times.append(t_e)
            old = y_e.copy()
            for i, fn in resets[k]:
                y_e[i] = float(fn(t_e, *old, *pv))
            stop = stop or ev.terminal
        if not np.all(np.isfinite(y_e)):
            raise SimulationError(f"a reset produced NaN or infinity at t = {t_e:.6g}")
        ts.append(t_e)
        ys.append(y_e.copy())
        t_cur, y_cur = t_e, y_e
        if stop:
            note = f"; stopped by terminal event at t = {t_e:.6g}"
            break
        if len(all_times) >= MAX_EVENTS:
            note = f"; stopped after {MAX_EVENTS} events at t = {t_e:.6g}"
            break
        gaps = np.diff(all_times[-(ZENO_COUNT + 1) :])
        if (
            len(gaps) == ZENO_COUNT
            and gaps[-1] <= ZENO_SPAN * (t1 - t0)
            and np.all(np.diff(gaps) <= 0)
        ):
            note = (
                f"; events piled up at t = {t_e:.6g} (Zeno behaviour: infinitely many events before a finite time), "
                "so the run stops there"
            )
            break

    Y = np.array(ys)
    if not np.all(np.isfinite(Y)):
        raise SimulationError("solution contains NaN or infinity (the system probably blew up)")
    T = np.array(ts)
    return SimulationResult(
        success=True,
        message=f"solved with {method}, {len(all_times)} events{note}",
        t=T,
        states={name: Y[:, i] for i, name in enumerate(model.state_names)},
        params_used=p,
        initial_used=y0_map,
        events=fired,
    )
