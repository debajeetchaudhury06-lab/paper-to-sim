"""Compare a simulation against the number the paper reports.

The spec's ValidationTarget says what to measure (an expression of states,
parameters and t) and how to reduce it over time (a metric). We evaluate that
on the solved trajectory and compare with expected_value.

Peaks are refined with a 3-point parabola, so the result does not depend much
on how coarse the output grid is. Without that, a time-of-peak check on a
500-point grid would report grid spacing as model error.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import numpy as np
import sympy as sp

from .provenance import COUNTED, figure_band, level_of
from .parser import ParseError, make_symbols, parse_equation
from . import metrics
from .schemas import EVENT_METRICS, STEADY_METRICS, AnalysisResult, CurveComparison, LOOSE_TOLERANCE, ModelSpec, ValidationMetric, ValidationResult, ValidationTarget
from .solver import SimulationResult

if TYPE_CHECKING:
    from .chaos import Chaos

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


def _evaluate_expression(
    spec: ModelSpec, result: SimulationResult, expression: str, statistic: Optional[str] = None
) -> np.ndarray:
    """The expression along the run. For stochastic models it is evaluated on every path and reduced
    across paths at each time by `statistic` (mean by default)."""
    ens = getattr(result, "ensemble", None) or {}
    if ens:
        return _ensemble_statistic(spec, result, expression, statistic or "mean")
    # Network models: the observables play the role of the states.
    state_names = list(result.states) if spec.kind == "network" else [s.name for s in spec.state_variables]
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


def _ensemble_statistic(spec: ModelSpec, result: SimulationResult, expression: str, statistic: str) -> np.ndarray:
    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    tvar = spec.independent_var
    symbols = make_symbols([tvar, *state_names, *param_names])
    expr = parse_equation(expression, symbols, context="validation expression")
    args = [symbols[tvar], *(symbols[n] for n in state_names), *(symbols[n] for n in param_names)]
    f = sp.lambdify(args, expr, modules="numpy")
    ens = result.ensemble
    shape = ens[state_names[0]].shape  # (paths, times)
    with np.errstate(all="ignore"):
        vals = np.broadcast_to(
            np.asarray(
                f(result.t[None, :], *(ens[n] for n in state_names), *(result.params_used[n] for n in param_names)),
                dtype=float,
            ),
            shape,
        )
    if statistic == "variance":
        return vals.var(axis=0, ddof=1)
    if statistic == "std":
        return vals.std(axis=0, ddof=1)
    return vals.mean(axis=0)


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


def _measure(vt: ValidationTarget, t: np.ndarray, y: np.ndarray, discrete: bool = False) -> float:
    metric, at_time = vt.metric, vt.at_time
    M = ValidationMetric

    if metric == M.orbit_period:
        if vt.t_window is not None:
            y = y[metrics.window_mask(t, vt.t_window, skip_transient=False)]
        return metrics.orbit_period(y)

    # A map's iterates are the whole story: there is nothing between n and n + 1 to refine into.
    refine = (lambda tt, yy, i: (float(tt[i]), float(yy[i]))) if discrete else _refine_peak

    if metric.value in STEADY_METRICS or metric in (M.growth_rate, M.decay_rate, M.time_average, M.rms):
        m = metrics.window_mask(t, vt.t_window, skip_transient=metric.value in STEADY_METRICS)
        tw, yw = t[m], y[m]
        if metric == M.period:
            return metrics.period(tw, yw, vt.level)
        if metric == M.frequency:
            return 1.0 / metrics.period(tw, yw, vt.level)
        if metric == M.angular_frequency:
            return 2 * np.pi / metrics.period(tw, yw, vt.level)
        if metric == M.spectral_peak:
            return metrics.spectral_peak(tw, yw)
        if metric == M.amplitude:
            return metrics.amplitude(yw)
        if metric == M.oscillation_count:
            return metrics.oscillation_count(yw)
        if metric == M.growth_rate:
            return metrics.growth_rate(tw, yw)
        if metric == M.decay_rate:
            return -metrics.growth_rate(tw, yw)
        if metric == M.time_average:
            return metrics.time_average(tw, yw)
        return metrics.rms(tw, yw)

    if vt.t_window is not None:
        # Peak-type metrics also respect an explicit window.
        m = metrics.window_mask(t, vt.t_window, skip_transient=False)
        t, y = t[m], y[m]

    if metric in (M.max, M.time_of_max):
        tp, yp = refine(t, y, int(np.argmax(y)))
        return yp if metric == M.max else tp

    if metric in (M.min, M.time_of_min):
        tp, yp = refine(t, -y, int(np.argmin(y)))
        return -yp if metric == M.min else tp

    if metric in (M.first_local_max, M.time_of_first_local_max):
        i = _first_local_max(y)
        if i is None:
            raise ValueError("no local maximum in the simulated time span")
        tp, yp = refine(t, y, i)
        return yp if metric == M.first_local_max else tp

    if metric == M.final_value:
        return float(y[-1])

    if metric == M.value_at:
        assert at_time is not None  # enforced by the schema
        if not (t[0] <= at_time <= t[-1]):
            raise ValueError(f"at_time {at_time} is outside the simulated span [{t[0]:g}, {t[-1]:g}]")
        return float(np.interp(at_time, t, y))

    raise ValueError(f"metric {metric.value} cannot be applied to a single time series")


def printed_tolerance(printed: Optional[str], expected: float) -> Optional[float]:
    """Relative half-unit of the last printed digit: '48.3' -> 0.05/48.3. None if unusable."""
    if not printed:
        return None
    text = printed.strip().replace(",", "").replace("−", "-")
    try:
        value = float(text)
    except ValueError:
        return None
    mant, _, exp = text.lower().partition("e")
    decimals = len(mant.split(".")[1]) if "." in mant else 0
    half_unit = 0.5 * 10.0 ** (-decimals) * 10.0 ** (int(exp) if exp else 0)
    if value == 0 or expected == 0:
        return None
    # Ignore a printed value that is not the expected value (e.g. still in table units x10).
    if abs(value - expected) > 0.01 * abs(expected):
        return None
    return half_unit / abs(value)


def validate(
    spec: ModelSpec, result: SimulationResult, analysis: Optional[AnalysisResult] = None, chaos: Optional["Chaos"] = None
) -> list[ValidationResult]:
    """One result per validation target (empty list if the spec has none). With `chaos` (from chaos.assess),
    late values of a chaotic run are marked as not comparable."""
    needs_fp = any(vt.metric == ValidationMetric.equilibrium_value for vt in spec.validation_targets)
    if needs_fp and analysis is None:
        from .analysis import analyze  # local import: analysis imports solver, solver is light

        analysis = analyze(spec, result.params_used, result)
    out = [validate_target(spec, vt, result, analysis) for vt in spec.validation_targets]
    if chaos is not None:
        for vt, r in zip(spec.validation_targets, out):
            _judge_chaos(spec, vt, r, result, chaos)
    return out


def _judge_chaos(spec: ModelSpec, vt: ValidationTarget, r: ValidationResult, result: SimulationResult, chaos: "Chaos") -> None:
    from .chaos import STEADY, late_reason

    if not r.checkable or r.computed is None:
        return
    first = None
    if vt.metric == ValidationMetric.first_local_max:
        first = _measure(vt.model_copy(update={"metric": ValidationMetric.time_of_first_local_max}), result.t,
                         _evaluate_expression(spec, result, vt.expression), discrete=spec.kind == "map")
    # The gap is a fraction of the state's range, the tolerance a fraction of the value: the same order of size.
    tol = r.tolerance if r.tolerance is not None else DEFAULT_TOLERANCE
    why = late_reason(chaos, vt, r.computed, tol, float(result.t[-1]), first)
    if why:
        r.comparable, r.counted, r.passed, r.in_band, r.band = False, False, None, None, None
        r.note = why
        return
    halves: list[float] = []
    if vt.metric == ValidationMetric.lyapunov and vt.t_window is None:
        halves = list(chaos.halves)
    elif vt.metric in STEADY and vt.expression:
        a, b = vt.t_window or (float(result.t[0]), float(result.t[-1]))
        if vt.t_window is None and vt.metric.value in STEADY_METRICS:
            a += metrics.DEFAULT_SKIP * (b - a)
        y, m = _evaluate_expression(spec, result, vt.expression), 0.5 * (a + b)
        try:
            halves = [_measure(vt.model_copy(update={"t_window": w}), result.t, y, spec.kind == "map") for w in ([a, m], [m, b])]
        except ValueError:
            return
    if halves and abs(halves[0] - halves[1]) > tol * (abs(vt.expected_value) or 1.0):
        warn = (f"Not settled: the two halves of the run give {halves[0]:.4g} and {halves[1]:.4g}, further apart than this check "
                "allows. Use a longer run.")
        r.note = f"{r.note} {warn}".strip()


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
    """Measure one check, compare it, and say where the paper's number came from."""
    r = _validate_target(spec, vt, result, analysis)
    r.level, r.level_text = level_of(spec, vt)
    r.counted = r.level in COUNTED
    if r.level == "figure" and r.checkable:
        half = figure_band(vt)
        r.band = [vt.expected_value - half, vt.expected_value + half]
        r.in_band = bool(abs(r.computed - vt.expected_value) <= half)
        r.passed, r.tolerance, r.tolerance_source, r.loose_tolerance, r.note = None, None, None, False, ""
    return r


