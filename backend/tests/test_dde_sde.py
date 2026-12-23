"""v3.4: delay differential equations and stochastic differential equations."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.analysis import analyze
from app.main import EXAMPLES, app
from app.parser import ParseError, make_symbols, parse_equation
from app.schemas import ModelSpec
from app.solver import SimulationError, simulate
from app.sweep import find_threshold
from app.validation import validate

client = TestClient(app)


def dde(rhs, x0=1.0, t_end=2.0, history=None, params=(), n=201):
    return ModelSpec.model_validate(
        {
            "title": "d",
            "kind": "dde",
            "state_variables": [{"name": "x", "initial_value": x0}],
            "parameters": [{"name": k, "default": v, "min": 0, "max": 10 * max(v, 1)} for k, v in params],
            "equations": [{"state": "x", "rhs": rhs}],
            "history": history or [],
            "time_span": {"t_end": t_end, "n_points": n},
            "confidence": {"level": "high"},
        }
    )


def sde(drift, noise, x0=1.0, params=(), t_end=1.0, n=101, paths=500, seed=1, substeps=10, targets=None, nonneg=()):
    return ModelSpec.model_validate(
        {
            "title": "s",
            "kind": "sde",
            "state_variables": [{"name": "x", "initial_value": x0}],
            "parameters": [{"name": k, "default": v, "min": -10, "max": 10} for k, v in params],
            "equations": [{"state": "x", "rhs": drift}],
            "noise": [{"state": "x", "rhs": noise}],
            "ensemble": {"paths": paths, "seed": seed, "substeps": substeps},
            "time_span": {"t_end": t_end, "n_points": n},
            "validation_targets": targets or [],
            "nonnegative": list(nonneg),
            "confidence": {"level": "high"},
        }
    )


# ---- parser: lag() --------------------------------------------------------------

def test_lag_placeholders_are_shared():
    syms = make_symbols(["t", "x", "tau"])
    lags = {}
    e = parse_equation("lag(x, tau) + 2*lag(x, tau) - lag(x, 1)", syms, lag_states={"x"}, lags=lags)
    assert len(lags) == 2 and len(e.free_symbols) == 2


@pytest.mark.parametrize(
    "text, msg",
    [("lag(x)", "two arguments"), ("lag(2*x, 1)", "state variable"), ("lag(x, x)", "constant"), ("lag(x, t)", "constant")],
)
def test_bad_lags_rejected(text, msg):
    with pytest.raises(ParseError, match=msg):
        parse_equation(text, make_symbols(["t", "x"]), lag_states={"x"}, lags={})


def test_lag_outside_dde_rejected():
    from app.solver import compile_spec

    raw = dde("-lag(x, 1)").model_dump()
    raw["kind"] = "ode"
    spec = ModelSpec.model_validate(raw)  # ODE equations are parsed when compiled
    with pytest.raises(ParseError, match="only allowed in delay equations"):
        compile_spec(spec)


def test_dde_without_lag_rejected():
    with pytest.raises(ValidationError, match="no equation uses lag"):
        dde("-x")


# ---- method of steps --------------------------------------------------------------

def test_method_of_steps_exact():
    # x' = -x(t - 1), x = 1 for t <= 0: x = 1 - t on [0, 1], 1 - t + (t - 1)^2 / 2 on [1, 2].
    r = simulate(dde("-lag(x, 1)"))
    t = r.t
    exact = np.where(t <= 1, 1 - t, 1 - t + (t - 1) ** 2 / 2)
    assert np.max(np.abs(r.states["x"] - exact)) < 1e-9


def test_history_function_is_used():
    # History x = t for t <= 0 (so x(-1) = -1 at t = 0), x(0) = 0: x' = lag(x, 1) gives x = (t - 1)^2 / 2 - 1/2 on [0, 1].
    r = simulate(dde("lag(x, 1)", x0=0.0, t_end=1.0, history=[{"state": "x", "rhs": "t"}]))
    assert np.allclose(r.states["x"], (r.t - 1) ** 2 / 2 - 0.5, atol=1e-9)


def test_delay_must_be_positive():
    s = dde("-lag(x, tau)", params=[("tau", 1.0)])
    with pytest.raises(SimulationError, match="positive"):
        simulate(s, params={"tau": 0.0})


def test_hutchinson_stable_below_unstable_above():
    s = EXAMPLES["hutchinson"]
    low = simulate(s, params={"tau": 1.2}, t_end=200).states["N"][-400:]
    high = simulate(s, params={"tau": 1.8}, t_end=200).states["N"][-400:]
    assert np.ptp(low) < 1e-6 and np.ptp(high) > 1.0


def test_hutchinson_threshold_is_pi_over_2():
    s = EXAMPLES["hutchinson"]
    r = find_threshold(s, s.threshold_checks[0])
    assert r["passed"] and r["value"] == pytest.approx(math.pi / 2, rel=1e-4)


def test_mackey_glass_threshold():
    s = EXAMPLES["mackey_glass"]
    r = find_threshold(s, s.threshold_checks[0])
    assert r["passed"] and r["value"] == pytest.approx(4.708196, rel=2e-4)


def test_dde_equilibria_found_but_stability_not_claimed():
    s = EXAMPLES["mackey_glass"]
    r = simulate(s)
    a = analyze(s, r.params_used, r)
    assert any(abs(p.coords["x"] - 1) < 1e-8 for p in a.fixed_points)
    assert all(p.stability == "unknown" for p in a.fixed_points)
    assert "depends on the delay" in a.note


def test_lyapunov_refused_for_dde():
    raw = EXAMPLES["mackey_glass"].model_dump()
    raw["validation_targets"].append({"quantity": "l", "expected_value": 0.01, "metric": "lyapunov", "expression": "x",
                                      "location_in_paper": "t"})
    with pytest.raises(ValidationError, match="lyapunov"):
        ModelSpec.model_validate(raw)


# ---- stochastic -------------------------------------------------------------------

def test_same_seed_same_paths_and_seed_matters():
    s = sde("-x", "0.5")
    a, b = simulate(s), simulate(s)
    assert np.array_equal(a.ensemble["x"], b.ensemble["x"])
    c = simulate(ModelSpec.model_validate({**s.model_dump(), "ensemble": {"paths": 500, "seed": 2, "substeps": 10}}))
    assert not np.array_equal(a.ensemble["x"], c.ensemble["x"])


def test_slider_change_reuses_noise():
    # Common random numbers: with zero drift, x = x0 + sigma W, so doubling sigma doubles every displacement.
    s = sde("0", "sigma", params=[("sigma", 0.5)])
    a = simulate(s).ensemble["x"] - 1
    b = simulate(s, params={"sigma": 1.0}).ensemble["x"] - 1
    assert np.allclose(b, 2 * a)


def test_ou_mean_and_variance():
    s = EXAMPLES["langevin_ou"]
    assert all(v.passed for v in validate(s, simulate(s)))


def test_equipartition():
    s = EXAMPLES["brownian_trap"]
    v = validate(s, simulate(s))
    assert all(x.passed for x in v)
    assert v[0].computed == pytest.approx(0.5, rel=0.05) and v[1].computed == pytest.approx(0.125, rel=0.05)


def test_milstein_strong_error_on_gbm():
    # Rebuild the Brownian paths from the same seed and compare with the exact GBM solution path by path.
    mu, sig, P, T, n, sub = 0.5, 0.8, 400, 1.0, 101, 10
    s = sde("mu*x", "s*x", params=[("mu", mu), ("s", sig)], paths=P, n=n, substeps=sub)
    r = simulate(s)
    dt = T / ((n - 1) * sub)
    rng = np.random.default_rng(1)
    W = np.zeros(P)
    for _ in range((n - 1) * sub):
        W += rng.standard_normal((1, P))[0] * math.sqrt(dt)
    exact = np.exp((mu - sig**2 / 2) * T + sig * W)
    err = np.mean(np.abs(r.ensemble["x"][:, -1] - exact))
    assert err < 3e-3  # Milstein: strong order 1 (Euler-Maruyama gives about 3e-2 here)


def test_statistic_choices():
    s = sde("0", "1", x0=0.0, t_end=1.0, paths=2000, targets=[
        {"quantity": "var", "expected_value": 1.0, "metric": "final_value", "expression": "x", "statistic": "variance",
         "tolerance": 0.08, "tolerance_reason": "sampling error of a variance from 2000 paths", "location_in_paper": "t"},
        {"quantity": "std", "expected_value": 1.0, "metric": "final_value", "expression": "x", "statistic": "std",
         "tolerance": 0.04, "location_in_paper": "t"},
        {"quantity": "mean", "expected_value": 0.0, "metric": "final_value", "expression": "x + 1", "tolerance": 0.05,
         "location_in_paper": "t"},
    ])
    v = validate(s, simulate(s))
    assert v[0].passed and v[1].passed
    assert v[2].computed == pytest.approx(1.0, abs=0.05)


def test_nonnegative_checks_every_path():
    # Additive noise lets individual paths go negative even though the mean stays positive.
    s = sde("-x", "0.5", x0=0.3, t_end=1.0, nonneg=["x"])
    from app.sanity import run_sanity

    r = simulate(s)
    out = run_sanity(s, r, {}, None, False)
    assert r.states["x"].min() > 0 and out[0].passed is False and "all paths" in out[0].note


def test_blowup_reported():
    with pytest.raises(SimulationError, match="blew up"):
        simulate(sde("x**3", "0.1", x0=2.0, t_end=5.0))


@pytest.mark.parametrize(
    "change, msg",
    [
        ({"noise": []}, "at least one noise"),
        ({"noise": [{"state": "y", "rhs": "1"}]}, "unknown state"),
        ({"ensemble": {"paths": 2000, "seed": 1, "substeps": 200}, "time_span": {"t_end": 1, "n_points": 5000}}, "above"),
    ],
)
def test_sde_schema(change, msg):
    raw = {**sde("-x", "1").model_dump(), **change}
    with pytest.raises(ValidationError, match=msg):
        ModelSpec.model_validate(raw)


def test_statistic_only_for_sde():
    raw = EXAMPLES["van_der_pol"].model_dump()
    raw["validation_targets"][0]["statistic"] = "mean"
    with pytest.raises(ValidationError, match="only for stochastic"):
        ModelSpec.model_validate(raw)


# ---- endpoint ------------------------------------------------------------------------

def test_endpoint_sde_summary():
    body = client.post("/simulate", json={"spec": EXAMPLES["langevin_ou"].model_dump()}).json()
    assert body["paths"] == 1000 and len(body["spread"]["v"]) == len(body["t"]) and len(body["samples"]["v"]) == 5
    assert all(v["passed"] for v in body["validations"])


def test_endpoint_dde():
    body = client.post("/simulate", json={"spec": EXAMPLES["hutchinson"].model_dump(), "params": {"tau": 1.8}}).json()
    assert "method of steps" in body["message"] and body["paths"] == 0
