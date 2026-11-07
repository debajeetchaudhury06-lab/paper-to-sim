import numpy as np
import pytest
from pydantic import ValidationError

from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import compare_curves


def decay(curves, t_end=5.0):
    """x' = -k x, x(0) = 1  ->  x = exp(-k t)."""
    return ModelSpec.model_validate(
        {
            "title": "decay",
            "state_variables": [{"name": "x", "initial_value": 1.0}],
            "parameters": [{"name": "k", "default": 1.0, "min": 0.1, "max": 5}],
            "equations": [{"state": "x", "rhs": "-k*x"}],
            "time_span": {"t_start": 0, "t_end": t_end, "n_points": 300},
            "reference_curves": curves,
            "confidence": {"level": "high"},
        }
    )


def curve(f, expr="x", ts=np.linspace(0, 5, 20), kind="formula"):
    return {"label": "c", "expression": expr, "points": [[float(t), float(f(t))] for t in ts], "kind": kind, "source": "Fig. 1"}


def run(spec, **params):
    return compare_curves(spec, simulate(spec, params=params))


def test_exact_curve_is_close():
    c = run(decay([curve(lambda t: np.exp(-t))]))[0]
    assert c.checkable and c.nrmse < 1e-4 and c.verdict == "close"
    assert c.points_used == 20 and len(c.sim_y) == 300


def test_wrong_parameter_gives_poor_match():
    c = run(decay([curve(lambda t: np.exp(-t))]), k=3.0)[0]
    assert c.verdict == "poor"


def test_derived_expression():
    c = run(decay([curve(lambda t: 2 * np.exp(-t), expr="2*x")]))[0]
    assert c.verdict == "close"


def test_digitized_noise_is_tolerated_and_noted():
    rng = np.random.default_rng(0)
    c = run(decay([curve(lambda t: np.exp(-t) + rng.normal(0, 0.01), kind="digitized")]))[0]
    assert c.verdict == "close" and "read off a figure" in c.note


def test_points_outside_span_are_ignored():
    c = run(decay([curve(lambda t: np.exp(-t), ts=np.linspace(0, 10, 21))]))[0]
    assert c.checkable and c.points_used == 11 and "outside" in c.note


def test_all_points_outside_span():
    c = run(decay([curve(lambda t: 0.0, ts=np.linspace(20, 30, 5))]))[0]
    assert not c.checkable


def test_bad_expression_not_checkable():
    c = run(decay([curve(lambda t: 1.0, expr="x*m")]))[0]
    assert not c.checkable and "unknown symbol 'm'" in c.note


def test_points_sorted_and_validated():
    spec = decay([{"label": "c", "expression": "x", "points": [[2, 0.1], [0, 1.0], [1, 0.4]], "kind": "digitized", "source": "s"}])
    assert [p[0] for p in spec.reference_curves[0].points] == [0, 1, 2]
    with pytest.raises(ValidationError):
        decay([{"label": "c", "expression": "x", "points": [[0, 1]], "kind": "formula", "source": "s"}])


def test_kermack_overlay_matches_documented_gap():
    from app.main import EXAMPLES

    spec = EXAMPLES["kermack1927"]
    c = compare_curves(spec, simulate(spec))[0]
    # Exact ODE vs the paper's series-approximation fit: about 5% apart, as documented.
    assert c.checkable and 0.03 < c.nrmse < 0.08
