"""v3.3: parameter sweeps, bifurcation diagrams and threshold checks."""

import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import EXAMPLES, app
from app.schemas import ModelSpec, SweepMeasure, ThresholdCheck
from app.sweep import branch_values, find_threshold, sweep
from app.solver import simulate

client = TestClient(app)


def collect(gen):
    pts, done = [], None
    for msg in gen:
        if msg["type"] == "points":
            pts.extend(msg["points"])
        else:
            done = msg
    return sorted(pts, key=lambda p: p["value"]), done


# ---- bifurcation diagrams ---------------------------------------------------------

@pytest.mark.parametrize("r, branches", [(2.8, 1), (3.2, 2), (3.5, 4), (3.56, 8)])
def test_logistic_branch_count(r, branches):
    spec = EXAMPLES["logistic_map"]
    res = simulate(spec, params={"r": r}, t_end=6000)
    vals = branch_values(spec, res, "x")
    assert len(np.unique(np.round(vals, 6))) == branches


def test_logistic_bifurcation_sweep():
    pts, done = collect(sweep(EXAMPLES["logistic_map"], "r", 2.8, 3.4, 13, "bifurcation", variable="x"))
    assert done["done"] == 13 and not done["stopped"]
    for p in pts:
        if abs(p["value"] - 3.0) < 0.03:
            continue  # at the bifurcation itself convergence is extremely slow
        n = len(np.unique(np.round(p["points"], 5)))
        assert n == (1 if p["value"] < 3 else 2), p["value"]


def test_ode_bifurcation_uses_local_maxima():
    spec = EXAMPLES["van_der_pol"]
    res = simulate(spec)
    vals = branch_values(spec, res, "x")
    assert len(vals) >= 3 and np.allclose(vals, 2.0086, rtol=2e-3)  # limit cycle: one branch at the amplitude


def test_settled_flow_gives_one_point():
    spec = EXAMPLES["sir_prodanov"]
    vals = branch_values(spec, simulate(spec), "s")
    assert len(vals) == 1


# ---- measure sweeps ---------------------------------------------------------------

def test_f_i_curve_matches_formula():
    spec = EXAMPLES["integrate_and_fire"]
    pts, _ = collect(sweep(spec, "RI", 10, 40, 16, "measure", measure=SweepMeasure(metric="event_rate", event="spike")))
    for p in pts:
        if p["value"] < 15:
            assert p["y"] == 0.0  # no firing below the rheobase: rate zero
        elif p["value"] > 15.5:
            assert p["y"] == pytest.approx(1 / (10 * math.log(p["value"] / (p["value"] - 15))), rel=1e-6)


def test_failed_points_do_not_stop_the_sweep():
    # r > 4 makes the logistic orbit escape: those points report an error, the rest still come back.
    pts, done = collect(sweep(EXAMPLES["logistic_map"], "r", 3.9, 4.3, 9, "measure",
                              measure=SweepMeasure(metric="max", expression="x")))
    assert done["done"] == 9
    assert any("escaped" in p.get("error", "") for p in pts)
    assert any("y" in p for p in pts)


def test_sweep_time_cap():
    _, done = collect(sweep(EXAMPLES["lorenz1963"], "r", 1, 40, 200, "bifurcation", variable="Z", timeout_s=0.5))
    assert "stopped after" in done["stopped"] and done["done"] < 200


# ---- threshold checks -------------------------------------------------------------

def test_rheobase_is_exact():
    tc = EXAMPLES["integrate_and_fire"].threshold_checks[0]
    r = find_threshold(EXAMPLES["integrate_and_fire"], tc)
    assert r["found"] and r["passed"] and r["value"] == pytest.approx(15.0, abs=2e-4)


def test_first_period_doubling():
    spec = EXAMPLES["logistic_map"]
    r = find_threshold(spec, spec.threshold_checks[0])
    assert r["passed"] and r["value"] == pytest.approx(3.0, abs=1e-3)


def test_feigenbaum_point():
    spec = EXAMPLES["logistic_map"]
    r = find_threshold(spec, spec.threshold_checks[1])
    assert r["passed"] and r["value"] == pytest.approx(3.5699456, abs=2e-4)