def _validate_target(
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
        "event": vt.event,
        "mode": vt.mode,
    }
    if spec.kind == "eigen":
        return _eigen_check(spec, vt, result, base)

    if vt.expected_value is None:
        return ValidationResult(checkable=False, note="The paper's value is not given as a number.", **base)
    if vt.metric is None or (
        not vt.expression and vt.metric != ValidationMetric.lyapunov and vt.metric.value not in EVENT_METRICS
    ):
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
        if vt.metric == ValidationMetric.front_speed:
            try:
                vals = _pde_values(spec, result, vt.expression)
                m = metrics.window_mask(result.t, vt.t_window, skip_transient=False) if vt.t_window else (
                    result.t >= result.t[0] + 0.5 * (result.t[-1] - result.t[0])
                )
                computed = metrics.front_speed(result.t[m], result.x, vals[m], vt.level)
            except (ParseError, ValueError) as exc:
                return ValidationResult(checkable=False, note=str(exc), **base)
            return _compare(vt, computed, base)
        try:
            y = _at_x(result, _pde_values(spec, result, vt.expression), vt.at_x)
        except ParseError as exc:
            return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)
        if not np.all(np.isfinite(y)):
            return ValidationResult(checkable=False, note="The validation expression is NaN or infinite somewhere.", **base)
        try:
            computed = _measure(vt, result.t, y)
        except ValueError as exc:
            return ValidationResult(checkable=False, note=str(exc), **base)
        return _compare(vt, computed, base)

    if vt.metric.value in EVENT_METRICS:
        try:
            computed = _event_metric(vt, result)
        except ValueError as exc:
            return ValidationResult(checkable=False, note=str(exc), **base)
        return _compare(vt, computed, base)

    if vt.metric == ValidationMetric.lyapunov:
        try:
            computed = _lyapunov(spec, result, vt)
        except (ValueError, ParseError) as exc:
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
        y = _evaluate_expression(spec, result, vt.expression, vt.statistic)
    except ParseError as exc:
        return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)

    if not np.all(np.isfinite(y)):
        return ValidationResult(checkable=False, note="The validation expression is NaN or infinite somewhere.", **base)

    try:
        computed = _measure(vt, result.t, y, discrete=spec.kind == "map")
    except ValueError as exc:
        return ValidationResult(checkable=False, note=str(exc), **base)

    return _compare(vt, computed, base)


