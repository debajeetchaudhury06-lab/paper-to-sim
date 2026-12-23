"""v3.5: linear eigenvalue problems (energy levels, vibration modes, buckling loads)."""

import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.eigen import cheb, eigen_sanity, solve_eigen
from app.main import EXAMPLES, app
from app.schemas import ModelSpec, SweepMeasure
from app.solver import SimulationError, simulate
from app.sweep import sweep
from app.validation import validate

client = TestClient(app)


def spec(eig, params=(), targets=None):
    return ModelSpec.model_validate(
        {
            "title": "e",
            "kind": "eigen",
            "parameters": [{"name": k, "default": v, "min": -100, "max": 100} for k, v in params],
            "eigen": eig,
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


def box(L=1.0, targets=None):
    return spec({"x_min": 0, "x_max": L, "A": [{"order": 2, "coef": "-1/2"}],
                 "left": {"type": "dirichlet"}, "right": {"type": "dirichlet"}, "n_modes": 6}, targets=targets)


def check(mode, expected, expr=None, tol=1e-6):
    return {"quantity": f"mode {mode}", "expected_value": expected, "metric": "eigenvalue", "mode": mode,
            "expression": expr, "tolerance": tol, "location_in_paper": "t"}


# ---- the method --------------------------------------------------------------------

def test_chebyshev_derivative_is_exact_for_polynomials():
    x, D = cheb(12)
    assert np.allclose(D @ x**5, 5 * x**4, atol=1e-11)
    assert np.allclose(D @ D @ np.sin(x), -np.sin(x), atol=1e-9)


@pytest.mark.parametrize("L", [1.0, 2.5])
def test_particle_in_a_box(L):
    r = simulate(box(L))
    exact = [(k * math.pi / L) ** 2 / 2 for k in range(1, 7)]
    assert np.allclose(r.values, exact, rtol=1e-9)


def test_box_mode_shapes_are_sines():
    r = simulate(box())
    y = r.modes[1]  # second mode: sqrt(2) sin(2 pi x), positive first
    assert np.allclose(y, math.sqrt(2) * np.sin(2 * math.pi * r.x), atol=1e-6)


def test_neumann_and_periodic():
    neu = simulate(spec({"x_min": 0, "x_max": math.pi, "A": [{"order": 2, "coef": "-1"}],
                         "left": {"type": "neumann"}, "right": {"type": "neumann"}, "n_modes": 4}))
    assert np.allclose(neu.values, [0, 1, 4, 9], atol=1e-9)
    ring = simulate(spec({"x_min": 0, "x_max": 2 * math.pi, "A": [{"order": 2, "coef": "-1"}],
                          "left": {"type": "periodic"}, "right": {"type": "periodic"}, "n_modes": 5}))
    assert np.allclose(ring.values, [0, 1, 1, 4, 4], atol=1e-8)  # doubly degenerate cos / sin pairs


# ---- demos against exact values ----------------------------------------------------

@pytest.mark.parametrize("name", ["quantum_oscillator", "hydrogen", "cantilever", "euler_buckling"])
def test_demo_checks_pass(name):
    s = EXAMPLES[name]
    r = simulate(s)
    assert all(v.passed for v in validate(s, r))
    assert all(x.passed for x in eigen_sanity(s, r))


def test_oscillator_ladder():
    r = simulate(EXAMPLES["quantum_oscillator"], params={"w": 2.0})
    assert np.allclose(r.values, [2 * (k + 0.5) for k in range(6)], rtol=1e-10)
    assert r.potential is not None and np.nanmin(r.potential) == pytest.approx(0, abs=2e-3)


def test_hydrogen_l_degeneracy():
    # Bohr levels do not depend on l: with l = 1 the lowest is n = 2.
    r = simulate(EXAMPLES["hydrogen"], params={"l": 1.0})
    assert r.values[0] == pytest.approx(-0.125, rel=1e-8) and r.values[1] == pytest.approx(-1 / 18, rel=1e-7)


def test_cantilever_frequency_ratio_and_scaling():
    r = simulate(EXAMPLES["cantilever"], params={"EI": 4.0})
    w = np.sqrt(r.values)
    assert w[0] == pytest.approx(2 * 1.8751040687**2, rel=1e-6)  # omega scales as sqrt(EI)
    assert w[1] / w[0] == pytest.approx((4.6940911330 / 1.8751040687) ** 2, rel=1e-6)


def test_buckling_loads():
    r = simulate(EXAMPLES["euler_buckling"])
    assert np.allclose(r.values, [k**2 * math.pi**2 for k in (1, 2, 3)], rtol=1e-7)


def test_fourth_order_is_converged_at_default_points():
    s = EXAMPLES["cantilever"]
    _, v32, _, _ = solve_eigen(s, {"EI": 1, "rhoA": 1}, 32)
    _, v48, _, _ = solve_eigen(s, {"EI": 1, "rhoA": 1}, 48)
    # 5e-6, not 1e-6: D^4 round-off differs by about 1e-6 between LAPACK builds (seen with numpy 2.5)
    assert np.allclose(v32[:4], v48[:4], rtol=5e-6)


# ---- sanity checks -----------------------------------------------------------------

def test_discontinuous_potential_is_flagged_as_not_converged():
    # Finite square well: the coefficient jumps, so spectral convergence is lost; refinement must say so.
    s = spec({"x_min": -5, "x_max": 5, "A": [{"order": 2, "coef": "-1/2"}, {"order": 0, "coef": "10*Heaviside(abs(x) - 1)"}],
              "left": {"type": "dirichlet"}, "right": {"type": "dirichlet"}, "n_grid": 60, "n_modes": 3})
    ref = [x for x in eigen_sanity(s, simulate(s)) if x.kind == "grid_refinement"][0]
    assert ref.passed is False and "not converged" in ref.note


def test_node_count_check_runs_for_sturm_liouville():
    s = EXAMPLES["quantum_oscillator"]
    nodes = [x for x in eigen_sanity(s, simulate(s)) if x.kind == "nodes"]
    assert nodes and nodes[0].passed


def test_node_count_skipped_when_theorem_does_not_apply():
    s = EXAMPLES["euler_buckling"]  # 4th order: Sturm's theorem in this form does not apply
    assert not [x for x in eigen_sanity(s, simulate(s)) if x.kind == "nodes"]


# ---- checks ------------------------------------------------------------------------

def test_expression_on_eigenvalue():
    # sqrt(2 lam) = k pi / L for the box: the wavenumber.
    s = box(targets=[check(1, math.pi, expr="sqrt(2*lam)"), check(3, 3 * math.pi, expr="sqrt(2*lam)")])
    assert all(v.passed for v in validate(s, simulate(s)))


def test_mode_beyond_n_modes_rejected():
    with pytest.raises(ValidationError, match="n_modes"):
        box(targets=[check(9, 1.0)])


def test_eigenvalue_expression_uses_paper_name():
    s = EXAMPLES["cantilever"]
    v = validate(s, simulate(s))
    assert v[0].computed == pytest.approx(1.8751040687**2, rel=1e-6)  # sqrt(omega2)


# ---- schema ------------------------------------------------------------------------

@pytest.mark.parametrize(
    "change, msg",
    [
        ({"left": {"type": "clamped"}}, "does not fit an order-2"),
        ({"left": {"type": "periodic"}}, "both ends"),
        ({"x_max": 0}, "greater than"),
        ({"A": [{"order": 3, "coef": "1"}]}, "order 2 or 4"),
        ({"A": [{"order": 2, "coef": "-y"}]}, "Unknown name|unknown"),
    ],
)
def test_schema_rejects(change, msg):
    raw = {"x_min": 0, "x_max": 1, "A": [{"order": 2, "coef": "-1/2"}], "left": {"type": "dirichlet"},
           "right": {"type": "dirichlet"}, **change}
    with pytest.raises(ValidationError, match=msg):
        spec(raw)


def test_fourth_order_point_cap():
    raw = EXAMPLES["cantilever"].model_dump()
    raw["eigen"]["n_grid"] = 120
    with pytest.raises(ValidationError, match="at most 64"):
        ModelSpec.model_validate(raw)


def test_only_eigenvalue_metric():
    with pytest.raises(ValidationError, match="only the eigenvalue metric"):
        box(targets=[{"quantity": "q", "expected_value": 1, "metric": "max", "expression": "y", "location_in_paper": "t"}])
    raw = EXAMPLES["van_der_pol"].model_dump()
    raw["validation_targets"][0]["metric"] = "eigenvalue"
    raw["validation_targets"][0]["mode"] = 1
    with pytest.raises(ValidationError, match="for kind 'eigen'"):
        ModelSpec.model_validate(raw)


def test_infinite_coefficient_inside_domain():
    s = spec({"x_min": -1, "x_max": 1, "A": [{"order": 2, "coef": "-1/2"}, {"order": 0, "coef": "sqrt(x)"}],
              "left": {"type": "dirichlet"}, "right": {"type": "dirichlet"}, "n_grid": 40})
    with pytest.raises(SimulationError, match="infinite or undefined"):
        simulate(s)


# ---- sweeps and endpoint -------------------------------------------------------------

def test_eigenvalue_sweep_is_linear_in_w():
    pts = []
    for msg in sweep(EXAMPLES["quantum_oscillator"], "w", 0.5, 2.0, 7, "measure", measure=SweepMeasure(metric="eigenvalue", mode=2)):
        if msg["type"] == "points":
            pts += msg["points"]
    for p in pts:
        assert p["y"] == pytest.approx(1.5 * p["value"], rel=1e-8)


def test_endpoint_returns_modes():
    body = client.post("/simulate", json={"spec": EXAMPLES["hydrogen"].model_dump()}).json()
    eg = body["eigen"]
    assert len(eg["values"]) == 5 and len(eg["modes"][0]) == len(eg["x"]) == 400
    assert eg["potential"][0] is None  # -1/r at r = 0 is sent as a gap, not as -inf
    assert body["analysis"] is None and body["t"] == []


def test_eigen_bifurcation_rejected():
    body = {"spec": EXAMPLES["quantum_oscillator"].model_dump(), "parameter": "w", "low": 0.5, "high": 2, "n": 5}
    assert client.post("/sweep", json=body).status_code == 422


def test_ask_summary_has_eigenvalues():
    from app.ask import _summarise

    out = _summarise(EXAMPLES["euler_buckling"], {}, {}, None)
    assert out["lowest_eigenvalues"][0] == pytest.approx(math.pi**2, rel=1e-7)
    json.dumps(out)
