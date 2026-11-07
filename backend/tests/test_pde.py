import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import EXAMPLES, app
from app.parser import ParseError
from app.schemas import ModelSpec
from app.solver import SimulationError, simulate
from app.validation import compare_curves, validate

D0 = {"type": "dirichlet", "value": "0"}
N0 = {"type": "neumann", "value": "0"}
PER = {"type": "periodic"}


def pde(fields, eqs, params=None, x=(0.0, 1.0), t_end=0.5, n=101, targets=None, curves=None):
    return ModelSpec.model_validate(
        {
            "title": "pde",
            "kind": "pde1d",
            "pde": {"x_min": x[0], "x_max": x[1], "n_grid": n, "fields": fields, "equations": eqs},
            "parameters": [{"name": k, "default": v, "min": -100, "max": 100} for k, v in (params or {}).items()],
            "time_span": {"t_start": 0, "t_end": t_end, "n_points": 101},
            "validation_targets": targets or [],
            "reference_curves": curves or [],
            "confidence": {"level": "high"},
        }
    )


def heat(left=D0, right=D0, init="sin(pi*x)", **kw):
    return pde([{"name": "u", "initial": init, "left": left, "right": right}], [{"field": "u", "rhs": "k*u_xx"}], {"k": 1.0}, **kw)


# ---------- solver accuracy against exact solutions ----------


def test_heat_dirichlet_exact():
    r = simulate(heat())
    exact = np.exp(-np.pi**2 * r.t)[:, None] * np.sin(np.pi * r.x)[None, :]
    assert np.abs(r.fields["u"] - exact).max() < 1e-4


def test_heat_neumann_exact():
    r = simulate(heat(N0, N0, "cos(pi*x)"))
    exact = np.exp(-np.pi**2 * r.t)[:, None] * np.cos(np.pi * r.x)[None, :]
    assert np.abs(r.fields["u"] - exact).max() < 1e-4


def test_neumann_conserves_heat():
    r = simulate(heat(N0, N0, "exp(-50*(x-0.3)**2)"))
    total = np.trapezoid(r.fields["u"], r.x, axis=1)
    assert np.ptp(total) / total[0] < 1e-3  # insulated rod: no heat lost


def test_periodic_advection_diffusion_exact():
    s = pde([{"name": "u", "initial": "sin(2*pi*x)", "left": PER, "right": PER}], [{"field": "u", "rhs": "-c*u_x + D*u_xx"}], {"c": 1.0, "D": 0.05}, t_end=1.0)
    r = simulate(s)
    k = 2 * np.pi
    exact = np.exp(-0.05 * k * k * r.t)[:, None] * np.sin(k * (r.x[None, :] - r.t[:, None]))
    assert np.abs(r.fields["u"] - exact).max() < 2e-3
    assert r.x[-1] < 1.0  # periodic grid does not duplicate the end point


def test_wave_two_fields_exact():
    s = pde(
        [{"name": "u", "initial": "sin(pi*x)", "left": D0, "right": D0}, {"name": "v", "initial": "0", "left": D0, "right": D0}],
        [{"field": "u", "rhs": "v"}, {"field": "v", "rhs": "c**2*u_xx"}],
        {"c": 1.0},
        t_end=2.0,
    )
    r = simulate(s)
    exact = np.cos(np.pi * r.t)[:, None] * np.sin(np.pi * r.x)[None, :]
    assert np.abs(r.fields["u"] - exact).max() < 1e-3



def test_time_dependent_dirichlet_value():
    s = pde([{"name": "u", "initial": "0", "left": {"type": "dirichlet", "value": "sin(w*t)"}, "right": D0}], [{"field": "u", "rhs": "u_xx"}], {"w": 3.0}, t_end=1.0)
    r = simulate(s)
    assert r.fields["u"][-1, 0] == pytest.approx(np.sin(3.0), abs=1e-9)


def test_parameter_override():
    r = simulate(heat(), params={"k": 0.5})
    exact = np.exp(-0.5 * np.pi**2 * r.t)[-1] * np.sin(np.pi * r.x)
    assert np.abs(r.fields["u"][-1] - exact).max() < 1e-4


# ---------- schema rules ----------


def test_schema_rejects_bad_pdes():
    with pytest.raises(ValidationError, match="periodic on both sides"):
        heat(PER, D0)
    with pytest.raises(ValidationError, match="one equation per field"):
        pde([{"name": "u", "initial": "0", "left": D0, "right": D0}], [{"field": "w", "rhs": "0"}])
    with pytest.raises(ValidationError, match="x_max"):
        heat(x=(1.0, 0.0))
    with pytest.raises(ValidationError, match="clash"):
        pde([{"name": "u", "initial": "0", "left": D0, "right": D0}], [{"field": "u", "rhs": "u_xx"}], {"u_x": 1.0})
    with pytest.raises(ValidationError, match="needs at_x"):
        heat(targets=[{"quantity": "q", "expected_value": 1, "expression": "u", "metric": "max"}])
    with pytest.raises(ValidationError, match="leave state_variables"):
        ModelSpec.model_validate({**heat().model_dump(), "state_variables": [{"name": "y", "initial_value": 0}]})


