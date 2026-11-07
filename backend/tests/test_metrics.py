import numpy as np
import pytest
from pydantic import ValidationError

from app.analysis import analyze
from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import printed_tolerance, validate


def ode(eqs, params, ics, t_end, n, targets):
    return ModelSpec.model_validate(
        {
            "title": "t",
            "state_variables": [{"name": k, "initial_value": v} for k, v in ics.items()],
            "parameters": [{"name": k, "default": v, "min": -100, "max": 1000} for k, v in params.items()],
            "equations": [{"state": k, "rhs": v} for k, v in eqs.items()],
            "time_span": {"t_start": 0, "t_end": t_end, "n_points": n},
            "validation_targets": targets,
            "confidence": {"level": "high"},
        }
    )


def T(metric, expr, expected, **kw):
    return {"quantity": metric, "metric": metric, "expression": expr, "expected_value": expected, **kw}


def check(spec, **params):
    return validate(spec, simulate(spec, params=params))


VDP = {"x": "y", "y": "mu*(1-x**2)*y - x"}
LORENZ = {"X": "sigma*(Y-X)", "Y": "r*X - Y - X*Z", "Z": "X*Y - b*Z"}
LP = {"sigma": 10, "r": 28, "b": 8 / 3}


def test_van_der_pol_period_and_amplitude():
    # Literature: T(mu=1) = 6.6632868593, amplitude 2.00862.
    s = ode(VDP, {"mu": 1.0}, {"x": 2.0, "y": 0.0}, 100, 4000, [T("period", "x", 6.6632868593, tolerance=1e-4), T("amplitude", "x", 2.00862, tolerance=1e-4)])
    assert [v.passed for v in check(s)] == [True, True]


def test_frequency_and_angular_frequency():
    s = ode({"x": "v", "v": "-w**2*x"}, {"w": 3.0}, {"x": 1.0, "v": 0.0}, 20, 4000, [T("frequency", "x", 3 / (2 * np.pi), tolerance=1e-4), T("angular_frequency", "x", 3.0, tolerance=1e-4)])
    assert all(v.passed for v in check(s))


def test_period_with_level_and_window():
    s = ode({"x": "v", "v": "-x"}, {}, {"x": 1.0, "v": 0.0}, 50, 3000, [T("period", "x", 2 * np.pi, level=0.5, t_window=[10, 50], tolerance=1e-4)])
    assert check(s)[0].passed


def test_period_needs_two_cycles():
    s = ode({"x": "v", "v": "-x"}, {}, {"x": 1.0, "v": 0.0}, 5, 500, [T("period", "x", 6.28)])
    v = check(s)[0]
    assert not v.checkable and "need at least 2" in v.note


def test_decay_rate_uses_envelope():
    s = ode({"x": "v", "v": "-x - c*v"}, {"c": 0.2}, {"x": 1.0, "v": 0.0}, 60, 3000, [T("decay_rate", "x", 0.1, tolerance=1e-3)])
    assert check(s)[0].passed


def test_growth_rate_monotone():
    s = ode({"x": "a*x"}, {"a": 0.7}, {"x": 1e-3}, 5, 500, [T("growth_rate", "x", 0.7, tolerance=1e-4)])
    assert check(s)[0].passed


def test_time_average_and_rms():
    s = ode({"x": "v", "v": "-x"}, {}, {"x": 1.0, "v": 0.0}, 20 * np.pi, 5000, [T("time_average", "x", 0.0, tolerance=1e-3), T("rms", "x", 1 / np.sqrt(2), tolerance=1e-3)])
    v = check(s)
    assert v[0].error_kind == "absolute" and v[0].passed and v[1].passed


def test_oscillation_count_in_window():
    s = ode({"x": "v", "v": "-x"}, {}, {"x": 1.0, "v": 0.0}, 40, 4000, [T("oscillation_count", "x", 3.0, t_window=[1, 20], tolerance=0)])
    assert check(s)[0].computed == 3.0  # peaks at 2pi, 4pi, 6pi


@pytest.mark.parametrize("r", [10.0, 0.5])
def test_lyapunov_matches_jacobian_when_stable(r):
    # Two independent methods must agree: the tangent-space exponent and the
    # largest real eigenvalue of the Jacobian at the attracting fixed point.
    s = ode(LORENZ, LP, {"X": 1, "Y": 1, "Z": 1}, 60, 2000, [{"quantity": "l", "metric": "lyapunov", "expected_value": 1.0}])
    res = simulate(s, params={"r": r})
    lam = validate(s, res)[0].computed
    a = analyze(s, res.params_used, res)
    attractor = min(a.fixed_points, key=lambda fp: sum((fp.coords[k] - res.states[k][-1]) ** 2 for k in "XYZ"))
    assert lam == pytest.approx(max(e[0] for e in attractor.eigenvalues), abs=5e-3)


