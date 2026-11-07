"""Compare a simulation against the number the paper reports.

The spec's ValidationTarget says what to measure (an expression of states,
parameters and t) and how to reduce it over time (a metric). We evaluate that
on the solved trajectory and compare with expected_value.

Peaks are refined with a 3-point parabola, so the result does not depend much
on how coarse the output grid is. Without that, a time-of-peak check on a
500-point grid would report grid spacing as model error.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import sympy as sp

from .parser import ParseError, make_symbols, parse_equation
from .schemas import AnalysisResult, CurveComparison, LOOSE_TOLERANCE, ModelSpec, ValidationMetric, ValidationResult, ValidationTarget
from .solver import SimulationResult

DEFAULT_TOLERANCE = 0.05


def _refine_peak(t: np.ndarray, y: np.ndarray, i: int) -> tuple[float, float]:
    """Parabola through points i-1, i, i+1. Returns (t_peak, y_peak)."""
    if i <= 0 or i >= len(y) - 1:
        return float(t[i]), float(y[i])
    y0, y1, y2 = y[i - 1], y[i], y[i + 1]
    denom = y0 - 2 * y1 + y2
    if denom == 0 or not np.isfinite(denom):
        return float(t[i]), float(y1)
    delta = 0.5 * (y0 - y2) / denom  # in units of grid steps, within [-0.5, 0.5] for a real peak
    if abs(delta) > 1:
        return float(t[i]), float(y1)
    h = 0.5 * (t[i + 1] - t[i - 1])
    return float(t[i] + delta * h), float(y1 - 0.25 * (y0 - y2) * delta)


def _first_local_max(y: np.ndarray) -> Optional[int]:
    for i in range(1, len(y) - 1):
        if y[i] > y[i - 1] and y[i] >= y[i + 1]:
            return i
    return None


def _evaluate_expression(spec: ModelSpec, result: SimulationResult, expression: str) -> np.ndarray:
    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    tvar = spec.independent_var
    symbols = make_symbols([tvar, *state_names, *param_names])

    expr = parse_equation(expression, symbols, context="validation expression")
    args = [symbols[tvar], *(symbols[n] for n in state_names), *(symbols[n] for n in param_names)]
    f = sp.lambdify(args, expr, modules="numpy")

    with np.errstate(all="ignore"):
        values = f(
            result.t,
            *(result.states[n] for n in state_names),
            *(result.params_used[n] for n in param_names),
        )
    # A constant expression comes back as a scalar.
    return np.broadcast_to(np.asarray(values, dtype=float), result.t.shape)


def _pde_values(spec: ModelSpec, result, expression: str) -> np.ndarray:
    """The expression over the whole (t, x) grid of a PDE solution, shape (n_t, n_x)."""
    from .pde import pde_symbols

    p = spec.pde
    syms = pde_symbols(spec)
    names = [f.name for f in p.fields]
    params = [q.name for q in spec.parameters]
    expr = parse_equation(expression, syms, context="validation expression")
    args = [syms[spec.independent_var], syms[p.space_var], *(syms[n] for n in names)]
    args += [syms[f"{n}_x"] for n in names] + [syms[f"{n}_xx"] for n in names] + [syms[q] for q in params]
    f = sp.lambdify(args, expr, modules="numpy")
    T, X = np.meshgrid(result.t, result.x, indexing="ij")
    u = [result.fields[n] for n in names]
    ux = [np.gradient(a, result.x, axis=1) for a in u]
    uxx = [np.gradient(a, result.x, axis=1) for a in ux]
    with np.errstate(all="ignore"):
        v = f(T, X, *u, *ux, *uxx, *(result.params_used[q] for q in params))
    return np.broadcast_to(np.asarray(v, dtype=float), T.shape)


def _at_x(result, values: np.ndarray, x: float) -> np.ndarray:
    """Time series at position x (linear interpolation between grid points)."""
    return np.array([np.interp(x, result.x, row) for row in values])


def _at_time(result, values: np.ndarray, t: float) -> np.ndarray:
    """Profile over x at time t (linear interpolation between saved times)."""
    i = int(np.clip(np.searchsorted(result.t, t), 1, len(result.t) - 1))
    t0, t1 = result.t[i - 1], result.t[i]
    w = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
    return (1 - w) * values[i - 1] + w * values[i]


def _measure(metric: ValidationMetric, t: np.ndarray, y: np.ndarray, at_time: Optional[float]) -> float:
    if metric in (ValidationMetric.max, ValidationMetric.time_of_max):
        tp, yp = _refine_peak(t, y, int(np.argmax(y)))
        return yp if metric == ValidationMetric.max else tp

    if metric in (ValidationMetric.min, ValidationMetric.time_of_min):
        tp, yp = _refine_peak(t, -y, int(np.argmin(y)))
        return -yp if metric == ValidationMetric.min else tp

    if metric in (ValidationMetric.first_local_max, ValidationMetric.time_of_first_local_max):
        i = _first_local_max(y)
        if i is None:
            raise ValueError("no local maximum in the simulated time span")
        tp, yp = _refine_peak(t, y, i)
        return yp if metric == ValidationMetric.first_local_max else tp

    if metric == ValidationMetric.final_value:
        return float(y[-1])

    if metric == ValidationMetric.value_at:
        assert at_time is not None  # enforced by the schema
        if not (t[0] <= at_time <= t[-1]):
            raise ValueError(f"at_time {at_time} is outside the simulated span [{t[0]:g}, {t[-1]:g}]")
        return float(np.interp(at_time, t, y))

    raise ValueError(f"unknown metric {metric}")


def validate(
    spec: ModelSpec, result: SimulationResult, analysis: Optional[AnalysisResult] = None
) -> list[ValidationResult]:
    """One result per validation target (empty list if the spec has none)."""
    needs_fp = any(vt.metric == ValidationMetric.equilibrium_value for vt in spec.validation_targets)
    if needs_fp and analysis is None:
        from .analysis import analyze  # local import: analysis imports solver, solver is light

        analysis = analyze(spec, result.params_used, result)
    return [validate_target(spec, vt, result, analysis) for vt in spec.validation_targets]


def _equilibrium_value(
    spec: ModelSpec, result: SimulationResult, analysis: Optional[AnalysisResult], expression: str, expected: float
) -> float:
    if analysis is None or not analysis.autonomous:
        raise ValueError("the model has no fixed points (it depends explicitly on time)")
    if not analysis.fixed_points:
        raise ValueError("no fixed points were found to compare with")
    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    symbols = make_symbols([spec.independent_var, *state_names, *param_names])
    expr = parse_equation(expression, symbols, context="validation expression")
    f = sp.lambdify([symbols[n] for n in state_names] + [symbols[n] for n in param_names], expr, modules="numpy")
    p_vals = [result.params_used[n] for n in param_names]
    values = [float(f(*[fp.coords[n] for n in state_names], *p_vals)) for fp in analysis.fixed_points]
    return min(values, key=lambda v: abs(v - expected))


def validate_target(
    spec: ModelSpec, vt: ValidationTarget, result: SimulationResult, analysis: Optional[AnalysisResult] = None
) -> ValidationResult:
    base = {
        "metric": vt.metric.value if vt.metric else None,
        "expression": vt.expression,
        "expected": vt.expected_value,
        "quantity": vt.quantity,
        "units": vt.units,
        "location_in_paper": vt.location_in_paper,
        "at_time": vt.at_time,
    }

    if vt.expected_value is None:
        return ValidationResult(checkable=False, note="The paper's value is not given as a number.", **base)
    if not vt.expression or vt.metric is None:
        return ValidationResult(
            checkable=False,
            note="The target does not say what to measure (expression and metric). Add them to check automatically.",
            **base,
        )

    if spec.kind == "pde1d":
        if vt.metric == ValidationMetric.equilibrium_value:
            return ValidationResult(
                checkable=False, note="equilibrium_value checks are for ODE models; use final_value at a position", **base
            )
        try:
            y = _at_x(result, _pde_values(spec, result, vt.expression), vt.at_x)
        except ParseError as exc:
            return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)
        if not np.all(np.isfinite(y)):
            return ValidationResult(checkable=False, note="The validation expression is NaN or infinite somewhere.", **base)
        try:
            computed = _measure(vt.metric, result.t, y, vt.at_time)
        except ValueError as exc:
            return ValidationResult(checkable=False, note=str(exc), **base)
        return _compare(vt, computed, base)

    if vt.metric == ValidationMetric.equilibrium_value:
        try:
            computed = _equilibrium_value(spec, result, analysis, vt.expression, vt.expected_value)
        except ParseError as exc:
            return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)
        except ValueError as exc:
            return ValidationResult(checkable=False, note=str(exc), **base)
        return _compare(vt, computed, base)

    try:
        y = _evaluate_expression(spec, result, vt.expression)
    except ParseError as exc:
        return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)

    if not np.all(np.isfinite(y)):
        return ValidationResult(checkable=False, note="The validation expression is NaN or infinite somewhere.", **base)

    try:
        computed = _measure(vt.metric, result.t, y, vt.at_time)
    except ValueError as exc:
        return ValidationResult(checkable=False, note=str(exc), **base)

    return _compare(vt, computed, base)


def _compare(vt: ValidationTarget, computed: float, base: dict) -> ValidationResult:
    tol = vt.tolerance if vt.tolerance is not None else DEFAULT_TOLERANCE
    expected = vt.expected_value
    if expected == 0:
        error, kind = abs(computed), "absolute"
    else:
        error, kind = abs(computed - expected) / abs(expected), "relative"

    note = "" if vt.tolerance is not None else f"No tolerance in the spec, using {DEFAULT_TOLERANCE:.0%}."
    return ValidationResult(
        checkable=True,
        note=note,
        computed=computed,
        error=error,
        error_kind=kind,
        tolerance=tol,
        loose_tolerance=tol > LOOSE_TOLERANCE,
        tolerance_reason=vt.tolerance_reason,
        passed=bool(error <= tol),
        **base,
    )


# ---------- reference curves (paper figure / fitted formula overlay) ----------

CLOSE, FAIR = 0.05, 0.15


def compare_curves(spec: ModelSpec, result: SimulationResult) -> list[CurveComparison]:
    """Overlay each reference curve on the simulation and score the match.

    Score = RMS difference at the paper's points divided by the range of the
    paper curve (normalised RMSE), so it is unit-free: 5% means the simulated
    curve sits within a few percent of the figure's height on average.
    """
    out = []
    pde = spec.kind == "pde1d"
    for c in spec.reference_curves:
        base = {"label": c.label, "expression": c.expression, "kind": c.kind, "source": c.source}
        pts = np.asarray(c.points, dtype=float)
        profile = pde and c.at_time is not None  # points are [x, value]
        axis = result.x if profile else result.t
        try:
            if pde:
                vals = _pde_values(spec, result, c.expression)
                y = _at_time(result, vals, c.at_time) if profile else _at_x(result, vals, c.at_x)
            else:
                y = _evaluate_expression(spec, result, c.expression)
        except ParseError as exc:
            out.append(CurveComparison(checkable=False, note=f"Bad curve expression: {exc}", **base))
            continue
        a0, a1 = float(axis[0]), float(axis[-1])
        inside = (pts[:, 0] >= a0) & (pts[:, 0] <= a1)
        common = {
            "paper_t": pts[:, 0].tolist(),
            "paper_y": pts[:, 1].tolist(),
            "sim_y": np.where(np.isfinite(y), y, np.nan).tolist(),
            "axis": "x" if profile else "t",
            "sim_axis": np.asarray(axis, dtype=float).tolist(),
        }
        if inside.sum() < 2:
            what = "domain" if profile else "simulated time span"
            out.append(
                CurveComparison(
                    checkable=False,
                    note=f"The paper's points lie outside the {what} [{a0:g}, {a1:g}].",
                    **base,
                    **common,
                )
            )
            continue
        ref_t, ref_y = pts[inside, 0], pts[inside, 1]
        sim_at = np.interp(ref_t, axis, y)
        span = float(ref_y.max() - ref_y.min()) or (abs(float(ref_y.mean())) or 1.0)
        nrmse = float(np.sqrt(np.mean((sim_at - ref_y) ** 2)) / span)
        verdict = "close" if nrmse <= CLOSE else "fair" if nrmse <= FAIR else "poor"
        note = "" if inside.all() else f"{int((~inside).sum())} point(s) outside the simulated range were ignored."
        if c.kind == "digitized":
            note = (note + " " if note else "") + "Points were read off a figure, so expect a few percent of reading error."
        out.append(
            CurveComparison(
                checkable=True, nrmse=nrmse, verdict=verdict, points_used=int(inside.sum()), note=note, **base, **common
            )
        )
    return out