def test_no_crossing_reported():
    spec = EXAMPLES["integrate_and_fire"]
    tc = spec.threshold_checks[0].model_copy(update={"search_range": [0.0, 14.0], "expected_value": 10.0})
    r = find_threshold(spec, tc)
    assert not r["found"] and r["passed"] is None and "never crosses" in r["note"]


def test_direction_is_respected():
    spec = EXAMPLES["integrate_and_fire"]
    tc = spec.threshold_checks[0].model_copy(update={"direction": "falling"})
    assert not find_threshold(spec, tc)["found"]


def test_wrong_expected_value_fails():
    spec = EXAMPLES["integrate_and_fire"]
    tc = spec.threshold_checks[0].model_copy(update={"expected_value": 16.0})
    r = find_threshold(spec, tc)
    assert r["found"] and r["passed"] is False


# ---- schema -----------------------------------------------------------------------

def test_threshold_parameter_must_exist():
    raw = EXAMPLES["integrate_and_fire"].model_dump()
    raw["threshold_checks"][0]["parameter"] = "nope"
    with pytest.raises(ValidationError, match="not a parameter"):
        ModelSpec.model_validate(raw)


def test_threshold_expected_inside_range():
    with pytest.raises(ValidationError, match="outside search_range"):
        ThresholdCheck(quantity="q", parameter="r", search_range=[1, 2], measure=SweepMeasure(metric="max", expression="x"),
                       crosses=0.5, expected_value=3)


def test_threshold_measure_follows_target_rules():
    raw = EXAMPLES["integrate_and_fire"].model_dump()
    raw["threshold_checks"][0]["measure"] = {"metric": "event_count", "event": "nope"}
    with pytest.raises(ValidationError, match="not in events"):
        ModelSpec.model_validate(raw)


def test_equilibrium_value_cannot_be_swept():
    with pytest.raises(ValidationError, match="cannot be swept"):
        SweepMeasure(metric="equilibrium_value", expression="x")


# ---- endpoints --------------------------------------------------------------------

def test_sweep_endpoint_streams_ndjson():
    body = {"spec": EXAMPLES["logistic_map"].model_dump(), "parameter": "r", "low": 2.8, "high": 4.0, "n": 40}
    with client.stream("POST", "/sweep", json=body) as resp:
        assert resp.headers["content-type"].startswith("application/x-ndjson")
        msgs = [json.loads(line) for line in resp.iter_lines() if line]
    assert msgs[-1]["type"] == "done" and msgs[-1]["done"] == 40
    assert sum(len(m["points"]) for m in msgs if m["type"] == "points") == 40


@pytest.mark.parametrize(
    "change, status",
    [
        ({"parameter": "nope"}, 422),
        ({"low": 3.0, "high": 2.0}, 422),
        ({"mode": "measure"}, 422),
        ({"mode": "bifurcation", "variable": "nope"}, 422),
        ({"mode": "measure", "measure": {"metric": "event_count", "event": "spike"}}, 422),
    ],
)
def test_sweep_endpoint_rejects(change, status):
    body = {"spec": EXAMPLES["logistic_map"].model_dump(), "parameter": "r", "low": 2.8, "high": 4.0, "n": 10, **change}
    assert client.post("/sweep", json=body).status_code == status


def test_pde_bifurcation_rejected():
    body = {"spec": EXAMPLES["heat_equation"].model_dump(), "parameter": EXAMPLES["heat_equation"].parameters[0].name,
            "low": 0.1, "high": 1.0, "n": 5}
    assert client.post("/sweep", json=body).status_code == 422


def test_threshold_endpoint():
    r = client.post("/threshold", json={"spec": EXAMPLES["integrate_and_fire"].model_dump()}).json()
    assert len(r) == 1 and r[0]["passed"] and len(r[0]["coarse"]) == 24


def test_worker_failure_keeps_every_value():
    # A bad variable name crashes inside the worker: every value still comes back, marked as failed.
    pts, done = collect(sweep(EXAMPLES["logistic_map"], "r", 3.0, 3.5, 10, "bifurcation", variable="nope"))
    assert done["done"] == 10 and len(pts) == 10 and all("worker failed" in p["error"] for p in pts)