def _compare(vt: ValidationTarget, computed: float, base: dict) -> ValidationResult:
    tol = vt.tolerance if vt.tolerance is not None else DEFAULT_TOLERANCE
    source = "spec" if vt.tolerance is not None else "default"
    floor = printed_tolerance(vt.printed_value, vt.expected_value) if vt.expected_value else None
    if floor is not None:
        if vt.tolerance is None:
            # No tolerance given: the printed precision (with a little room for numerics) decides.
            tol, source = max(2 * floor, 0.002), "printed digits"
        elif floor > tol:
            # A tolerance tighter than the paper's own rounding cannot be met fairly.
            tol, source = floor, "printed digits"
    expected = vt.expected_value
    if expected == 0:
        error, kind = abs(computed), "absolute"
    else:
        error, kind = abs(computed - expected) / abs(expected), "relative"

    if source == "default":
        note = f"No tolerance in the spec, using {DEFAULT_TOLERANCE:.0%}."
    elif source == "printed digits":
        note = f"Tolerance {tol:.2%} set from the precision of the printed value '{vt.printed_value}'."
    else:
        note = ""
    return ValidationResult(
        checkable=True,
        note=note,
        computed=computed,
        error=error,
        error_kind=kind,
        tolerance=tol,
        # Only a tolerance someone chose can be loose. One set by the paper's own rounding ("1.5" is
        # good to 7%) is as tight as the printed number allows.
        loose_tolerance=source == "spec" and tol > LOOSE_TOLERANCE,
        tolerance_source=source,
        tolerance_reason=vt.tolerance_reason,
        passed=bool(error <= tol),
        **base,
    )


