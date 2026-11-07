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
from .schemas import LOOSE_TOLERANCE, ModelSpec, ValidationMetric, ValidationResult, ValidationTarget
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


def validate(spec: ModelSpec, result: SimulationResult) -> list[ValidationResult]:
    """One result per validation target (empty list if the spec has none)."""
    return [validate_target(spec, vt, result) for vt in spec.validation_targets]


def validate_target(spec: ModelSpec, vt: ValidationTarget, result: SimulationResult) -> ValidationResult:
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
