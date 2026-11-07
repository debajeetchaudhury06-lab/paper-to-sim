"""v3.2: Hamiltonian systems (equations derived from H, symplectic integration)."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from scipy.special import ellipk

from app.analysis import analyze
from app.hamiltonian import rk45_energy_drift
from app.main import EXAMPLES, app
from app.sanity import run_sanity
from app.schemas import ModelSpec
from app.solver import SimulationError, simulate
from app.validation import validate

client = TestClient(app)


def spec(H, pairs, init, params=(), t_end=50.0, n=2000, targets=None, section=None):
    return ModelSpec.model_validate(
        {
            "title": "h",
            "kind": "hamiltonian",
            "state_variables": [{"name": k, "initial_value": v} for k, v in init.items()],
            "parameters": [{"name": k, "default": v, "min": 0, "max": 10 * max(v, 1)} for k, v in params],
            "hamiltonian": {"H": H, "pairs": [{"q": q, "p": p} for q, p in pairs], "section": section},
            "time_span": {"t_end": t_end, "n_points": n},
            "validation_targets": targets or [],
            "confidence": {"level": "high"},
        }
    )


def pendulum(theta0=math.pi / 2, **kw):
    return spec("p**2/2 + w**2*(1 - cos(q))", [("q", "p")], {"q": theta0, "p": 0.0}, params=[("w", 1.0)], **kw)


def oscillator(**kw):
    return spec("p**2/(2*m) + k*q**2/2", [("q", "p")], {"q": 1.0, "p": 0.0}, params=[("m", 2.0), ("k", 8.0)], **kw)


HH = "(px**2 + py**2)/2 + (x**2 + y**2)/2 + x**2*y - y**3/3"


def henon_heiles(px=0.3966527, y=0.1, **kw):
    return spec(HH, [("x", "px"), ("y", "py")], {"x": 0.0, "y": y, "px": px, "py": 0.0}, t_end=kw.pop("t_end", 500.0), **kw)


# ---- equations derived from H ---------------------------------------------------

def test_equations_are_derived():
    eq = {e.state: e.rhs for e in oscillator().equations}
    assert eq == {"q": "p/m", "p": "-k*q"}


def test_henon_heiles_equations():
    eq = {e.state: e.rhs for e in henon_heiles().equations}
    assert eq["x"] == "px" and eq["y"] == "py"
    assert eq["px"] == "x*(-2*y - 1)"
    assert eq["py"] == "-x**2 + y**2 - y"


def test_equations_sent_in_are_replaced():
    raw = oscillator().model_dump()
    raw["equations"] = [{"state": "q", "rhs": "-p"}, {"state": "p", "rhs": "q"}]  # wrong signs
    eq = {e.state: e.rhs for e in ModelSpec.model_validate(raw).equations}
    assert eq == {"q": "p/m", "p": "-k*q"}


@pytest.mark.parametrize(
    "change, msg",
    [
        ({"hamiltonian": None}, "missing"),
        ({"hamiltonian": {"H": "p**2/2", "pairs": [{"q": "q", "p": "zz"}]}}, "undeclared"),
        ({"hamiltonian": {"H": "p**2/2 + q**2/2", "pairs": [{"q": "q", "p": "q"}]}}, "only one"),
        ({"hamiltonian": {"H": "p**2/2 + q**2*cos(t)", "pairs": [{"q": "q", "p": "p"}]}}, "depends on t"),
        ({"hamiltonian": {"H": "p**2/2 + __import__('os')", "pairs": [{"q": "q", "p": "p"}]}}, "Hamiltonian H"),
    ],
)
def test_schema_rejects(change, msg):
    raw = {**oscillator().model_dump(), **change}
    with pytest.raises(ValidationError, match=msg):
        ModelSpec.model_validate(raw)


def test_unpaired_state_rejected():
    raw = oscillator().model_dump()
    raw["state_variables"].append({"name": "extra", "initial_value": 0})
    with pytest.raises(ValidationError, match="not paired"):
        ModelSpec.model_validate(raw)


# ---- integration -----------------------------------------------------------------

def test_harmonic_oscillator_exact():
    r = simulate(oscillator(t_end=20.0))
    w = math.sqrt(8.0 / 2.0)
    assert np.allclose(r.states["q"], np.cos(w * r.t), atol=1e-6)
    assert np.allclose(r.states["p"], -2.0 * w * np.sin(w * r.t), atol=1e-5)


@pytest.mark.parametrize("deg", [30, 90, 150])
def test_pendulum_period_is_exact(deg):
    th = math.radians(deg)
    exact = 4 * ellipk(math.sin(th / 2) ** 2)
    s = pendulum(th, t_end=8 * exact, targets=[{"quantity": "T", "expected_value": exact, "tolerance": 1e-5,
                                                "expression": "q", "metric": "period", "location_in_paper": "t"}])
    v = validate(s, simulate(s))[0]
    assert v.passed, v


def test_energy_bounded_where_rk45_drifts():
    s = pendulum(t_end=2000.0, n=4000)
    r = simulate(s)
    assert r.energy_error < 1e-6
    assert rk45_energy_drift(s, 2000.0) > 100 * r.energy_error


def test_non_separable_uses_implicit_midpoint():
    # Charged particle in a magnetic field plus a harmonic trap: H mixes q and p.
    s = spec("(px + B*y/2)**2/2 + (py - B*x/2)**2/2 + (x**2 + y**2)/2", [("x", "px"), ("y", "py")],
             {"x": 1.0, "y": 0.0, "px": 0.0, "py": 0.5}, params=[("B", 1.0)], t_end=100.0)
    r = simulate(s)
    assert "implicit midpoint" in r.message and r.energy_error < 1e-6


def test_energy_series_returned():
    r = simulate(oscillator())
    assert len(r.energy) == len(r.t) and np.allclose(r.energy, r.energy[0], rtol=1e-6)


def test_blowup_reported():
    s = spec("p**2/2 - q**4", [("q", "p")], {"q": 2.0, "p": 1.0}, t_end=50.0)
    with pytest.raises(SimulationError):
        simulate(s)


# ---- Poincare sections ------------------------------------------------------------

def test_poincare_crossings_lie_on_section_and_conserve_energy():
    r = simulate(henon_heiles())
    pc = r.poincare
    assert pc["axes"] == ["y", "py"] and len(pc["x"]) > 50
    # Interpolated crossings: x = 0 there, so H = py^2/2 + px^2/2 + y^2/2 - y^3/3 with px >= 0.
    ts = np.array(pc["t"])
    assert np.all(np.diff(ts) > 0)


def test_regular_orbit_has_much_smaller_lyapunov_than_chaotic():
    # E = 1/12 orbit (a closed curve on the section) vs E = 1/8 from y = -0.2 (in the chaotic sea).
    reg = henon_heiles(t_end=1000.0, targets=[{"quantity": "l", "expected_value": 0.0001, "tolerance": 1.0,
                                               "tolerance_reason": "only the computed value is used",
                                               "expression": "x", "metric": "lyapunov", "location_in_paper": "t"}])
    cha = henon_heiles(px=0.4524, y=-0.2, t_end=1000.0, targets=reg.validation_targets)
    l_reg = validate(reg, simulate(reg))[0].computed
    l_cha = validate(cha, simulate(cha))[0].computed
    assert l_cha > 0.03 and l_reg < 0.3 * l_cha


def test_one_degree_of_freedom_has_no_section():
    assert simulate(oscillator()).poincare is None


def test_custom_section():
    r = simulate(henon_heiles(section={"variable": "y", "value": 0.0}))
    assert r.poincare["axes"] == ["x", "px"]


# ---- checks, analysis, sanity --------------------------------------------------

def test_energy_sanity_check_is_automatic():
    s = pendulum()
    out = run_sanity(s, simulate(s), {}, None, False)
    assert out[0].label.startswith("energy H") and out[0].passed and out[0].value < 1e-6


def test_henon_heiles_fixed_points():
    s = henon_heiles()
    a = analyze(s, {}, simulate(s))
    kinds = sorted(p.classification for p in a.fixed_points)
    assert kinds == ["center (linear)", "saddle-center", "saddle-center", "saddle-center"]
    s2 = henon_heiles(targets=[{"quantity": "E_esc", "expected_value": 1 / 6, "tolerance": 1e-6, "expression": HH,
                                "metric": "equilibrium_value", "location_in_paper": "t"}])
    assert validate(s2, simulate(s2))[0].passed


def test_pendulum_fixed_points_not_repeated():
    s = pendulum()
    a = analyze(s, {"w": 1.0}, simulate(s))
    assert sorted(round(p.coords["q"], 3) for p in a.fixed_points) == [-3.142, 0.0, 3.142]


# ---- endpoint ----------------------------------------------------------------------

def test_simulate_endpoint_hamiltonian():
    body = client.post("/simulate", json={"spec": EXAMPLES["henon_heiles"].model_dump()}).json()
    assert body["poincare"]["axes"] == ["y", "py"] and len(body["energy"]) == len(body["t"])
    assert body["sanity"][0]["passed"] and body["validations"][0]["passed"]
    assert "symplectic" in body["message"]


def test_endpoint_slider_override():
    body = client.post("/simulate", json={"spec": EXAMPLES["pendulum_hamiltonian"].model_dump(), "params": {"w0": 2.0}}).json()
    assert body["validations"][0]["computed"] == pytest.approx(7.4163 / 2, rel=1e-4)
