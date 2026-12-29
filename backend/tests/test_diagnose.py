"""Why a check fails: the reasons are tested on failures whose cause is known."""

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import diagnose as dg
from app.integrate import Override, solve_ivp, using
from app.main import EXAMPLES, app
from app.schemas import ModelSpec
from app.solver import simulate

client = TestClient(app)
SKYDIVE = json.loads((Path(__file__).parent / "fixtures" / "skydive.spec.json").read_text())


def oscillator(**extra) -> dict:
    """x'' = -k x. Period 2 pi / sqrt(k)."""
    return {
        "title": "oscillator", "kind": "ode",
        "state_variables": [{"name": "x", "description": "position", "initial_value": 1.0},
                            {"name": "v", "description": "velocity", "initial_value": 0.0}],
        "parameters": [{"name": "k", "default": 1.0, "min": 0.1, "max": 5}],
        "equations": [{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-k*x"}],
        "time_span": {"t_start": 0, "t_end": 40, "n_points": 2000},
        "validation_targets": [{"quantity": "period", "expected_value": 6.0, "expression": "x", "metric": "period", "tolerance": 0.005}],
        "confidence": {"level": "high"}, **extra,
    }


def run(raw, check=0, params=None, initial=None, t_end=None):
    d = dg.diagnose(ModelSpec.model_validate(raw), check, params or {}, initial or {}, t_end)
    return d, {t.id: t for t in d.tests}


# ---------- printed numbers ----------------------------------------------------------

@pytest.mark.parametrize("text,value,half", [
    ("0.7", 0.7, 0.05), ("0.70", 0.7, 0.005), ("118", 118, 0.5), ("6.674e-11", 6.674e-11, 5e-15),
    ("6.674 × 10^-11", 6.674e-11, 5e-15), ("5.97 x 10²⁴", 5.97e24, 5e21), ("−1.5", -1.5, 0.05), ("101,325", 101325, 0.5),
    ("2", 2, None),  # a small whole number is a choice, not a rounded value
    ("2.0", 2, 0.05), ("0.7", 0.8, None), ("8/3", 8 / 3, None), ("about 3", 3, None), (None, 1, None), ("0", 0, None),
])
def test_half_unit(text, value, half):
    got = dg.half_unit(text, value)
    assert got is None if half is None else got == pytest.approx(half)


# ---------- fixed-step schemes --------------------------------------------------------

@pytest.mark.parametrize("scheme,order", [("euler", 1), ("symplectic_euler", 1), ("midpoint", 2), ("heun", 2), ("leapfrog", 2), ("rk4", 4)])
def test_schemes_have_their_textbook_order(scheme, order):
    err = []
    for h in (0.05, 0.025):
        with using(Override(scheme=scheme, step=h)):
            s = solve_ivp(lambda t, y: np.array([y[1], -y[0]]), (0, 5), [1.0, 0.0], rtol=1e-8, atol=1e-10)
        err.append(np.hypot(s.y[0, -1] - np.cos(5), s.y[1, -1] + np.sin(5)))
    assert np.log2(err[0] / err[1]) == pytest.approx(order, abs=0.15)


def test_leapfrog_refuses_velocity_dependent_force():
    with using(Override(scheme="leapfrog", step=0.1)), pytest.raises(ValueError, match="velocity"):
        solve_ivp(lambda t, y: np.array([y[1], -y[0] - 0.1 * y[1]]), (0, 5), [1.0, 0.0], rtol=1e-8, atol=1e-10)


def test_override_does_not_leak():
    f = lambda t, y: -y  # noqa: E731
    with using(Override(scheme="euler", step=0.5)):
        rough = solve_ivp(f, (0, 1), [1.0], rtol=1e-8, atol=1e-10).y[0, -1]
    assert rough == pytest.approx(0.25)
    assert solve_ivp(f, (0, 1), [1.0], rtol=1e-8, atol=1e-10).y[0, -1] == pytest.approx(np.exp(-1), abs=1e-7)


def test_fixed_step_stops_at_terminal_event():
    raw = oscillator(events=[{"name": "zero", "condition": "x", "direction": "falling", "terminal": True}], validation_targets=[])
    with using(Override(scheme="leapfrog", step=0.01)):
        r = simulate(ModelSpec.model_validate(raw))
    assert r.t[-1] == pytest.approx(np.pi / 2, abs=1e-4)


# ---------- the tests on known causes ---------------------------------------------------

def test_skydive_rounding_of_drag_coefficient():
    d, t = run(SKYDIVE, 1)
    assert d.failed and d.computed == pytest.approx(58.7, abs=0.1)
    assert t["solver"].status == "not_enough" and t["method"].status == "not_tested"
    r = t["rounding"]
    assert r.status == "can_explain" and "all 3 checks pass" in r.text
    assert 0.65 <= r.witness["Cd"] < 0.75
    assert "stays failed" in d.summary and d.runs <= dg.MAX_RUNS
    # The claim is true: running at those values passes every check.
    got = dg.run_one(ModelSpec.model_validate(SKYDIVE).model_dump(), {"params": r.witness})
    assert got["passed"] == [True, True, True]


def test_fput_paper_method():
    d, t = run(EXAMPLES["fput"].model_dump(mode="json"), 1)
    assert t["solver"].status == "not_enough"
    assert t["rounding"].status == "not_tested"
    assert t["method"].status == "can_explain" and t["method"].low == pytest.approx(10035, abs=15)


def test_nothing_explains_a_wrong_model():
    raw = oscillator()
    raw["parameters"][0].update(printed_value="1.00", exact=False)
    d, t = run(raw)
    assert t["rounding"].status == "not_enough" and t["rounding"].low < 6.283 < t["rounding"].high < 6.4
    assert "None of the tested reasons" in d.summary


def test_exact_whole_numbers_are_never_varied():
    raw = oscillator()
    raw["parameters"][0].update(default=10, max=50, printed_value="10", exact=True)
    _, t = run(raw)
    assert t["rounding"].status == "not_tested" and "k: marked as exact" in t["rounding"].text


def live_skydive(**cd) -> dict:
    """As the live extraction of 30 Dec 2026: every value marked exact, no tolerance on the top speed."""
    raw = json.loads(json.dumps(SKYDIVE))
    for p in raw["parameters"]:
        p["exact"] = True
        if p["name"] == "Cd":
            p.update(cd)
    raw["validation_targets"][0]["tolerance"] = None
    return raw


def test_value_marked_exact_is_tested_with_an_if():
    raw = live_skydive()
    raw["validation_targets"][0]["tolerance"] = 0.01
    _, t = run(raw, 1)
    assert t["rounding"].status == "can_explain" and "only if" in t["rounding"].text and "all 3 checks pass" in t["rounding"].text


def test_two_failures_that_need_different_values_are_not_explained():
    """Held to 0.2%, the top speed needs Cd near 0.696 and its time needs 0.67. Each alone would look like a reason."""
    seen = []
    for check in (0, 1):
        d, t = run(live_skydive(), check)
        assert t["rounding"].status == "partly" and "fix every failed check at once" in t["rounding"].text
        assert "partial" in d.summary
        seen.append(t["rounding"].witness["Cd"])
    assert abs(seen[0] - seen[1]) > 0.01


def test_printed_number_is_read_from_the_quote():
    raw = live_skydive(printed_value=None, exact=False, citation={
        "page_number": 1, "quote_snippet": "Cd is the coefficient of drag, taken to be 0.7 [4] throughout the dive"})
    raw["validation_targets"][0]["tolerance"] = 0.01
    for t in raw["validation_targets"]:
        t["citation"] = {"page_number": 2, "quote_snippet": "maximum velocity of 444.8 at 60 seconds, reaching mach 1.5"}
    for p in raw["parameters"]:
        if p["name"] != "Cd":
            p["printed_value"] = None
    _, t = run(raw, 1)
    assert t["rounding"].status == "can_explain" and "prints as 0.7" in t["rounding"].text and "only if" not in t["rounding"].text


@pytest.mark.parametrize("quote,value,text", [
    ("A value of 118kg [3] was used", 118, "118"), ("taken to be 0.18m2[4] throughout", 0.18, "0.18"),
    ("a constant 0.029kgmol−1 [5]", 0.029, "0.029"), ("beta = 0.30 or about 0.3", 0.3, "0.30"), ("see table 4", 0.7, None),
    ("G = 6.674 × 10^-11 in SI", 6.674e-11, "6.674 × 10^-11"),
])
def test_number_in_quote(quote, value, text):
    from app.schemas import Parameter

    p = Parameter(name="q", default=value, min=value, max=value, citation={"page_number": 1, "quote_snippet": quote})
    assert dg.printed_text(p, value) == text


def test_old_spec_says_upload_again():
    _, t = run(oscillator())
    assert "Upload the paper again" in t["rounding"].text


def test_explaining_one_check_by_breaking_another_is_only_partly():
    raw = oscillator()
    raw["parameters"][0].update(printed_value="1.", default=1.0, exact=False)
    raw["parameters"][0]["printed_value"] = "1.0"
    raw["validation_targets"][0].update(expected_value=6.2, tolerance=0.002)
    raw["validation_targets"].append({"quantity": "omega", "expected_value": 1.0, "expression": "x", "metric": "angular_frequency", "tolerance": 0.002})
    d, t = run(raw)
    assert t["rounding"].status == "partly" and "cannot be the whole reason" in t["rounding"].text
    assert "partial" in d.summary


def two_gains(expected: list[float]) -> dict:
    """x settles at a + b and y at a - b, so moving both can hit any pair of targets."""
    return {
        "title": "two gains", "kind": "ode",
        "state_variables": [{"name": "x", "initial_value": 0}, {"name": "y", "initial_value": 0}],
        "parameters": [{"name": n, "default": 1.5, "min": 0, "max": 3, "printed_value": "1.5", "exact": False} for n in "ab"],
        "equations": [{"state": "x", "rhs": "a + b - x"}, {"state": "y", "rhs": "a - b - y"}],
        "time_span": {"t_start": 0, "t_end": 30, "n_points": 300},
        "validation_targets": [{"quantity": q, "expected_value": e, "expression": q, "metric": "final_value", "tolerance": 0.002 if e > 1 else 0.02}
                               for q, e in zip("xy", expected)],
        "confidence": {"level": "high"},
    }


def test_two_values_for_two_failures_is_weak():
    d, t = run(two_gains([3.05, 0.03]))
    r = t["rounding"]
    assert len(r.witness) == 2 and r.status == "partly" and "weak evidence" in r.text and "2 values" in r.text
    assert "weak" in d.summary


def test_fewest_values_are_moved():
    raw = two_gains([3.04, 0.04])  # a alone does it: 1.54
    d, t = run(raw)
    assert list(t["rounding"].witness) == ["a"] and t["rounding"].status == "can_explain" and "both checks pass" in t["rounding"].text


def test_moved_slider_is_named_first():
    raw = oscillator()
    raw["validation_targets"][0]["expected_value"] = 6.283
    d, t = run(raw, params={"k": 2.0})
    assert list(t) == ["sliders"] and t["sliders"].status == "can_explain" and "k" in t["sliders"].text
    assert d.computed == pytest.approx(2 * np.pi / np.sqrt(2), rel=1e-3)


def test_assumed_start_varies_by_ten_percent():
    raw = oscillator(assumptions=[{"target": "initial position", "value": "1", "reason": "not stated"},
                                  {"target": "initial velocity", "value": "0", "reason": "not stated"}])
    raw["validation_targets"] = [{"quantity": "largest x", "expected_value": 1.07, "expression": "x", "metric": "max", "tolerance": 0.005}]
    _, t = run(raw)
    s = t["start"]
    assert s.status == "can_explain" and s.witness["x"] == pytest.approx(1.07, abs=0.01)
    assert "assumed 1" in s.text and "10%" in s.text and "v is assumed to start at 0" in s.text


def test_app_solver_can_be_the_reason():
    """Only 20 saved points in 40 time units: the lowest point is missed, and a run with more points finds them."""
    raw = oscillator(time_span={"t_start": 0, "t_end": 40, "n_points": 20})
    raw["validation_targets"] = [{"quantity": "smallest x", "expected_value": -1.0, "expression": "x", "metric": "min", "tolerance": 0.002}]
    d, t = run(raw)
    assert d.failed and t["solver"].status == "can_explain" and "usual precision" in t["solver"].text


def test_budget_is_respected(monkeypatch):
    monkeypatch.setattr(dg, "MAX_RUNS", 4)
    d, t = run(SKYDIVE, 1)
    assert d.runs <= 4 and "limit of 4 runs" in t["rounding"].text and t["method"].status == "not_tested"


@pytest.mark.parametrize("name", ["heat_equation", "cantilever", "pendulum_hamiltonian", "logistic_map", "langevin_ou", "mackey_glass", "integrate_and_fire", "kuramoto"])
def test_every_kind_gives_an_answer(name):
    raw = EXAMPLES[name].model_dump(mode="json")
    v = raw["validation_targets"][0]
    v.update(expected_value=(v["expected_value"] or 1) * 1.7, tolerance=0.01, tolerance_reason=None, printed_value=None)
    d, t = run(raw)
    assert d.failed and list(t) == ["solver", "rounding", "start", "method"]
    assert t["solver"].status in ("not_enough", "not_tested") and "run did not work" not in t["solver"].text
    assert "None of the tested reasons" in d.summary


def test_endpoint():
    r = client.post("/diagnose", json={"spec": SKYDIVE, "check": 1})
    assert r.status_code == 200 and r.json()["tests"][1]["status"] == "can_explain"
    assert client.post("/diagnose", json={"spec": SKYDIVE, "check": 9}).status_code == 422
    ok = client.post("/diagnose", json={"spec": SKYDIVE, "check": 0}).json()
    assert ok["failed"] is False and ok["tests"] == []