def test_unsafe_pde_expression_rejected():
    s = pde([{"name": "u", "initial": "__import__('os')", "left": D0, "right": D0}], [{"field": "u", "rhs": "u_xx"}])
    with pytest.raises(ParseError):
        simulate(s)


def test_unknown_symbol_in_rhs():
    s = pde([{"name": "u", "initial": "0", "left": D0, "right": D0}], [{"field": "u", "rhs": "u_xxx"}])
    with pytest.raises(ParseError, match="unknown symbol 'u_xxx'"):
        simulate(s)


def test_blowup_reported():
    s = pde([{"name": "u", "initial": "1", "left": N0, "right": N0}], [{"field": "u", "rhs": "u**2"}], t_end=5)
    with pytest.raises(SimulationError):
        simulate(s)


# ---------- checks and curves at probes ----------


def test_check_at_probe():
    target = {"quantity": "mid", "expected_value": float(np.exp(-np.pi**2 * 0.2)), "expression": "u", "metric": "value_at", "at_time": 0.2, "at_x": 0.5, "tolerance": 0.002}
    s = heat(targets=[target])
    v = validate(s, simulate(s))[0]
    assert v.checkable and v.passed, v


def test_check_uses_derivative():
    # Heat flux at the left end: u_x(0, t) = pi * exp(-pi^2 t); compare at t = 0.1.
    target = {"quantity": "flux", "expected_value": float(np.pi * np.exp(-np.pi**2 * 0.1)), "expression": "u_x", "metric": "value_at", "at_time": 0.1, "at_x": 0.0, "tolerance": 0.01}
    s = heat(targets=[target])
    assert validate(s, simulate(s))[0].passed


def test_profile_and_probe_curves():
    ts = np.linspace(0, 0.5, 11)
    xs = np.linspace(0, 1, 11)
    curves = [
        {"label": "probe", "expression": "u", "at_x": 0.5, "points": [[t, float(np.exp(-np.pi**2 * t))] for t in ts], "kind": "formula", "source": "exact"},
        {"label": "profile", "expression": "u", "at_time": 0.25, "points": [[x, float(np.exp(-np.pi**2 * 0.25) * np.sin(np.pi * x))] for x in xs], "kind": "formula", "source": "exact"},
    ]
    s = heat(curves=curves)
    c1, c2 = compare_curves(s, simulate(s))
    assert c1.axis == "t" and c1.verdict == "close"
    assert c2.axis == "x" and c2.verdict == "close" and len(c2.sim_axis) == 101


def test_pde_curve_needs_one_location():
    with pytest.raises(ValidationError, match="exactly one of at_x"):
        heat(curves=[{"label": "c", "expression": "u", "points": [[0, 0], [1, 0]], "kind": "formula", "source": "s"}])


def test_ode_rejects_pde_locations():
    with pytest.raises(ValidationError, match="only for PDE"):
        ModelSpec.model_validate(
            {
                "title": "ode",
                "state_variables": [{"name": "x", "initial_value": 1}],
                "equations": [{"state": "x", "rhs": "-x"}],
                "time_span": {"t_end": 1},
                "validation_targets": [{"quantity": "q", "expected_value": 1, "expression": "x", "metric": "max", "at_x": 0.5}],
                "confidence": {"level": "high"},
            }
        )


# ---------- API ----------


def test_simulate_endpoint_returns_grid_and_fields():
    client = TestClient(app)
    body = client.post("/simulate", json={"spec": EXAMPLES["wave_string"].model_dump(), "params": {"c": 2.0}}).json()
    n = EXAMPLES["wave_string"].pde.n_grid
    assert len(body["x"]) == n and set(body["fields"]) == {"u", "v"}
    assert len(body["fields"]["u"]) == len(body["t"]) and len(body["fields"]["u"][0]) == n
    assert body["states"] == {}
    assert body["analysis"]["autonomous"] is False and "ODE models" in body["analysis"]["note"]
    # c = 2 -> the pulse arrives at x = 0.8 at t = 0.25, so the t = 0.5 check must fail.
    assert body["validations"][0]["passed"] is False
    assert body["validations"][0]["computed"] == pytest.approx(0.25, abs=0.01)


def test_response_size_is_capped():
    s = heat(n=401, t_end=1.0)
    s = s.model_copy(update={"time_span": s.time_span.model_copy(update={"n_points": 5000})})
    r = simulate(s)
    assert r.fields["u"].size <= 60_000 + 401