# ---------- reference curves (paper figure / fitted formula overlay) ----------

CLOSE, FAIR = 0.05, 0.15
TABLE_TOLERANCE = 0.02


def _eigen_check(spec: ModelSpec, vt: ValidationTarget, result, base: dict) -> ValidationResult:
    """An eigenvalue of one mode, optionally through an expression in lam (e.g. sqrt(lam) for a frequency)."""
    vals = getattr(result, "values", np.array([]))
    if vt.mode is None or vt.mode > len(vals):
        return ValidationResult(
            checkable=False, note=f"mode {vt.mode} was not found (only {len(vals)} real eigenvalues)", **base
        )
    lam = float(vals[vt.mode - 1])
    if not vt.expression:
        return _compare(vt, lam, base)
    e = spec.eigen
    params = [p.name for p in spec.parameters]
    names = sorted({"lam", e.eigenvalue_name})
    syms = make_symbols(names + params)
    try:
        expr = parse_equation(vt.expression, syms, context="eigenvalue check expression")
    except ParseError as exc:
        return ValidationResult(checkable=False, note=f"Bad validation expression: {exc}", **base)
    f = sp.lambdify([*(syms[n] for n in names), *(syms[p] for p in params)], expr, "numpy")
    with np.errstate(all="ignore"):
        computed = float(f(*([lam] * len(names)), *(result.params_used[p] for p in params)))
    if not np.isfinite(computed):
        return ValidationResult(checkable=False, note=f"{vt.expression} is not finite for lam = {lam:.6g}", **base)
    return _compare(vt, computed, base)