def test_lyapunov_lorenz_chaotic():
    s = ode(LORENZ, LP, {"X": 1, "Y": 1, "Z": 1}, 300, 2000, [{"quantity": "l", "metric": "lyapunov", "expected_value": 0.9056, "tolerance": 0.03}])
    v = check(s)[0]
    assert v.passed, v.computed


def test_front_speed_fisher_kpp():
    s = ModelSpec.model_validate(
        {
            "title": "fisher",
            "kind": "pde1d",
            "pde": {
                "x_min": -10,
                "x_max": 110,
                "n_grid": 401,
                "fields": [{"name": "u", "initial": "exp(-x**2)", "left": {"type": "neumann", "value": "0"}, "right": {"type": "neumann", "value": "0"}}],
                "equations": [{"field": "u", "rhs": "D*u_xx + r*u*(1 - u)"}],
            },
            "parameters": [{"name": "D", "default": 1, "min": 0.1, "max": 5}, {"name": "r", "default": 1, "min": 0.1, "max": 5}],
            "time_span": {"t_start": 0, "t_end": 45, "n_points": 181},
            # Theory: 2*sqrt(D r) = 2, approached slowly (Bramson correction ~ 3/(2t)).
            "validation_targets": [{"quantity": "speed", "metric": "front_speed", "expression": "u", "level": 0.5, "t_window": [25, 45], "expected_value": 2.0, "tolerance": 0.05}],
            "confidence": {"level": "high"},
        }
    )
    v = check(s)[0]
    assert v.passed and 1.9 < v.computed < 2.0, v.computed
    # Speed scales as sqrt(D): about 4 for D = 4. The front then reaches the
    # boundary at x = 110 by t ~ 28, so measure before that.
    d = s.model_dump()
    d["validation_targets"][0]["t_window"] = [12, 24]
    v4 = check(ModelSpec.model_validate(d), D=4.0)[0]
    assert 3.75 < v4.computed < 4.0, v4.computed


def test_metric_rules():
    with pytest.raises(ValidationError, match="front_speed needs level"):
        ode({"x": "-x"}, {}, {"x": 1}, 1, 10, [T("front_speed", "x", 1.0)])
    with pytest.raises(ValidationError, match="for PDE models"):
        ode({"x": "-x"}, {}, {"x": 1}, 1, 10, [T("front_speed", "x", 1.0, level=0.5)])
    with pytest.raises(ValidationError, match="t_window"):
        ode({"x": "-x"}, {}, {"x": 1}, 1, 10, [T("max", "x", 1.0, t_window=[5, 1])])


# ---------- tolerance from printed digits ----------


@pytest.mark.parametrize(
    "printed,expected,tol",
    [("48.3", 48.3, 0.05 / 48.3), ("6.66", 6.6633, 0.005 / 6.66), ("890", 890.0, 0.5 / 890), ("1.2e-3", 0.0012, 0.05e-3 / 1.2e-3)],
)
def test_printed_tolerance(printed, expected, tol):
    assert printed_tolerance(printed, expected) == pytest.approx(tol)


def test_printed_value_in_other_units_is_ignored():
    assert printed_tolerance("0483", 48.3) is None  # Lorenz's table prints x10
    assert printed_tolerance("abc", 1.0) is None


def test_printed_digits_raise_too_tight_tolerance():
    # Paper prints 6.66 (precision 0.075%); a 0.01% tolerance cannot be fair.
    s = ode(VDP, {"mu": 1.0}, {"x": 2.0, "y": 0.0}, 100, 4000, [T("period", "x", 6.66, printed_value="6.66", tolerance=1e-4)])
    v = check(s)[0]
    assert v.tolerance_source == "printed digits" and v.passed
    assert "6.66" in v.note


def test_printed_digits_set_tolerance_when_missing():
    s = ode(VDP, {"mu": 1.0}, {"x": 2.0, "y": 0.0}, 100, 4000, [T("period", "x", 6.663, printed_value="6.663")])
    v = check(s)[0]
    assert v.tolerance_source == "printed digits" and v.tolerance == pytest.approx(0.002)
