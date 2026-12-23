"""Stochastic differential equations: an ensemble of paths, Milstein scheme.

dX_i = f_i(t, X) dt + g_i(t, X) dW_i   (Ito; one independent Wiener process per noisy state)

Each step: X_i += f_i dt + g_i dW_i + 1/2 g_i dg_i/dX_i (dW_i^2 - dt). The last
term is Milstein's correction, derived by SymPy; it makes the scheme strongly
first order (Euler-Maruyama is order 1/2), which matters for multiplicative
noise such as geometric Brownian motion. For additive noise it is zero and the
scheme is Euler-Maruyama. Cross terms (g_i depending on another noisy state)
are left out, which is exact for the common diagonal case.

All paths are advanced together with numpy. The random numbers come from a
fixed seed, so a run is reproducible and moving a slider reuses the same noise
(the plot changes smoothly instead of jumping to new random paths).
"""

from __future__ import annotations

import time
from typing import Optional

import numpy as np
import sympy as sp

from .parser import make_symbols, parse_equation
from .schemas import Ensemble, ModelSpec

SAMPLE_PATHS = 5  # sent to the browser for display


def _compile_sde(spec: ModelSpec):
    names = [s.name for s in spec.state_variables]
    params = [p.name for p in spec.parameters]
    tvar = spec.independent_var
    syms = make_symbols([tvar, *names, *params])
    args = [syms[tvar], *(syms[n] for n in names), *(syms[p] for p in params)]
    drift_by = {e.state: e.rhs for e in spec.equations}
    drift = [parse_equation(drift_by[n], syms, context=f"drift of {n}") for n in names]
    noise_by = {z.state: z.rhs for z in spec.noise}
    noisy = [n for n in names if n in noise_by]
    g = [parse_equation(noise_by[n], syms, context=f"noise of {n}") for n in noisy]
    dg = [sp.diff(gi, syms[n]) for gi, n in zip(g, noisy)]
    f_drift = [sp.lambdify(args, e, "numpy") for e in drift]
    f_g = [sp.lambdify(args, e, "numpy") for e in g]
    f_gdg = [sp.lambdify(args, gi * dgi, "numpy") if dgi != 0 else None for gi, dgi in zip(g, dg)]
    return names, params, f_drift, [names.index(n) for n in noisy], f_g, f_gdg


def simulate_sde(
    spec: ModelSpec,
    params: Optional[dict[str, float]] = None,
    initial: Optional[dict[str, float]] = None,
    t_end: Optional[float] = None,
    n_points: Optional[int] = None,
):
    from .solver import SOLVE_TIMEOUT_S, SimulationError, SimulationResult, _merge_overrides

    names, pnames, f_drift, noisy_idx, f_g, f_gdg = _compile_sde(spec)
    ens = spec.ensemble or Ensemble()
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    y0_map = _merge_overrides({s.name: s.initial_value for s in spec.state_variables}, initial or {}, "initial value")
    pv = [p[n] for n in pnames]
    t0 = spec.time_span.t_start
    t1 = spec.time_span.t_end if t_end is None else float(t_end)
    if t1 <= t0:
        raise SimulationError(f"t_end ({t1}) must be greater than t_start ({t0})")
    n_out = n_points or spec.time_span.n_points
    sub = ens.substeps
    dt = (t1 - t0) / ((n_out - 1) * sub)
    P = ens.paths
    rng = np.random.default_rng(ens.seed)
    X = np.tile(np.array([y0_map[n] for n in names], dtype=float)[:, None], (1, P))  # (states, paths)
    out = np.empty((len(names), n_out, P))
    out[:, 0, :] = X
    sq = np.sqrt(dt)
    deadline = time.monotonic() + SOLVE_TIMEOUT_S
    ones = np.ones(P)

    def ev(fn, t):
        return np.asarray(fn(t, *X, *pv), dtype=float) * ones  # broadcast constants to all paths

    with np.errstate(all="ignore"):
        for k in range(1, n_out):
            for j in range(sub):
                t = t0 + ((k - 1) * sub + j) * dt
                dW = rng.standard_normal((len(noisy_idx), P)) * sq
                inc = np.array([ev(fd, t) * dt for fd in f_drift])
                for m, i in enumerate(noisy_idx):
                    inc[i] += ev(f_g[m], t) * dW[m]
                    if f_gdg[m] is not None:
                        inc[i] += 0.5 * ev(f_gdg[m], t) * (dW[m] ** 2 - dt)
                X = X + inc
            if not np.all(np.isfinite(X)):
                bad = int(np.sum(~np.all(np.isfinite(X), axis=0)))
                raise SimulationError(
                    f"{bad} of {P} paths blew up by t = {t0 + k * sub * dt:.4g} (step {dt:.2g} may be too large: "
                    "raise substeps, or the model has no bounded solution)"
                )
            out[:, k, :] = X
            if k % 50 == 0 and time.monotonic() > deadline:
                raise SimulationError(f"stopped after {SOLVE_TIMEOUT_S:g} s; use fewer paths or points")

    t_out = np.linspace(t0, t1, n_out)
    res = SimulationResult(
        success=True,
        message=f"Milstein, {P} paths, {(n_out - 1) * sub} steps (dt = {dt:.3g}), seed {ens.seed}",
        t=t_out,
        states={n: out[i].mean(axis=1) for i, n in enumerate(names)},
        params_used=p,
        initial_used=y0_map,
    )
    res.ensemble = {n: out[i].T for i, n in enumerate(names)}  # (paths, times)
    return res
