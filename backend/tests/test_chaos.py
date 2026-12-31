"""Chaos: found where it is, not where it is not, and never used to hide a failure."""

import copy
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import metrics
from app.chaos import assess, describe, possible
from app.diagnose import diagnose
from app.main import EXAMPLES, app
from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import compare_curves, validate
from tests.test_diagnose import oscillator

client = TestClient(app)


def lorenz(*targets, **extra) -> ModelSpec:
    raw = EXAMPLES["lorenz1963"].model_dump(mode="json")
    raw["validation_targets"] = [{"quantity": t["metric"], "expression": "Z", "tolerance": 0.02, "location_in_paper": "", **t} for t in targets]
    raw.update(extra)
    return ModelSpec.model_validate(raw)


def judged(spec, **kw):
    r = simulate(spec, **kw)
    return validate(spec, r, None, assess(spec, r))


# ---------- finding chaos ---------------------------------------------------------------

def test_lorenz_is_chaotic_with_the_known_exponent():
    spec = lorenz()
    r = simulate(spec, t_end=200)
    c = assess(spec, r)
    assert c.exponent == pytest.approx(0.906, abs=0.2)  # known value; a short run scatters around it
    # ln(1e-2 / 1e-8) / 0.906 = 15. The first swing is regular, so the real time is somewhat later.
    assert 12 < c.fair_until(0.01) < 30
    assert c.fair_until(1e-4) < c.fair_until(0.01) < c.fair_until(0.1)


@pytest.mark.parametrize("name,chaotic", [
    ("lorenz1963", True), ("henon_map", True), ("pendulum", True), ("van_der_pol", False), ("sir_prodanov", False),
    ("kermack1927", False), ("pendulum_hamiltonian", False), ("logistic_map", False), ("henon_heiles", False),
])
def test_demos(name, chaotic):
    r = simulate(EXAMPLES[name])
    assert (assess(EXAMPLES[name], r) is not None) == chaotic


@pytest.mark.parametrize("r,chaotic", [(0.5, False), (20.0, False), (160.0, False), (28.0, True)])
def test_lorenz_regimes(r, chaotic):
    spec = lorenz()
    assert (assess(spec, simulate(spec, params={"r": r})) is not None) == chaotic


@pytest.mark.parametrize("r,chaotic", [(3.2, False), (3.5, False), (3.83, False), (3.9, True), (4.0, True)])
def test_logistic_regimes(r, chaotic):
    spec = EXAMPLES["logistic_map"]
    c = assess(spec, simulate(spec, params={"r": r}))
    assert (c is not None) == chaotic
    if r == 4.0:
        assert c.exponent == pytest.approx(np.log(2), abs=0.02)


def test_theory_rules_out_linear_and_flat_models():
    assert not possible(ModelSpec.model_validate(oscillator()))
    assert not possible(EXAMPLES["van_der_pol"])  # two dimensions, no time
    assert not possible(EXAMPLES["integrate_and_fire"]) and not possible(EXAMPLES["heat_equation"])
    assert possible(EXAMPLES["lorenz1963"]) and possible(EXAMPLES["logistic_map"])


def growing() -> dict:
    """Unstable but not chaotic: x runs away, and a nearby start runs away from it."""
    return {
        "title": "runaway", "kind": "ode",
        "state_variables": [{"name": n, "initial_value": v} for n, v in (("x", 0.1), ("y", 1.0), ("z", 1.0))],
        "parameters": [{"name": "k", "default": 1.0, "min": 0, "max": 2}],
        "equations": [{"state": "x", "rhs": "k*x*z"}, {"state": "y", "rhs": "-y"}, {"state": "z", "rhs": "1 - z**2"}],
        "time_span": {"t_start": 0, "t_end": 20, "n_points": 400},
        "validation_targets": [{"quantity": "final x", "expected_value": 1.0, "expression": "x", "metric": "final_value", "tolerance": 0.01}],
        "confidence": {"level": "high"},
    }


def test_exponential_growth_is_not_chaos_and_still_fails():
    v = judged(ModelSpec.model_validate(growing()))[0]
    assert v.comparable and v.counted and v.passed is False


# ---------- what is set aside -------------------------------------------------------------

@pytest.mark.parametrize("target,comparable", [
    ({"metric": "value_at", "at_time": 5, "expected_value": 1.0}, True),
    ({"metric": "value_at", "at_time": 50, "expected_value": 1.0}, False),
    ({"metric": "final_value", "expected_value": 1.0}, False),
    ({"metric": "first_local_max", "expected_value": 1.0}, True),
    ({"metric": "time_of_first_local_max", "expected_value": 40.0}, True),  # 0.45 against 40 is a real difference
    ({"metric": "time_of_min", "expected_value": 50.0, "t_window": [1, 60]}, False),
    ({"metric": "max", "expected_value": 1.0}, True),
    ({"metric": "time_average", "expected_value": 1.0}, True),
    ({"metric": "lyapunov", "expected_value": 3.0}, True),
])
def test_only_late_values_are_set_aside(target, comparable):
    v = judged(lorenz(target))[0]
    assert v.comparable == comparable
    if comparable:
        assert v.counted and v.passed is False  # the wrong expected value still fails
    else:
        assert not v.counted and v.passed is None and "chaotic" in v.note and v.computed is not None


