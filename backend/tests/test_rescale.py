"""Dimensionless groups and natural scales (suggestions only)."""

import math

from fastapi.testclient import TestClient

from app.main import EXAMPLES, app
from app.rescale import rescale
from app.schemas import ModelSpec


def spec(params, states=(("x", "m"),), eqs=(("x", "0*x"),), time_units="s", stiff=False):
    return ModelSpec.model_validate({
        "title": "rescale test",
        "state_variables": [{"name": n, "units": u, "initial_value": 1.0} for n, u in states],
        "parameters": [{"name": n, "units": u, "default": v, "min": 0, "max": 10 * v + 1} for n, u, v in params],
        "equations": [{"state": s, "rhs": r} for s, r in eqs],
        "time_span": {"t_end": 100},
        "time_units": time_units,
        "solver_hints": {"stiff": stiff},
        "confidence": {"level": "high"},
    })


def test_sir_gives_r0():
    r = rescale(ModelSpec.model_validate_json(open("tests/fixtures/cite_demo.spec.json").read()))
    assert [g.expression for g in r.groups] == ["beta/gamma"]
    assert math.isclose(r.groups[0].value, 3.0)
    assert r.reference.expression in ("1/gamma", "1/beta")


def test_pendulum_with_damping():
    s = spec([("g", "m/s^2", 9.81), ("L", "m", 2.0), ("b", "1/s", 0.5)],
             states=(("th", "rad"), ("w", "1/s")), eqs=(("th", "w"), ("w", "-g/L*sin(th) - b*w")))
    r = rescale(s)
    assert len(r.groups) == 1
    assert r.groups[0].exponents == {"g": -1, "L": 1, "b": 2}
    assert math.isclose(r.groups[0].value, 0.25 * 2.0 / 9.81)
    exprs = {t.expression for t in r.time_scales}
    assert "sqrt(L/g)" in exprs and "1/b" in exprs


def test_damped_oscillator_damping_ratio_group():
    s = spec([("m", "kg", 2.0), ("c", "kg/s", 1.0), ("k", "N/m", 8.0)])
    r = rescale(s)
    assert len(r.groups) == 1 and r.groups[0].exponents == {"c": 2, "m": -1, "k": -1}
    zeta = 1.0 / (2 * math.sqrt(2.0 * 8.0))
    assert math.isclose(r.groups[0].value, 4 * zeta**2)


def test_wide_scales_suggest_stiffness():
    s = spec([("kf", "1/s", 1e4), ("ks", "1/s", 1e-2)])
    r = rescale(s)
    assert r.spread and r.spread > 1e5
    assert any("stiff" in h for h in r.hints)
    assert any(x.parameter == "kf" for x in r.rescaled_rates)


def test_mixed_rate_units_are_handled():
    # 1/day and 1/h: the group must use consistent units (24 * 1/1 = 24)
    s = spec([("a", "1/day", 1.0), ("b", "1/h", 1.0)], time_units="day")
    r = rescale(s)
    g = r.groups[0]
    assert set(g.exponents) == {"a", "b"} and math.isclose(max(g.value, 1 / g.value), 24.0)


def test_all_dimensionless_and_unknown():
    r = rescale(EXAMPLES["lorenz1963"])
    assert "already dimensionless" in r.message and len(r.groups) == 3
    s = spec([("k", "a.u.", 1.0)])
    r2 = rescale(s)
    assert r2.skipped == ["k"] and not r2.groups


def test_endpoint_uses_slider_values():
    client = TestClient(app)
    s = ModelSpec.model_validate_json(open("tests/fixtures/cite_demo.spec.json").read())
    r = client.post("/units/rescale", json={"spec": s.model_dump(), "params": {"beta": 0.5}})
    assert r.status_code == 200
    assert math.isclose(r.json()["groups"][0]["value"], 5.0)
