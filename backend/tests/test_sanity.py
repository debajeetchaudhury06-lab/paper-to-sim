"""v3.1: table checks, printed-digit tolerance and the automatic sanity checks."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import EXAMPLES, app
from app.sanity import REFINE_TOL, run_sanity
from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import compare_curves, printed_tolerance, validate

client = TestClient(app)


def decay(**extra):
    """x' = -k x, x(0) = 1  ->  x = exp(-k t)."""
    return ModelSpec.model_validate(
        {
            "title": "decay",
            "state_variables": [{"name": "x", "initial_value": 1.0}],
            "parameters": [{"name": "k", "default": 1.0, "min": 0.1, "max": 5}],
            "equations": [{"state": "x", "rhs": "-k*x"}],
            "time_span": {"t_start": 0, "t_end": 5, "n_points": 300},
            "confidence": {"level": "high"},
            **extra,
        }
    )


def sir(rhs_i="b*s*i - g*i"):
    return ModelSpec.model_validate(
        {
            "title": "SIR",
            "state_variables": [
                {"name": "s", "initial_value": 0.99},
                {"name": "i", "initial_value": 0.01},
                {"name": "r", "initial_value": 0.0},
            ],
            "parameters": [
                {"name": "b", "default": 0.5, "min": 0, "max": 2},
                {"name": "g", "default": 0.1, "min": 0, "max": 1},
            ],
            "equations": [
                {"state": "s", "rhs": "-b*s*i"},
                {"state": "i", "rhs": rhs_i},
                {"state": "r", "rhs": "g*i"},
            ],
            "time_span": {"t_start": 0, "t_end": 100, "n_points": 500},
            "conserved": [{"label": "total population", "expression": "s + i + r"}],
            "nonnegative": ["s", "i", "r"],
            "confidence": {"level": "high"},
        }
    )


def table(rows, tol=None):
    c = {"label": "Table 1", "expression": "x", "points": rows, "kind": "table", "source": "Table 1"}
    if tol is not None:
        c["tolerance"] = tol
    return decay(reference_curves=[c])


# ---- table checks -----------------------------------------------------------

def test_table_matching_rows_pass():
    rows = [[t, float(np.exp(-t))] for t in (0.5, 1, 2, 3)]
    c = compare_curves(table(rows), simulate(table(rows)))[0]
    assert c.is_check and c.passed and c.tolerance == pytest.approx(0.02)
    assert c.max_error < 1e-3


def test_table_wrong_rows_fail():
    rows = [[t, float(np.exp(-2 * t))] for t in (0.5, 1, 2, 3)]
    c = compare_curves(table(rows), simulate(table(rows)))[0]
    assert c.is_check and c.passed is False


def test_table_custom_tolerance():
    rows = [[t, float(1.05 * np.exp(-t))] for t in (0.5, 1, 2, 3)]
    spec = table(rows, tol=0.2)
    assert compare_curves(spec, simulate(spec))[0].passed
    spec = table(rows)
    assert compare_curves(spec, simulate(spec))[0].passed is False


def test_formula_curve_is_not_a_check():
    spec = decay(reference_curves=[{"label": "f", "expression": "x", "points": [[0, 1], [1, 0.37]], "kind": "formula", "source": "eq. 3"}])
    c = compare_curves(spec, simulate(spec))[0]
    assert c.is_check is False and c.passed is None


# ---- printed-digit tolerance -------------------------------------------------

@pytest.mark.parametrize(
    "printed, expected, tol",
    [("48.3", 48.3, 0.05 / 48.3), ("6.6633", 6.6633, 0.00005 / 6.6633), ("2e3", 2000, 500 / 2000), ("1,200", 1200, 0.5 / 1200)],
)
def test_printed_tolerance(printed, expected, tol):
    assert printed_tolerance(printed, expected) == pytest.approx(tol)


def test_printed_tolerance_ignores_mismatch_and_junk():
    assert printed_tolerance("48.3", 4.83) is None  # printed in other units
    assert printed_tolerance("about 5", 5.0) is None
    assert printed_tolerance(None, 5.0) is None


def test_printed_digits_raise_a_too_tight_tolerance():
    # x(1) = e^-1 = 0.3679. Printed as "0.37" -> half unit 0.005, so a 0.1% tolerance is not fair.
    vt = {"quantity": "x(1)", "expected_value": 0.37, "expression": "x", "metric": "value_at", "at_time": 1.0,
          "tolerance": 0.001, "printed_value": "0.37", "location_in_paper": "Table 2"}
    r = validate(decay(validation_targets=[vt]), simulate(decay(validation_targets=[vt])))[0]
    assert r.passed and r.tolerance_source == "printed digits"


