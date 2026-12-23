import json
from pathlib import Path

import numpy as np
import pytest

from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import validate

PAPERS = Path(__file__).resolve().parents[2] / "papers"


def sho(target: dict, n_points: int = 300) -> ModelSpec:
    """x = cos(t), v = -sin(t) on [0, 10]."""
    return ModelSpec.model_validate(
        {
            "title": "SHO",
            "state_variables": [{"name": "x", "initial_value": 1.0}, {"name": "v", "initial_value": 0.0}],
            "parameters": [{"name": "k", "default": 1.0, "min": 0.1, "max": 5}],
            "equations": [{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-k*x"}],
            "time_span": {"t_start": 0, "t_end": 10, "n_points": n_points},
            "validation_targets": [{"quantity": "q", **target}],
            "confidence": {"level": "high"},
        }
    )


def check(target: dict, n_points: int = 300):
    spec = sho(target, n_points)
    return validate(spec, simulate(spec))[0]


@pytest.mark.parametrize(
    "metric,expr,expected",
    [
        ("max", "x", 1.0),
        ("min", "v", -1.0),
        ("time_of_min", "x", np.pi),
        ("first_local_max", "v", 1.0),  # -sin(t) first peaks at 3pi/2
        ("time_of_first_local_max", "v", 1.5 * np.pi),
        ("final_value", "x", np.cos(10)),
        ("max", "k*x**2 + v**2", 1.0),  # energy, derived expression with a parameter
    ],
)
def test_metrics_on_known_signal(metric, expr, expected):
    r = check({"expected_value": expected, "expression": expr, "metric": metric, "tolerance": 1e-3})
    assert r.checkable, r.note
    assert r.passed, (r.computed, expected)


def test_value_at():
    r = check({"expected_value": np.cos(2.5), "expression": "x", "metric": "value_at", "at_time": 2.5, "tolerance": 1e-3})
    assert r.passed


def test_peak_refinement_beats_grid():
    # 40 points over [0,10] -> step 0.256, so the raw grid point can miss the
    # peak at 3pi/2 by up to 0.13 (2.7%). The parabola fit gets well under 0.5%.
    # (Uses the first local max: cos has two equal global minima on [0,10],
    # which is exactly why time_of_max/min is ambiguous for periodic signals.)
    r = check(
        {"expected_value": 1.5 * np.pi, "expression": "v", "metric": "time_of_first_local_max", "tolerance": 0.005},
        n_points=40,
    )
    assert r.passed, r.computed


def test_mismatch_fails():
    r = check({"expected_value": 2.0, "expression": "x", "metric": "max", "tolerance": 0.05})
    assert r.checkable and not r.passed
    assert r.error == pytest.approx(0.5, abs=1e-3)


def test_zero_expected_uses_absolute_error():
    r = check({"expected_value": 0.0, "expression": "x", "metric": "value_at", "at_time": np.pi / 2, "tolerance": 1e-3})
    assert r.error_kind == "absolute" and r.passed


def test_default_tolerance_note():
    r = check({"expected_value": 1.0, "expression": "x", "metric": "max"})
    assert r.passed and "5%" in r.note


@pytest.mark.parametrize(
    "target,fragment",
    [
        ({"expected_value": 1.0}, "does not say what to measure"),
        ({"expression": "x", "metric": "max"}, "not given as a number"),
        ({"expected_value": 1.0, "expression": "x*m", "metric": "max"}, "unknown symbol 'm'"),
        ({"expected_value": 1.0, "expression": "x", "metric": "value_at", "at_time": 50}, "outside the simulated span"),
    ],
)
def test_not_checkable_cases(target, fragment):
    r = check(target)
    assert not r.checkable
    assert fragment in r.note


def test_value_at_requires_time():
    with pytest.raises(Exception, match="needs at_time"):
        sho({"expected_value": 1.0, "expression": "x", "metric": "value_at"})


def test_no_local_max():
    # x' = 1 is monotonic, so there is no local max.
    spec = ModelSpec.model_validate(
        {
            "title": "ramp",
            "state_variables": [{"name": "x", "initial_value": 0.0}],
            "equations": [{"state": "x", "rhs": "1"}],
            "time_span": {"t_start": 0, "t_end": 1},
            "validation_targets": [
                {"quantity": "q", "expected_value": 1, "expression": "x", "metric": "first_local_max"}
            ],
            "confidence": {"level": "high"},
        }
    )
    r = validate(spec, simulate(spec))[0]
    assert not r.checkable and "no local maximum" in r.note


# Expected verdict for every target in the saved paper specs. Kermack's peak
# height is a known, documented mismatch: the paper's 890 comes from a series
# approximation and the exact ODE peaks about 6% higher. The check must say so.
EXPECTED = {
    "lorenz1963": [True, True, True],
    "sir_prodanov": [True],
    "kermack1927": [True, False],
}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_paper_specs_reproduce_reported_values(name):
    path = PAPERS / f"{name}.spec.json"
    if not path.exists():
        pytest.skip(f"{path.name} not in papers/")
    spec = ModelSpec.model_validate(json.loads(path.read_text()))
    results = validate(spec, simulate(spec))
    assert all(r.checkable for r in results), [r.note for r in results]
    assert [r.passed for r in results] == EXPECTED[name], [(r.quantity, r.computed, r.expected) for r in results]


def test_old_single_target_specs_still_load():
    spec = ModelSpec.model_validate(
        {
            "title": "old",
            "state_variables": [{"name": "x", "initial_value": 1.0}],
            "equations": [{"state": "x", "rhs": "-x"}],
            "time_span": {"t_start": 0, "t_end": 1},
            "validation_target": {"quantity": "q", "expected_value": 1, "expression": "x", "metric": "max"},
            "confidence": {"level": "high"},
        }
    )
    assert len(spec.validation_targets) == 1
    assert "validation_target" not in spec.model_dump()


def test_at_most_three_targets():
    t = {"quantity": "q", "expected_value": 1.0, "expression": "x", "metric": "max"}
    sho(t)  # one target is fine
    with pytest.raises(Exception):
        ModelSpec.model_validate({**sho(t).model_dump(), "validation_targets": [t] * 4})


def test_loose_tolerance_needs_reason():
    with pytest.raises(Exception, match="tolerance_reason"):
        sho({"expected_value": 1.0, "expression": "x", "metric": "max", "tolerance": 0.1})


def test_loose_tolerance_with_reason_is_flagged():
    spec = sho(
        {
            "expected_value": 1.0,
            "expression": "x",
            "metric": "max",
            "tolerance": 0.1,
            "tolerance_reason": "read off a coarse plot",
        }
    )
    r = validate(spec, simulate(spec))[0]
    assert r.passed and r.loose_tolerance and r.tolerance_reason == "read off a coarse plot"


def test_tolerance_from_printed_digits_is_not_called_loose():
    # "1.5" is only good to 7%: that is the paper's rounding, not a tolerance someone chose
    from app.main import EXAMPLES
    from app.solver import simulate

    spec = EXAMPLES["van_der_pol"].model_copy(deep=True)
    vt = spec.validation_targets[0]
    vt.expected_value, vt.printed_value, vt.tolerance, vt.tolerance_reason = 1.5, "1.5", None, None
    r = validate(spec, simulate(spec))[0]
    assert r.tolerance > 0.05 and r.tolerance_source == "printed digits" and not r.loose_tolerance