def compare_curves(
    spec: ModelSpec, result: SimulationResult, chaos: Optional["Chaos"] = None
) -> list[CurveComparison]:
    """Overlay each reference curve on the simulation and score the match.

    Score = RMS difference at the paper's points divided by the range of the
    paper curve (normalised RMSE), so it is unit-free: 5% means the simulated
    curve sits within a few percent of the figure's height on average.
    """
    if spec.kind == "eigen":
        return []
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
            out.append(CurveComparison(checkable=False, is_check=c.kind == "table", note=f"Bad curve expression: {exc}", **base))
            continue
        a0, a1 = float(axis[0]), float(axis[-1])
        inside = (pts[:, 0] >= a0) & (pts[:, 0] <= a1)
        fair = None
        if chaos is not None:
            fair = chaos.fair_until(c.tolerance if c.kind == "table" and c.tolerance else TABLE_TOLERANCE)
        too_late = int(np.sum(inside & (pts[:, 0] > fair))) if fair is not None else 0
        if too_late:
            inside &= pts[:, 0] <= fair
        common = {
            "paper_t": pts[:, 0].tolist(),
            "paper_y": pts[:, 1].tolist(),
            "sim_y": np.where(np.isfinite(y), y, np.nan).tolist(),
            "axis": "x" if profile else "t",
            "sim_axis": np.asarray(axis, dtype=float).tolist(),
        }
        if inside.sum() < 2:
            what = "domain" if profile else "simulated time span"
            where = f"The paper's points lie outside the {what} [{a0:g}, {a1:g}]."
            if too_late:
                where = f"Not comparable: the motion is chaotic, and the paper's points lie after about t = {fair:.3g}, where runs differ anyway."
            out.append(
                CurveComparison(
                    checkable=False,
                    is_check=c.kind == "table",
                    note=where,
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
        table = {}
        if c.kind == "table":
            tol = c.tolerance if c.tolerance is not None else TABLE_TOLERANCE
            table = {
                "is_check": True,
                "passed": bool(nrmse <= tol),
                "tolerance": tol,
                "max_error": float(np.max(np.abs(sim_at - ref_y)) / span),
            }
        outside = int((~inside).sum()) - too_late
        note = f"{outside} point(s) outside the simulated range were ignored." if outside else ""
        if too_late:
            note += f" {too_late} point(s) after about t = {fair:.3g} were left out: the motion is chaotic, so they cannot be compared."
            note = note.strip()
        if c.kind == "digitized":
            note = (note + " " if note else "") + "Points were read off a figure, so expect a few percent of reading error."
        out.append(
            CurveComparison(
                checkable=True,
                nrmse=nrmse,
                verdict=verdict,
                points_used=int(inside.sum()),
                note=note,
                **base,
                **common,
                **table,
            )
        )
    return out


def _event_metric(vt: ValidationTarget, result: SimulationResult) -> float:
    """Counts, rates and times of a named event (spikes, impacts, switchings) inside the window."""
    times = np.asarray(getattr(result, "events", {}).get(vt.event, []), dtype=float)
    a, b = vt.t_window if vt.t_window is not None else (float(result.t[0]), float(result.t[-1]))
    times = times[(times >= a) & (times <= b)]
    M = vt.metric.value
    if M == "event_count":
        return float(len(times))
    if M == "event_rate" and len(times) == 0:
        return 0.0  # never fired in the window: a rate of zero is a measurement, not a failure
    if len(times) == 0:
        raise ValueError(f"event '{vt.event}' never happened in [{a:g}, {b:g}]")
    if M == "first_event_time":
        return float(times[0])
    if M == "last_event_time":
        return float(times[-1])
    if len(times) < 2:
        raise ValueError(f"event '{vt.event}' happened only once in [{a:g}, {b:g}]; an interval needs two")
    mean = float(np.mean(np.diff(times)))
    return mean if M == "mean_event_interval" else 1.0 / mean


def _lyapunov(spec: ModelSpec, result: SimulationResult, vt: ValidationTarget) -> float:
    from . import solver as solver_mod

    state_names = [s_.name for s_ in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    syms = make_symbols([spec.independent_var, *state_names, *param_names])
    rhs = {e.state: e.rhs for e in spec.equations}
    exprs = [parse_equation(rhs[n], syms, context=f"equation for {n}") for n in state_names]
    x0 = np.array([result.initial_used[n] for n in state_names], dtype=float)
    if spec.kind == "map":
        return metrics.map_lyapunov(
            exprs,
            [syms[n] for n in state_names],
            syms[spec.independent_var],
            {syms[n]: result.params_used[n] for n in param_names},
            x0,
            int(result.t[0]),
            int(result.t[-1]),
            vt.t_window,
        )
    import time as _time

    deadline = _time.monotonic() + solver_mod.SOLVE_TIMEOUT_S
    calls = [0]

    def check():
        calls[0] += 1
        if calls[0] % 500 == 0 and _time.monotonic() > deadline:
            raise ValueError(f"Lyapunov computation stopped after {solver_mod.SOLVE_TIMEOUT_S:g} s")

    return metrics.lyapunov(
        exprs,
        [syms[n] for n in state_names],
        syms[spec.independent_var],
        {syms[n]: result.params_used[n] for n in param_names},
        x0,
        float(result.t[0]),
        float(result.t[-1]),
        vt.t_window,
        check,
    )
