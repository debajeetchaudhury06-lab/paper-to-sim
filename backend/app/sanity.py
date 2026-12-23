"""Automatic physics sanity checks that need no number from the paper.

- conservation: a quantity the model's own equations conserve (S + I + R,
  energy, total heat with insulated ends) should stay constant. Drift beyond
  the tolerance points to a wrong extraction (a sign error, a missing term) or
  to numerical trouble.
- nonnegative: populations, concentrations and densities must not go negative.
- grid refinement (PDEs, on request): solve again on a grid about twice as fine
  and report how much the answer moves. Large changes mean the grid is too
  coarse for the features in the solution, so the plots should not be trusted.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from .parser import ParseError
from .schemas import ModelSpec, SanityResult

NONNEG_RTOL = 1e-6
REFINE_TOL = 0.01
REFINE_MAX_GRID = 1601
ENERGY_TOL = 1e-5  # Hamiltonian models: relative energy error allowed over the run


def _ode_series(spec: ModelSpec, result, expression: str) -> np.ndarray:
    from .validation import _evaluate_expression

    return _evaluate_expression(spec, result, expression)


def _pde_integral(spec: ModelSpec, result, expression: str) -> np.ndarray:
    from .validation import _pde_values

    vals = _pde_values(spec, result, expression)
    p = spec.pde
    periodic = p.fields[0].left.type == "periodic"
    if periodic:
        # The periodic grid omits x_max (it is x_min again): rectangle rule is exact for periodic data.
        h = result.x[1] - result.x[0]
        return vals.sum(axis=1) * h
    return np.trapezoid(vals, result.x, axis=1)


def conservation(spec: ModelSpec, result) -> list[SanityResult]:
    out = []
    for q in spec.conserved:
        try:
            series = _pde_integral(spec, result, q.expression) if spec.kind == "pde1d" else _ode_series(spec, result, q.expression)
        except ParseError as exc:
            out.append(SanityResult(kind="conservation", label=q.label, note=f"Bad expression: {exc}"))
            continue
        scale = max(abs(float(series[0])), float(np.mean(np.abs(series))), 1e-12)
        drift = float(np.max(np.abs(series - series[0])) / scale)
        what = f"∫ {q.expression} d{spec.pde.space_var}" if spec.kind == "pde1d" else q.expression
        out.append(
            SanityResult(
                kind="conservation",
                label=q.label,
                passed=drift <= q.tolerance,
                value=drift,
                tolerance=q.tolerance,
                note=f"{what} changed by at most {drift:.2e} (relative) over the run.",
            )
        )
    return out


def nonnegative(spec: ModelSpec, result) -> list[SanityResult]:
    out = []
    for name in spec.nonnegative:
        ens = getattr(result, "ensemble", None) or {}
        # Stochastic models: every path must stay non-negative, not just the mean.
        arr = result.fields[name] if spec.kind == "pde1d" else ens.get(name, result.states[name])
        lo = float(np.min(arr))
        scale = max(float(np.max(np.abs(arr))), 1e-12)
        ok = lo >= -NONNEG_RTOL * scale
        out.append(
            SanityResult(
                kind="nonnegative",
                label=f"{name} stays non-negative",
                passed=ok,
                value=lo,
                tolerance=-NONNEG_RTOL * scale,
                note=f"minimum value {lo:.4g}{' over all paths' if name in ens else ''}"
                + ("" if ok else " (negative: check the equations and initial values"
                   + ("; for noise, a coefficient that does not vanish at zero lets paths cross it" if name in ens else "")
                   + ")"),
            )
        )
    return out


def grid_refinement(spec: ModelSpec, result, params: dict, t_end: Optional[float]) -> SanityResult:
    from .pde import simulate_pde

    n = spec.pde.n_grid
    # Always refine (never coarsen): comparing with a coarser grid says nothing
    # about whether this one is fine enough. The check runs only on request,
    # so it may go past the normal grid limit.
    fine_n = min(2 * n - 1, REFINE_MAX_GRID)
    # model_copy skips validation, so the larger n_grid is allowed here on purpose.
    other = spec.model_copy(update={"pde": spec.pde.model_copy(update={"n_grid": fine_n})})
    # Compare at the middle and final saved times. The fine run is asked for
    # exactly those times: its output is capped to fewer frames, and matching
    # the nearest frame instead would compare a moving solution at two
    # different times.
    idx = sorted({(len(result.t) - 1) // 2, len(result.t) - 1})
    alt = simulate_pde(other, params=params, t_end=t_end, t_eval=result.t[idx])
    # Pass/fail uses the RMS change (relative to the field's range). The
    # worst single point is reported too, but not judged: a steep front
    # gives a large difference at one or two points even when the solution
    # as a whole is converged.
    worst_rms, worst_max, where = 0.0, 0.0, ""
    for name, base in result.fields.items():
        span = max(float(np.ptp(base)), 1e-12)
        for k, i_b in enumerate(idx):
            diff = np.interp(result.x, alt.x, alt.fields[name][k]) - base[i_b]
            d_rms = float(np.sqrt(np.mean(diff**2)) / span)
            worst_max = max(worst_max, float(np.max(np.abs(diff)) / span))
            if d_rms > worst_rms:
                worst_rms, where = d_rms, f"{name} at t = {result.t[i_b]:.3g}"
    ok = worst_rms <= REFINE_TOL
    return SanityResult(
        kind="grid_refinement",
        label=f"grid {n} vs {fine_n} points",
        passed=ok,
        value=worst_rms,
        tolerance=REFINE_TOL,
        note=f"RMS change {worst_rms:.2%} of the field's range ({where}); worst single point {worst_max:.2%}."
        + ("" if ok else " The grid is too coarse for this solution: increase n_grid."),
    )


def energy(spec: ModelSpec, result) -> list[SanityResult]:
    """Hamiltonian models always conserve H; the integrator measures the error at every step."""
    if spec.kind != "hamiltonian":
        return []
    err = float(getattr(result, "energy_error", 0.0))
    ok = err <= ENERGY_TOL
    return [
        SanityResult(
            kind="conservation",
            label="energy H (conserved by every Hamiltonian system)",
            passed=ok,
            value=err,
            tolerance=ENERGY_TOL,
            note=f"H changed by at most {err:.2e} (relative) over the run, measured at every integrator step."
            + ("" if ok else " The run is too long or H too stiff for the step limit: shorten the run."),
        )
    ]


def run_sanity(spec: ModelSpec, result, params: dict, t_end: Optional[float], refine: bool) -> list[SanityResult]:
    if spec.kind == "eigen":
        from .eigen import eigen_sanity

        return eigen_sanity(spec, result)  # refinement is cheap here, so it always runs
    out = energy(spec, result) + conservation(spec, result) + nonnegative(spec, result)
    if refine and spec.kind == "pde1d":
        try:
            out.append(grid_refinement(spec, result, params, t_end))
        except Exception as exc:  # a failed refinement should not break the main response
            out.append(SanityResult(kind="grid_refinement", label="grid refinement", note=f"could not run: {exc}"))
    return out
