"""Solve kind 'network': N coupled units, one numpy array operation per term.

The state vector is every field one after another: [theta_1..theta_N, v_1..v_N].
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import scipy.sparse as sps
from scipy.integrate import solve_ivp
from scipy.special import ndtri

from . import solver as base
from .network_parser import Coupling, Env, Fn, Names, Node, compile_node, neighbours, parse_indexed
from .parser import ParseError
from .schemas import CouplingSpec, ModelSpec, NodeValues
from .solver import SimulationError

MAX_CELLS = 40_000  # node values sent to the browser per run, all fields together
WORK_CELLS = 2_000_000  # nodes x times handled at once when computing observables


@dataclass
class NetworkResult:
    success: bool
    message: str
    t: np.ndarray
    states: dict[str, np.ndarray]  # observables, one series each: checks and plots read these
    params_used: dict[str, float]
    initial_used: dict[str, float]
    t_nodes: np.ndarray  # thinned times for the per-node arrays
    nodes: dict[str, np.ndarray]  # field -> (times, N)
    node_parameters: dict[str, np.ndarray]  # name -> (N,)
    frames_per_cycle: Optional[float] = None  # how well t_nodes resolves the motion; None if nothing oscillates
    events: dict[str, list[float]] = field(default_factory=dict)
    ensemble: dict[str, np.ndarray] = field(default_factory=dict)


def build_coupling(c: CouplingSpec, n: int) -> Coupling:
    if c.topology == "all_to_all":
        return Coupling(n, None, {"none": 1.0, "size": 1.0 / n, "degree": 1.0 / (n - 1)}[c.normalize])
    if c.topology == "matrix":
        m = sps.csr_array(np.array(c.matrix, dtype=float))
    else:
        if c.topology == "edges":
            e = [(int(i) - 1, int(j) - 1, w) for i, j, w in c.edges]
            if not c.directed:
                e += [(j, i, w) for i, j, w in e if i != j]
            r, k, w = (np.array(v) for v in zip(*e)) if e else (np.zeros(0, int), np.zeros(0, int), np.zeros(0))
        else:
            ids = np.arange(n)
            r_, k_ = [], []
            if c.topology in ("ring", "chain"):
                for d in range(1, c.neighbors + 1):
                    for s in (d, -d):
                        j = ids + s
                        ok = np.ones(n, bool) if c.topology == "ring" else (j >= 0) & (j < n)
                        r_.append(ids[ok]), k_.append(j[ok] % n)
            else:  # lattice2d
                row, col = np.divmod(ids, c.cols)
                for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    a, b = row + dr, col + dc
                    ok = np.ones(n, bool) if c.periodic else (a >= 0) & (a < c.rows) & (b >= 0) & (b < c.cols)
                    r_.append(ids[ok]), k_.append((a % c.rows * c.cols + b % c.cols)[ok])
            r, k = np.concatenate(r_), np.concatenate(k_)
            w = np.ones(r.size)
        m = sps.csr_array((w.astype(float), (r, k)), shape=(n, n))
    if c.normalize == "size":
        m = m / n
    elif c.normalize == "degree":
        deg = np.asarray(abs(m).sum(axis=1)).ravel()
        m = sps.diags_array(np.divide(1.0, deg, out=np.zeros(n), where=deg > 0)) @ m
    return Coupling(n, sps.csr_array(m))


def node_values(v: NodeValues, g, scalars: dict[str, float], what: str) -> np.ndarray:
    n = g.size
    if v.values is not None:
        out = np.array(v.values, dtype=float)
    else:
        def number(text: str, free: Optional[str]) -> np.ndarray:
            node = parse_indexed(text, Names(frozenset(scalars), size=n, size_name=g.size_name), free, what)
            x = compile_node(node, n, {}, "periodic", frozenset())(Env(scalars, {}), {free: None})
            return np.broadcast_to(np.asarray(x, dtype=float).reshape(-1), (n,)).copy()

        with np.errstate(all="ignore"):
            if v.expr is not None:
                out = number(v.expr, g.index)
            else:
                d = v.dist
                a, b = number(d.a, None), number(d.b, None)
                if (b[0] <= a[0]) if d.type == "uniform" else (b[0] < 0):
                    raise SimulationError(f"{what}: the distribution's width must be positive")
                rng = np.random.default_rng(d.seed)
                u = rng.permutation((np.arange(n) + 0.5) / n) if d.sampling == "quantile" else rng.random(n)
                if d.type == "uniform":
                    out = a + (b - a) * u
                else:
                    out = a + b * (ndtri(u) if d.type == "normal" else np.tan(np.pi * (u - 0.5)))
    if not np.all(np.isfinite(out)):
        raise SimulationError(f"{what}: some node values are not finite")
    return out


@dataclass
class CompiledNetwork:
    fields: list[str]
    rhs: list[Fn]
    observables: dict[str, Fn]
    equations: list[Node]
    couplings: dict[str, Coupling]
    plan: list[str]  # how each pair sum is evaluated


def compile_network(spec: ModelSpec) -> CompiledNetwork:
    g = spec.network
    fields = [f.name for f in g.fields]
    names = Names(
        scalars=frozenset({spec.independent_var, *(p.name for p in spec.parameters)}),
        arrays=frozenset({*fields, *(p.name for p in g.node_parameters)}),
        couplings=frozenset(c.name for c in g.couplings),
        size=g.size, size_name=g.size_name,
    )
    coup = {c.name: build_coupling(c, g.size) for c in g.couplings}
    by_field = {e.state: e.rhs for e in g.equations}
    plan: list[str] = []

    def comp(node: Node) -> Fn:
        return compile_node(node, g.size, coup, g.boundary, frozenset(fields), plan)

    eqs = [parse_indexed(by_field[f], names, g.index, f"equation for d{f}[{g.index}]/dt") for f in fields]
    obs = {o.name: comp(parse_indexed(o.expression, names, None, f"observable '{o.name}'")) for o in g.observables}
    plan.clear()  # keep only the sums the solver calls
    return CompiledNetwork(fields, [comp(e) for e in eqs], obs, eqs, coup, plan)


def _setup(spec: ModelSpec, p: dict[str, float]):
    g = spec.network
    fixed = {q.name: node_values(q.value, g, p, f"node parameter '{q.name}'")[:, None] for q in g.node_parameters}
    y0 = np.concatenate([node_values(f.initial, g, p, f"initial value of '{f.name}'") for f in g.fields])
    return fixed, y0


def _rhs(model: CompiledNetwork, spec: ModelSpec, p: dict[str, float], fixed: dict[str, np.ndarray]):
    n, tvar, sel = spec.network.size, spec.independent_var, {spec.network.index: None}
    scalars, arrays = dict(p), dict(fixed)
    env = Env(scalars, arrays)

    def f(t: float, y: np.ndarray) -> np.ndarray:
        scalars[tvar] = t
        for k, name in enumerate(model.fields):
            arrays[name] = y[k * n : (k + 1) * n, None]
        out = np.empty(y.size)
        for k, fn in enumerate(model.rhs):
            out[k * n : (k + 1) * n] = np.asarray(fn(env, sel)).reshape(-1)  # a length-1 result fills the row
        return out

    return f


def jac_pattern(model: CompiledNetwork, spec: ModelSpec) -> Optional[sps.csr_array]:
    """Which node can influence which, for implicit solvers. None if every node reads every other."""
    n, m = spec.network.size, None
    pat = sps.eye_array(n, format="csr")
    ids = np.arange(n)
    for eq in model.equations:
        shifts, coup, dense = neighbours(eq)
        if dense or any(model.couplings[c].matrix is None for c in coup):
            return None
        for s in shifts - {0}:
            j = ids + s
            ok = np.ones(n, bool) if spec.network.boundary == "periodic" else (j >= 0) & (j < n)
            pat = pat + sps.csr_array((np.ones(ok.sum()), (ids[ok], j[ok] % n)), shape=(n, n))
        for c in coup:
            pat = pat + abs(model.couplings[c].matrix)
    m = len(model.fields)
    return sps.csr_array(sps.kron(np.ones((m, m)), pat != 0))


def is_phase(units: str) -> bool:
    return units.strip().lower() in ("rad", "radian", "radians")


def cycles(t: np.ndarray, y: np.ndarray, phase: bool) -> float:
    """Oscillations over the samples for a fast (90th percentile) node. y: (N, times).

    A phase counts turns of 2 pi; anything else counts turning points, two per oscillation.
    """
    if phase:
        per_node = np.abs(np.diff(y, axis=1)).sum(axis=1) / (2 * np.pi)
    else:
        d = np.diff(y, axis=1)
        moving = np.ptp(y, axis=1) > 1e-9 * (1 + np.abs(y).max())
        per_node = ((d[:, 1:] * d[:, :-1] < 0).sum(axis=1) / 2) * moving
    return float(np.percentile(per_node, 90))


def check_network(spec: ModelSpec) -> None:
    """Parse everything and evaluate the right-hand side once at the defaults. Used by spec validation."""
    p = {q.name: q.default for q in spec.parameters}
    try:
        model = compile_network(spec)
        fixed, y0 = _setup(spec, p)
        with np.errstate(all="ignore"):
            dy = _rhs(model, spec, p, fixed)(spec.time_span.t_start, y0)
    except SimulationError as exc:
        raise ParseError(str(exc)) from None
    if not np.all(np.isfinite(dy)):
        raise ParseError("the network equations give NaN or infinity at the initial state")


def simulate_network(
    spec: ModelSpec, params: Optional[dict[str, float]] = None, initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None, n_points: Optional[int] = None, node_window: Optional[list[float]] = None,
) -> NetworkResult:
    """`node_window` [a, b] spends the whole budget of per-node frames on that part of the run. Observables,
    and so every check, always cover the whole run at the same times."""
    if initial:
        raise SimulationError("network models set initial values per node in the spec, not one by one")
    p = base._merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    model = compile_network(spec)
    fixed, y0 = _setup(spec, p)
    f = _rhs(model, spec, p, fixed)
    t0, t1 = spec.time_span.t_start, spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    t_eval = np.linspace(t0, t1, n_points or spec.time_span.n_points)
    frames = max(2, MAX_CELLS // y0.size)
    if node_window is not None:
        a, b = node_window
        if not (t0 <= a < b <= t1 * (1 + 1e-12)):
            raise SimulationError(f"node_window [{a:g}, {b:g}] must lie inside the run [{t0:g}, {t1:g}]")
        t_nodes = np.linspace(a, min(b, t1), min(frames, 1000))
    else:
        t_nodes = t_eval[np.unique(np.linspace(0, t_eval.size - 1, min(t_eval.size, frames)).round().astype(int))]
    t_all = np.union1d(t_eval, t_nodes)  # asking for more output times does not change the solver's steps

    # Stiff and sparse: BDF with the known pattern needs a handful of RHS calls per Jacobian instead of N.
    method, opts = spec.solver_hints.method or "DOP853", {}
    if spec.solver_hints.stiff or method in ("BDF", "Radau"):
        pattern = jac_pattern(model, spec)
        method = spec.solver_hints.method or ("BDF" if pattern is not None else "LSODA")
        if pattern is not None and method in ("BDF", "Radau"):
            opts["jac_sparsity"] = pattern

    deadline = time.monotonic() + base.SOLVE_TIMEOUT_S

    def guarded(t: float, y: np.ndarray) -> np.ndarray:
        if time.monotonic() > deadline:
            raise base._Timeout
        return f(t, y)

    with np.errstate(all="ignore"):
        try:
            sol = solve_ivp(guarded, (t0, t1), y0, method=method, t_eval=t_all, rtol=1e-8, atol=1e-10, **opts)
        except base._Timeout:
            raise SimulationError(
                f"solver stopped after {base.SOLVE_TIMEOUT_S:g} s with {method}. Use fewer nodes, a shorter run, or "
                "set solver_hints.stiff"
            ) from None
        except (ValueError, FloatingPointError) as exc:
            raise SimulationError(f"solver crashed: {exc}") from None
    if not sol.success:
        raise SimulationError(f"solver failed: {sol.message}")
    if not np.all(np.isfinite(sol.y)):
        raise SimulationError("solution contains NaN or infinity (the system probably blew up)")

    n, tvar = spec.network.size, spec.independent_var
    y_all = sol.y.reshape(len(model.fields), n, -1)
    y = y_all[:, :, np.searchsorted(t_all, t_eval)]
    y_nodes = y_all[:, :, np.searchsorted(t_all, t_nodes)]
    nt = t_eval.size
    states = {k: np.empty(nt) for k in model.observables}
    step = max(1, WORK_CELLS // max(n, max((c.matrix.nnz for c in model.couplings.values() if c.matrix is not None), default=n)))
    with np.errstate(all="ignore"):
        for a in range(0, nt, step):
            s = slice(a, a + step)
            env = Env({**p, tvar: t_eval[s]}, {**fixed, **{q: y[k][:, s] for k, q in enumerate(model.fields)}})
            for name, fn in model.observables.items():
                states[name][s] = np.asarray(fn(env, {})).reshape(-1)
    for name, v in states.items():
        if not np.all(np.isfinite(v)):
            raise SimulationError(f"observable '{name}' is NaN or infinite somewhere in the run")

    # Count oscillations on the finest samples there are, so a coarse frame grid cannot hide them.
    inside = (t_all >= t_nodes[0]) & (t_all <= t_nodes[-1])
    turns = max(cycles(t_all[inside], y_all[k][:, inside], is_phase(q.units)) for k, q in enumerate(
        next(f for f in spec.network.fields if f.name == name) for name in model.fields))
    return NetworkResult(
        success=True,
        message=f"solved {y0.size} equations with {method}, {sol.nfev} RHS evaluations",
        t=t_eval, states=states, params_used=p, initial_used={},
        t_nodes=t_nodes, nodes={q: y_nodes[k].T for k, q in enumerate(model.fields)},
        node_parameters={k: v[:, 0] for k, v in fixed.items()},
        frames_per_cycle=t_nodes.size / turns if turns >= 1 else None,
    )
