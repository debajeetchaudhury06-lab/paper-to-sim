import numpy as np
import pytest

from app.analysis import analyze
from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import validate


def model(eqs: dict, params: dict | None = None, ics: dict | None = None, t_end: float = 20, targets=None) -> ModelSpec:
    params = params or {}
    ics = ics or {k: 0.5 for k in eqs}
    return ModelSpec.model_validate(
        {
            "title": "test",
            "state_variables": [{"name": k, "initial_value": ics[k]} for k in eqs],
            "parameters": [{"name": k, "default": v, "min": -100, "max": 100} for k, v in params.items()],
            "equations": [{"state": k, "rhs": v} for k, v in eqs.items()],
            "time_span": {"t_start": 0, "t_end": t_end, "n_points": 400},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


def run(spec, **params):
    r = simulate(spec, params=params)
    return analyze(spec, r.params_used, r)


LORENZ = {"X": "sigma*(Y - X)", "Y": "r*X - Y - X*Z", "Z": "X*Y - b*Z"}
LORENZ_P = {"sigma": 10, "r": 28, "b": 8 / 3}


def test_lorenz_fixed_points_exact():
    spec = model(LORENZ, LORENZ_P, {"X": 0, "Y": 1, "Z": 0}, t_end=40)
    a = run(spec)
    zs = sorted(round(fp.coords["Z"], 6) for fp in a.fixed_points)
    assert zs == [0.0, 27.0, 27.0]
    xs = sorted(round(fp.coords["X"], 6) for fp in a.fixed_points)
    assert xs == pytest.approx([-np.sqrt(72), 0.0, np.sqrt(72)], abs=1e-6)
    cls = {round(fp.coords["X"], 2): fp.classification for fp in a.fixed_points}
    assert cls[0.0] == "saddle"
    assert cls[8.49] == "saddle-focus"  # unstable for r > 24.74: the chaos condition


@pytest.mark.parametrize("r,expected", [(10, "stable focus"), (20, "stable focus"), (26, "saddle-focus")])
def test_lorenz_hopf_transition(r, expected):
    spec = model(LORENZ, LORENZ_P, {"X": 0, "Y": 1, "Z": 0}, t_end=40)
    a = run(spec, r=r)
    wings = [fp for fp in a.fixed_points if abs(fp.coords["X"]) > 1e-6]
    assert len(wings) == 2  # mirror seeds find both C+ and C-
    assert all(fp.classification == expected for fp in wings)


def test_lorenz_below_onset_only_origin():
    a = run(model(LORENZ, LORENZ_P, {"X": 0, "Y": 1, "Z": 0}), r=0.8)
    assert [fp.classification for fp in a.fixed_points] == ["stable node"]


@pytest.mark.parametrize(
    "eqs,params,expected",
    [
        ({"x": "v", "v": "-x"}, {}, "center (linear)"),
        ({"x": "v", "v": "-x - c*v"}, {"c": 0.3}, "stable focus"),
        ({"x": "v", "v": "-x - c*v"}, {"c": 3.0}, "stable node"),
        ({"x": "v", "v": "x"}, {}, "saddle"),
        ({"x": "a*x"}, {"a": 1.0}, "unstable"),
    ],
)
def test_2d_classification(eqs, params, expected):
    a = run(model(eqs, params, t_end=1))
    origin = [fp for fp in a.fixed_points if all(abs(v) < 1e-9 for v in fp.coords.values())]
    assert origin and origin[0].classification == expected


def test_pendulum_with_drive_is_non_autonomous():
    spec = model({"th": "w", "w": "-sin(th) + A*cos(t)"}, {"A": 1.0})
    a = run(spec)
    assert a.autonomous is False and a.fixed_points == []


def test_undriven_pendulum_finds_bottom_and_top():
    # Seeds from a large swing reach both theta = 0 (center) and theta = pi (saddle).
    spec = model({"th": "w", "w": "-sin(th)"}, ics={"th": 3.0, "w": 0.0}, t_end=30)
    a = run(spec)
    by_theta = {round(fp.coords["th"], 4): fp.classification for fp in a.fixed_points}
    assert by_theta.get(0.0) == "center (linear)"
    assert any(abs(abs(k) - round(np.pi, 4)) < 1e-3 and v == "saddle" for k, v in by_theta.items())


def test_sir_continuum_detected():
    spec = model({"S": "-b*S*I", "I": "b*S*I - g*I", "R": "g*I"}, {"b": 0.5, "g": 0.1}, {"S": 0.99, "I": 0.01, "R": 0}, 160)
    a = run(spec)
    assert a.continuum is True
    assert all(abs(fp.coords["I"]) < 1e-9 for fp in a.fixed_points)


def test_jacobian_is_symbolic():
    a = run(model(LORENZ, LORENZ_P))
    assert a.jacobian[0] == ["-sigma", "sigma", "0"]
    import sympy as sp

    assert sp.simplify(sp.sympify(a.jacobian[1][0]) - sp.sympify("r - Z")) == 0


def test_equilibrium_value_metric():
    targets = [{"quantity": "Z at C+-", "expected_value": 27.0, "expression": "Z", "metric": "equilibrium_value", "tolerance": 0.001}]
    spec = model(LORENZ, LORENZ_P, {"X": 0, "Y": 1, "Z": 0}, 40, targets)
    r = simulate(spec)
    v = validate(spec, r)[0]
    assert v.checkable and v.passed and v.computed == pytest.approx(27.0)
    # Move r: the fixed point moves to r - 1 and the check must fail.
    r2 = simulate(spec, params={"r": 15})
    v2 = validate(spec, r2)[0]
    assert v2.checkable and not v2.passed and v2.computed == pytest.approx(14.0)


def test_equilibrium_value_on_non_autonomous_is_not_checkable():
    targets = [{"quantity": "q", "expected_value": 0.0, "expression": "th", "metric": "equilibrium_value"}]
    spec = model({"th": "w", "w": "-sin(th) + cos(t)"}, targets=targets)
    v = validate(spec, simulate(spec))[0]
    assert not v.checkable and "depends explicitly on time" in v.note


def test_simulate_endpoint_includes_analysis():
    from fastapi.testclient import TestClient

    from app.main import app

    body = TestClient(app).post("/simulate", json={"spec": model(LORENZ, LORENZ_P).model_dump()}).json()
    assert body["analysis"]["autonomous"] is True
    assert len(body["analysis"]["fixed_points"]) == 3


def test_no_equilibrium_at_infinity_for_inverse_square_fall():
    """Found on a real paper (arXiv 2505.03099): the root finder ran off to x = 3e43 m and called it a rest state."""
    from app.main import EXAMPLES
    from app.schemas import ModelSpec

    d = EXAMPLES["lorenz1963"].model_dump(mode="json")
    for f in ("threshold_checks", "citations", "sources", "paper", "derived_quantities"):
        d.pop(f, None)
    d.update(
        title="Radial fall", validation_targets=[], assumptions=[],
        state_variables=[
            {"name": "x", "meaning": "distance", "units": "m", "initial_value": 1e7},
            {"name": "v", "meaning": "velocity", "units": "m/s", "initial_value": 0},
        ],
        parameters=[
            {"name": "G", "meaning": "G", "units": "m**3/(kg*s**2)", "default": 6.6743e-11, "min": 6e-11, "max": 7e-11},
            {"name": "M", "meaning": "mass", "units": "kg", "default": 5.97219e24, "min": 5e23, "max": 5e25},
            {"name": "R", "meaning": "radius", "units": "m", "default": 6.371e6, "min": 1e6, "max": 9e6},
        ],
        equations=[{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-G*M/x**2"}],
        events=[{"name": "land", "condition": "x - R", "direction": "falling", "terminal": True}],
    )
    d["time_span"] = {**d["time_span"], "t_end": 1400}
    spec = ModelSpec.model_validate(d)
    r = simulate(spec)
    assert abs(r.t[-1] - 1262.63) < 0.1  # the paper prints 1263 s
    a = analyze(spec, r.params_used, r)
    assert a.fixed_points == [] and not a.continuum


@pytest.mark.parametrize("power", ["2", "2.0", "q"])
def test_slope_that_is_zero_over_zero_on_a_line_of_rest_states(power):
    """Modified Lorenz (arXiv 1508.06840): d(x*y)**2/dx is written 2*(x*y)**2/x, which is 0/0 on the line x = z = 0, where it can rest."""
    eqs = {"x": "a*(y*z - x)", "y": "b*x - x*z", "z": f"(x*y)**{power} - c*z"}
    a = run(model(eqs, {"a": 12, "b": 8, "c": 4, "q": 2}, {"x": 1, "y": 1, "z": 1}))
    line = [p for p in a.fixed_points if abs(p.coords["x"]) < 1e-6 and abs(p.coords["z"]) < 1e-6]
    assert line and all(sorted(round(e[0], 4) for e in p.eigenvalues) == [-12, -4, 0] for p in line)
    assert any(abs(p.coords["z"] - 8) < 1e-6 and abs(abs(p.coords["x"]) - 6.727) < 1e-2 for p in a.fixed_points)


def test_no_slope_means_stability_unknown():
    a = run(model({"x": "-sqrt(Abs(x))*x/Abs(x)*0 - sqrt(Abs(x))"}, {}, {"x": 0.5}, t_end=1))
    assert all(p.stability == "unknown" and p.eigenvalues == [] for p in a.fixed_points if abs(p.coords["x"]) < 1e-9)