def test_no_tolerance_uses_printed_digits():
    vt = {"quantity": "x(1)", "expected_value": 0.3679, "expression": "x", "metric": "value_at", "at_time": 1.0,
          "printed_value": "0.3679", "location_in_paper": "Table 2"}
    r = validate(decay(validation_targets=[vt]), simulate(decay(validation_targets=[vt])))[0]
    assert r.passed and r.tolerance_source == "printed digits"
    assert r.tolerance == pytest.approx(max(2 * 0.00005 / 0.3679, 0.002))


# ---- conservation and non-negativity ------------------------------------------

def test_sir_conserves_and_stays_nonnegative():
    spec = sir()
    out = run_sanity(spec, simulate(spec), {}, None, False)
    assert [s.kind for s in out] == ["conservation", "nonnegative", "nonnegative", "nonnegative"]
    assert all(s.passed for s in out)
    assert out[0].value < 1e-6


def test_sign_error_breaks_conservation():
    # A wrong sign on the recovery term in i' is a typical bad extraction.
    spec = sir(rhs_i="b*s*i + g*i")
    cons = run_sanity(spec, simulate(spec), {}, None, False)[0]
    assert cons.kind == "conservation" and cons.passed is False


def test_negative_value_is_caught():
    spec = decay(nonnegative=["x"]).model_copy()
    spec = ModelSpec.model_validate({**spec.model_dump(), "equations": [{"state": "x", "rhs": "-k"}]})
    s = run_sanity(spec, simulate(spec), {}, None, False)[0]
    assert s.kind == "nonnegative" and s.passed is False and s.value == pytest.approx(-4.0, abs=1e-6)


def test_bad_conserved_expression_is_reported_not_raised():
    spec = decay(conserved=[{"label": "bad", "expression": "x + zzz"}])
    s = run_sanity(spec, simulate(spec), {}, None, False)[0]
    assert s.passed is None and "Bad expression" in s.note


def test_nonnegative_must_name_a_variable():
    with pytest.raises(Exception):
        decay(nonnegative=["y"])


# ---- grid refinement -----------------------------------------------------------

def coarse(name, n):
    s = EXAMPLES[name]
    return s.model_copy(update={"pde": s.pde.model_copy(update={"n_grid": n})})


@pytest.mark.parametrize("name", ["heat_equation", "wave_string", "fisher_kpp"])
def test_demo_grids_are_converged(name):
    spec = EXAMPLES[name]
    s = run_sanity(spec, simulate(spec), {}, None, True)[-1]
    assert s.kind == "grid_refinement" and s.passed, s.note
    assert s.value <= REFINE_TOL


@pytest.mark.parametrize("name, n", [("wave_string", 101), ("fisher_kpp", 101)])
def test_coarse_grid_is_flagged(name, n):
    spec = coarse(name, n)
    s = run_sanity(spec, simulate(spec), {}, None, True)[-1]
    assert s.passed is False and "too coarse" in s.note


def test_refinement_only_on_request_and_only_for_pdes():
    spec = EXAMPLES["heat_equation"]
    assert all(s.kind != "grid_refinement" for s in run_sanity(spec, simulate(spec), {}, None, False))
    ode = sir()
    assert all(s.kind != "grid_refinement" for s in run_sanity(ode, simulate(ode), {}, None, True))


# ---- endpoint and demos --------------------------------------------------------

def test_simulate_endpoint_returns_sanity():
    body = client.post("/simulate", json={"spec": EXAMPLES["sir_prodanov"].model_dump()}).json()
    kinds = [s["kind"] for s in body["sanity"]]
    assert "conservation" in kinds and "nonnegative" in kinds
    assert all(s["passed"] for s in body["sanity"])


def test_simulate_endpoint_refine_check():
    spec = EXAMPLES["heat_equation"].model_dump()
    plain = client.post("/simulate", json={"spec": spec}).json()
    refined = client.post("/simulate", json={"spec": spec, "refine_check": True}).json()
    assert all(s["kind"] != "grid_refinement" for s in plain["sanity"])
    assert refined["sanity"][-1]["kind"] == "grid_refinement" and refined["sanity"][-1]["passed"]


def test_wave_energy_is_conserved():
    spec = EXAMPLES["wave_string"]
    cons = [s for s in run_sanity(spec, simulate(spec), {}, None, False) if s.kind == "conservation"]
    assert cons and all(s.passed for s in cons)


def test_kermack_population_conserved():
    spec = EXAMPLES["kermack1927"]
    out = run_sanity(spec, simulate(spec), {}, None, False)
    assert out and all(s.passed for s in out)
