"""v3.2: event-driven ODEs (impacts, spikes and resets, switches)."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import EXAMPLES, app
from app.schemas import ModelSpec
from app.solver import MAX_EVENTS, simulate
from app.validation import validate

client = TestClient(app)


def ball(e=0.8, h=1.0, t_end=6.0, events=None, targets=None):
    return ModelSpec.model_validate(
        {
            "title": "ball",
            "state_variables": [{"name": "y", "initial_value": h}, {"name": "v", "initial_value": 0.0}],
            "parameters": [{"name": "g", "default": 9.81, "min": 1, "max": 20}, {"name": "e", "default": e, "min": 0, "max": 1}],
            "equations": [{"state": "y", "rhs": "v"}, {"state": "v", "rhs": "-g"}],
            "events": events
            if events is not None
            else [{"name": "bounce", "condition": "y", "direction": "falling", "reset": [{"state": "v", "value": "-e*v"}]}],
            "time_span": {"t_end": t_end, "n_points": 1000},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


def lif(RI=20.0, t_end=200.0, targets=None):
    return ModelSpec.model_validate(
        {
            "title": "lif",
            "state_variables": [{"name": "V", "initial_value": -65.0}],
            "parameters": [{"name": "tau", "default": 10, "min": 1, "max": 50}, {"name": "RI", "default": RI, "min": 0, "max": 60}],
            "equations": [{"state": "V", "rhs": "(-(V + 65) + RI)/tau"}],
            "events": [{"name": "spike", "condition": "V + 50", "direction": "rising", "reset": [{"state": "V", "value": "-65"}]}],
            "time_span": {"t_end": t_end, "n_points": 2000},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


def check(metric, expected, event, **kw):
    return {"quantity": metric, "expected_value": expected, "metric": metric, "event": event, "location_in_paper": "t", **kw}


# ---- bouncing ball ----------------------------------------------------------------

def test_bounce_times_are_a_geometric_series():
    r = simulate(ball())
    t1 = math.sqrt(2 / 9.81)
    exact = [t1 + 2 * t1 * sum(0.8**k for k in range(1, n + 1)) for n in range(10)]
    assert np.allclose(r.events["bounce"][:10], exact, rtol=1e-7)


def test_zeno_pileup_stops_the_run_at_the_rest_time():
    r = simulate(ball())
    t_rest = math.sqrt(2 / 9.81) * 1.8 / 0.2
    assert "Zeno" in r.message
    assert r.events["bounce"][-1] == pytest.approx(t_rest, rel=1e-6)
    assert r.t[-1] == pytest.approx(t_rest, rel=1e-6)


def test_ball_never_goes_through_the_floor():
    r = simulate(ball())
    assert r.states["y"].min() > -1e-9


def test_jump_is_stored_as_two_points():
    r = simulate(ball(t_end=1.0))
    i = int(np.where(np.isclose(r.t, r.events["bounce"][0]))[0][0])
    assert r.t[i] == r.t[i + 1] and r.states["v"][i] < 0 < r.states["v"][i + 1]
    assert r.states["v"][i + 1] == pytest.approx(-0.8 * r.states["v"][i])


def test_terminal_event_stops_at_first_impact():
    s = ball(events=[{"name": "land", "condition": "y", "direction": "falling", "terminal": True}])
    r = simulate(s)
    assert r.t[-1] == pytest.approx(math.sqrt(2 / 9.81), rel=1e-7) and "terminal" in r.message


def test_record_only_event_does_not_change_the_motion():
    # Record each time the ball passes y = 0.5 going down, with no reset.
    s = ball(events=[
        {"name": "bounce", "condition": "y", "direction": "falling", "reset": [{"state": "v", "value": "-e*v"}]},
        {"name": "half", "condition": "y - 0.5", "direction": "falling"},
    ])
    r = simulate(s)
    assert r.events["half"][0] == pytest.approx(math.sqrt(2 * 0.5 / 9.81), rel=1e-7)
    assert r.events["bounce"][0] == pytest.approx(math.sqrt(2 / 9.81), rel=1e-7)


def test_event_cap():
    # e = 1: elastic, no Zeno; bounce many times on a short fall.
    s = ball(e=1.0, h=1e-4, t_end=100.0)
    r = simulate(s)
    assert len(r.events["bounce"]) == MAX_EVENTS and "stopped after" in r.message


# ---- integrate-and-fire --------------------------------------------------------------

def test_lif_rate_matches_formula():
    T = 10 * math.log(20 / 5)
    s = lif(targets=[check("event_rate", 1 / T, "spike", tolerance=1e-6), check("mean_event_interval", T, "spike", tolerance=1e-6),
                     check("first_event_time", T, "spike", tolerance=1e-6)])
    assert all(v.passed for v in validate(s, simulate(s)))


def test_lif_below_threshold_never_fires():
    s = lif(RI=10.0, targets=[check("event_count", 0, "spike", tolerance=0.0), check("first_event_time", 1, "spike")])
    v = validate(s, simulate(s))
    assert v[0].passed and v[0].computed == 0
    assert not v[1].checkable and "never happened" in v[1].note


def test_event_window():
    T = 10 * math.log(4)
    s = lif(targets=[check("event_count", 7, "spike", tolerance=0.0, t_window=[0, 100])])
    assert validate(s, simulate(s))[0].computed == math.floor(100 / T)


# ---- schema --------------------------------------------------------------------------

def test_reset_of_unknown_state_rejected():
    with pytest.raises(ValidationError, match="unknown states"):
        ball(events=[{"name": "b", "condition": "y", "reset": [{"state": "w", "value": "0"}]}])


def test_event_metric_needs_known_event():
    with pytest.raises(ValidationError, match="not in events"):
        ball(targets=[check("event_count", 1, "nope")])
    with pytest.raises(ValidationError, match="needs event"):
        ball(targets=[{"quantity": "n", "expected_value": 1, "metric": "event_count", "location_in_paper": "t"}])


def test_lyapunov_rejected_with_events():
    with pytest.raises(ValidationError, match="ignores the jumps"):
        ball(targets=[{"quantity": "l", "expected_value": 0.1, "metric": "lyapunov", "expression": "y", "location_in_paper": "t"}])


def test_events_only_for_ode():
    raw = EXAMPLES["logistic_map"].model_dump()
    raw["events"] = [{"name": "b", "condition": "x - 0.5"}]
    with pytest.raises(ValidationError, match="only for kind 'ode'"):
        ModelSpec.model_validate(raw)


def test_unsafe_condition_rejected():
    from app.parser import ParseError
    from app.solver import SimulationError

    s = ball(events=[{"name": "b", "condition": "__import__('os').getcwd()"}])
    with pytest.raises((ParseError, SimulationError)):
        simulate(s)


# ---- endpoint ------------------------------------------------------------------------

def test_endpoint_returns_events():
    body = client.post("/simulate", json={"spec": EXAMPLES["integrate_and_fire"].model_dump()}).json()
    assert len(body["events"]["spike"]) == 14
    assert all(v["passed"] for v in body["validations"])
    assert "resting point" in body["analysis"]["note"]


def test_endpoint_slider_changes_rate():
    body = client.post("/simulate", json={"spec": EXAMPLES["integrate_and_fire"].model_dump(), "params": {"RI": 30.0}}).json()
    T = 10 * math.log(30 / 15)
    assert body["validations"][0]["computed"] == pytest.approx(1 / T, rel=1e-6)
    assert body["validations"][0]["passed"] is False  # the paper's value is for RI = 20