def test_a_lucky_late_match_does_not_count_either():
    spec = lorenz({"metric": "value_at", "at_time": 50, "expected_value": 1.0})
    z = float(np.interp(50, (r := simulate(spec)).t, r.states["Z"]))
    v = judged(lorenz({"metric": "value_at", "at_time": 50, "expected_value": z}))[0]
    assert not v.comparable and v.passed is None


def test_the_same_late_check_counts_when_the_motion_is_regular():
    spec = lorenz({"metric": "value_at", "at_time": 50, "expected_value": 1.0})
    v = judged(spec, params={"r": 20.0})[0]
    assert v.comparable and v.passed is False


def test_rounded_inputs_shorten_the_fair_time():
    raw = lorenz().model_dump(mode="json")
    exact = assess(s := ModelSpec.model_validate(raw), simulate(s)).fair_until(0.01)
    b = next(p for p in raw["parameters"] if p["name"] == "b")
    b.update(default=2.667, printed_value="2.667", exact=False)
    s = ModelSpec.model_validate(raw)
    c = assess(s, simulate(s))
    assert c.fair_until(0.01) < exact - 3 and c.inputs == ["b = 2.667"]


def test_short_run_warns_that_it_is_not_settled():
    v = judged(lorenz({"metric": "min", "expected_value": 1.0, "tolerance": 0.001, "t_window": [20, 60]}))[0]
    assert "Not settled" in v.note and "longer run" in v.note


def test_table_rows_after_the_fair_time_are_left_out():
    base = lorenz()
    r = simulate(base)
    def table(ts):
        pts = [[t, float(np.interp(t, r.t, r.states["Z"]))] for t in ts]
        return lorenz(reference_curves=[{"label": "Z", "expression": "Z", "points": pts, "kind": "table", "source": "Table 1"}])
    s = table([1, 2, 3, 4, 40, 50])
    c = compare_curves(s, r, assess(s, r))[0]
    assert c.passed and c.points_used == 4 and "2 point(s) after" in c.note
    s = table([40, 45, 50])
    c = compare_curves(s, r, assess(s, r))[0]
    assert not c.checkable and "chaotic" in c.note


# ---------- main frequency -----------------------------------------------------------------

@pytest.mark.parametrize("f", [0.05, 0.237, 1.31, 4.0])
def test_spectral_peak_finds_the_strongest_frequency(f):
    t = np.linspace(0, 200, 4001)
    y = 3 * np.sin(2 * np.pi * f * t + 0.4) + np.sin(2 * np.pi * 2.7 * f * t) + 0.01 * t
    assert metrics.spectral_peak(t, y) == pytest.approx(f, rel=0.01)


def test_spectral_peak_refuses_noise_and_constants():
    t = np.linspace(0, 200, 4001)
    with pytest.raises(ValueError, match="stands out"):
        metrics.spectral_peak(t, np.random.default_rng(0).normal(size=t.size))
    with pytest.raises(ValueError, match="constant"):
        metrics.spectral_peak(t, np.ones_like(t))


# ---------- through the app ------------------------------------------------------------------

def test_endpoint_tests_for_chaos_only_when_asked():
    spec = json.loads(lorenz({"metric": "final_value", "expected_value": 1.0}).model_dump_json())
    quick = client.post("/simulate", json={"spec": spec}).json()
    assert quick["chaos_possible"] and quick["chaos"] is None and quick["validations"][0]["passed"] is False
    full = client.post("/simulate", json={"spec": spec, "chaos_check": True}).json()
    assert not full["chaos_possible"] and full["chaos"]["fair_until"] > 10
    assert full["validations"][0]["comparable"] is False
    labels = [m["label"] for m in full["chaos"]["measures"]]
    assert labels[0] == "Largest Lyapunov exponent" and "Highest Z" in labels and "Main frequency of Z" in labels


def test_turning_angle_has_no_highest_value():
    spec = EXAMPLES["pendulum"]
    r = simulate(spec)
    labels = [m.label for m in describe(spec, r, assess(spec, r)).measures]
    assert "Highest omega" in labels and "Highest theta" not in labels


def test_diagnosis_leaves_late_values_alone():
    spec = lorenz({"metric": "value_at", "at_time": 50, "expected_value": 1.0}, {"metric": "first_local_max", "expected_value": 45.0})
    assert "does not count" in diagnose(spec, 0, {}, {}, None).summary
    d = diagnose(spec, 1, {}, {}, None)
    assert d.failed and d.computed == pytest.approx(48.35, abs=0.1)
