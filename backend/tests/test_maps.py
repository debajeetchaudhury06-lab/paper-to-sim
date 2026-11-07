"""v3.2: discrete maps x[n+1] = f(x[n])."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.analysis import analyze
from app.main import EXAMPLES, app
from app.schemas import ModelSpec
from app.solver import SimulationError, cobweb, simulate
from app.validation import validate

client = TestClient(app)


def logistic(r=3.2, n=2000, x0=0.2, targets=None, **extra):
    return ModelSpec.model_validate(
        {
            "title": "logistic",
            "kind": "map",
            "independent_var": "n",
            "state_variables": [{"name": "x", "initial_value": x0}],
            "parameters": [{"name": "r", "default": r, "min": 0, "max": 5}],
            "equations": [{"state": "x", "rhs": "r*x*(1 - x)"}],
            "time_span": {"t_start": 0, "t_end": n},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
            **extra,
        }
    )


def target(metric, expected, **kw):
    return {"quantity": metric, "expected_value": expected, "expression": "x", "metric": metric,
            "location_in_paper": "test", **kw}


def henon(a=1.4, b=0.3, n=10000, targets=None):
    return ModelSpec.model_validate(
        {
            "title": "henon",
            "kind": "map",
            "independent_var": "n",
            "state_variables": [{"name": "x", "initial_value": 0.0}, {"name": "y", "initial_value": 0.0}],
            "parameters": [{"name": "a", "default": a, "min": 0, "max": 2}, {"name": "b", "default": b, "min": 0, "max": 1}],
            "equations": [{"state": "x", "rhs": "1 - a*x**2 + y"}, {"state": "y", "rhs": "b*x"}],
            "time_span": {"t_start": 0, "t_end": n},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


# ---- iteration ----------------------------------------------------------------

def test_iterates_exactly():
    r = simulate(logistic(n=5))
    xs = [0.2]
    for _ in range(5):
        xs.append(3.2 * xs[-1] * (1 - xs[-1]))
    assert np.allclose(r.states["x"], xs, rtol=0, atol=1e-15)
    assert r.t.tolist() == [0, 1, 2, 3, 4, 5]


def test_iteration_override_and_params():
    r = simulate(logistic(), params={"r": 2.5}, t_end=50)
    assert len(r.t) == 51 and r.states["x"][-1] == pytest.approx(1 - 1 / 2.5, abs=1e-9)


def test_escape_is_reported():
    with pytest.raises(SimulationError, match="escaped to infinity"):
        simulate(logistic(), params={"r": 4.5})


def test_two_dimensional_map():
    r = simulate(henon(n=3))
    x, y = [0.0], [0.0]
    for _ in range(3):
        x, y = x + [1 - 1.4 * x[-1] ** 2 + y[-1]], y + [0.3 * x[-1]]
    assert np.allclose(r.states["x"], x) and np.allclose(r.states["y"], y)


# ---- schema -------------------------------------------------------------------

def test_iterations_must_be_whole_numbers():
    with pytest.raises(ValidationError, match="whole numbers"):
        ModelSpec.model_validate({**logistic().model_dump(), "time_span": {"t_start": 0, "t_end": 10.5}})


def test_iteration_cap():
    with pytest.raises(ValidationError, match="at most"):
        logistic(n=50_000)


def test_solver_hints_rejected_for_maps():
    with pytest.raises(ValidationError, match="solver_hints"):
        logistic(solver_hints={"stiff": True})


def test_orbit_period_only_for_maps():
    ode = {"title": "decay", "state_variables": [{"name": "x", "initial_value": 1}], "equations": [{"state": "x", "rhs": "-x"}],
           "time_span": {"t_end": 5}, "confidence": {"level": "high"}, "validation_targets": [target("orbit_period", 1)]}
    with pytest.raises(ValidationError, match="orbit_period"):
        ModelSpec.model_validate(ode)


# ---- checks -------------------------------------------------------------------

@pytest.mark.parametrize("r, period", [(2.8, 1), (3.2, 2), (3.5, 4), (3.56, 8)])
def test_orbit_period_follows_period_doubling(r, period):
    spec = logistic(r=r, n=5000, targets=[target("orbit_period", period, tolerance=0.0)])
    v = validate(spec, simulate(spec))[0]
    assert v.checkable and v.passed and v.computed == period


def test_chaos_has_no_period():
    spec = logistic(r=3.9, targets=[target("orbit_period", 2, tolerance=0.0)])
    v = validate(spec, simulate(spec))[0]
    assert not v.checkable and "no period" in v.note


def test_two_cycle_points_exact():
    r_ = 3.2
    hi = (r_ + 1 + math.sqrt((r_ - 3) * (r_ + 1))) / (2 * r_)
    lo = (r_ + 1 - math.sqrt((r_ - 3) * (r_ + 1))) / (2 * r_)
    spec = logistic(targets=[target("max", hi, tolerance=1e-9, t_window=[1000, 2000]),
                             target("min", lo, tolerance=1e-9, t_window=[1000, 2000])])
    assert all(v.passed for v in validate(spec, simulate(spec)))


def test_time_of_max_is_an_iteration_number():
    spec = logistic(n=20, x0=0.1, targets=[target("time_of_max", 0, tolerance=0.0)])
    v = validate(spec, simulate(spec))[0]
    assert v.computed == int(v.computed)


def test_lyapunov_logistic_r4_is_ln2():
    spec = logistic(r=4.0, n=20000, x0=0.1234, targets=[target("lyapunov", math.log(2), tolerance=0.02)])
    v = validate(spec, simulate(spec))[0]
    assert v.passed, v


def test_lyapunov_negative_on_stable_cycle():
    # On an attracting 2-cycle the exponent is log|f'(x1) f'(x2)| / 2 < 0.
    r_ = 3.2
    s = math.sqrt((r_ - 3) * (r_ + 1))
    x1, x2 = (r_ + 1 + s) / (2 * r_), (r_ + 1 - s) / (2 * r_)
    exact = 0.5 * math.log(abs(r_ * (1 - 2 * x1) * r_ * (1 - 2 * x2)))
    spec = logistic(targets=[target("lyapunov", exact, tolerance=0.01)])
    v = validate(spec, simulate(spec))[0]
    assert exact < 0 and v.passed, v


def test_henon_lyapunov():
    spec = henon(targets=[target("lyapunov", 0.4192, tolerance=0.02)])
    assert validate(spec, simulate(spec))[0].passed


# ---- fixed points -------------------------------------------------------------

def test_logistic_fixed_points_and_stability():
    for r_, stab in [(2.5, "stable"), (3.2, "unstable")]:
        spec = logistic(r=r_)
        a = analyze(spec, {"r": r_}, simulate(spec))
        assert a.discrete
        fp = next(p for p in a.fixed_points if p.coords["x"] > 0.1)
        assert fp.coords["x"] == pytest.approx(1 - 1 / r_)
        assert fp.stability == stab
        # f'(x*) = 2 - r
        assert fp.eigenvalues[0][0] == pytest.approx(2 - r_)


def test_henon_fixed_points_are_saddles():
    spec = henon()
    a = analyze(spec, {"a": 1.4, "b": 0.3}, simulate(spec))
    xs = sorted(p.coords["x"] for p in a.fixed_points)
    root = math.sqrt(0.7**2 + 5.6)
    assert xs == pytest.approx([(-0.7 - root) / 2.8, (-0.7 + root) / 2.8])
    assert all(p.classification == "saddle" for p in a.fixed_points)


def test_equilibrium_check_on_map():
    spec = logistic(targets=[target("equilibrium_value", 0.6875, tolerance=1e-6)])
    assert validate(spec, simulate(spec))[0].passed


# ---- cobweb and endpoint ------------------------------------------------------

def test_cobweb_samples_f():
    spec = logistic()
    c = cobweb(spec, simulate(spec))
    x, fx = np.array(c["x"]), np.array(c["fx"])
    assert len(x) == 400 and np.allclose(fx, 3.2 * x * (1 - x))
    assert cobweb(henon(), simulate(henon(n=10))) is None


def test_non_autonomous_map_has_no_cobweb():
    spec = ModelSpec.model_validate({**logistic().model_dump(), "equations": [{"state": "x", "rhs": "r*x*(1 - x) + 0.001*sin(n)"}]})
    assert cobweb(spec, simulate(spec)) is None


def test_simulate_endpoint_map():
    body = client.post("/simulate", json={"spec": EXAMPLES["logistic_map"].model_dump()}).json()
    assert body["cobweb"] and len(body["t"]) == 2001
    assert body["analysis"]["discrete"] is True
    assert [v["passed"] for v in body["validations"]] == [True, True, True]


def test_endpoint_escape_is_422():
    res = client.post("/simulate", json={"spec": EXAMPLES["logistic_map"].model_dump(), "params": {"r": 4.0}, "initial": {"x": 1.5}})
    assert res.status_code == 422 and "escaped" in res.json()["detail"]


def test_ode_response_has_no_cobweb():
    body = client.post("/simulate", json={"spec": EXAMPLES["van_der_pol"].model_dump()}).json()
    assert body["cobweb"] is None and body["analysis"]["discrete"] is False
