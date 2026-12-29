import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.parser import ParseError, make_symbols, parse_equation
from app.schemas import ModelSpec
from app.solver import SimulationError, simulate

client = TestClient(app)


def sho_spec(**overrides) -> dict:
    """Undamped harmonic oscillator: x'' = -k x, x(0)=1, v(0)=0 -> x = cos(sqrt(k) t)."""
    spec = {
        "title": "Simple harmonic oscillator",
        "state_variables": [
            {"name": "x", "initial_value": 1.0},
            {"name": "v", "initial_value": 0.0},
        ],
        "parameters": [{"name": "k", "default": 4.0, "min": 0.1, "max": 10.0}],
        "equations": [{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-k*x"}],
        "time_span": {"t_start": 0, "t_end": 10, "n_points": 500},
        "confidence": {"level": "high"},
    }
    spec.update(overrides)
    return spec


# ---------- solver correctness ----------


def test_sho_matches_analytic():
    spec = ModelSpec.model_validate(sho_spec())
    res = simulate(spec)
    expected = np.cos(2.0 * res.t)
    assert np.max(np.abs(res.states["x"] - expected)) < 1e-6


def test_param_override_changes_result():
    spec = ModelSpec.model_validate(sho_spec())
    res = simulate(spec, params={"k": 1.0})
    assert np.max(np.abs(res.states["x"] - np.cos(res.t))) < 1e-6


def test_unknown_override_rejected():
    spec = ModelSpec.model_validate(sho_spec())
    with pytest.raises(SimulationError):
        simulate(spec, params={"nope": 1.0})


def test_blowup_reported():
    # x' = x^2 with x(0)=1 blows up at t=1.
    spec = ModelSpec.model_validate(
        sho_spec(
            state_variables=[{"name": "x", "initial_value": 1.0}],
            parameters=[],
            equations=[{"state": "x", "rhs": "x^2"}],
            time_span={"t_start": 0, "t_end": 2, "n_points": 50},
        )
    )
    with pytest.raises(SimulationError):
        simulate(spec)


# ---------- parser safety ----------


SYMS = make_symbols(["t", "x", "k"])


@pytest.mark.parametrize(
    "bad",
    [
        "__import__('os').system('echo pwned')",
        "x.__class__",
        "().__class__.__bases__[0]",
        "eval('1+1')",
        "(lambda: 1)()",
        "[x for x in range(3)]",
        "'hello'",
        "x if k else 1",
        "x > 1",
        "sin(x, k)",
        "sin(x=1)",
    ],
)
def test_parser_rejects_unsafe_or_invalid(bad):
    with pytest.raises(ParseError):
        parse_equation(bad, SYMS)


def test_parser_rejects_unknown_symbol():
    with pytest.raises(ParseError, match="unknown symbol 'm'"):
        parse_equation("-k*x/m", SYMS)


def test_parser_accepts_caret_and_functions():
    expr = parse_equation("-k*x^2 + sin(t) + exp(-x) + pi", SYMS)
    assert expr.free_symbols == {SYMS["k"], SYMS["x"], SYMS["t"]}


def test_huge_power_does_not_hang():
    parse_equation("9**9**9", SYMS)  # must return quickly, not compute an exact integer


# ---------- schema validation ----------


def test_missing_equation_rejected():
    with pytest.raises(ValidationError, match="no equation for states"):
        ModelSpec.model_validate(sho_spec(equations=[{"state": "x", "rhs": "v"}]))


def test_equation_for_undeclared_state_rejected():
    eqs = [{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-k*x"}, {"state": "z", "rhs": "1"}]
    with pytest.raises(ValidationError, match="undeclared states"):
        ModelSpec.model_validate(sho_spec(equations=eqs))


def test_default_outside_range_rejected():
    with pytest.raises(ValidationError, match="min <= default <= max"):
        ModelSpec.model_validate(
            sho_spec(parameters=[{"name": "k", "default": 50, "min": 0, "max": 10}])
        )


def test_reserved_name_rejected():
    with pytest.raises(ValidationError, match="reserved"):
        ModelSpec.model_validate(
            sho_spec(parameters=[{"name": "pi", "default": 1, "min": 0, "max": 2}])
        )


def test_not_extractable_spec_is_valid_but_not_simulatable():
    spec = ModelSpec.model_validate(
        {
            "title": "Some PDE paper",
            "extractable": False,
            "not_extractable_reason": "Core model is a PDE, not an ODE system",
            "confidence": {"level": "high"},
        }
    )
    with pytest.raises(SimulationError, match="not simulatable"):
        simulate(spec)


# ---------- API ----------


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_simulate_default_pendulum():
    r = client.post("/simulate", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert set(body["states"]) == {"theta", "omega"}
    assert len(body["t"]) == 4000


def test_simulate_with_overrides():
    r = client.post("/simulate", json={"params": {"A": 0.0}, "initial": {"theta": 0.1}, "t_end": 50})
    assert r.status_code == 200
    body = r.json()
    assert body["params_used"]["A"] == 0.0
    assert body["t"][-1] == pytest.approx(50.0)
    # No drive + damping -> oscillation decays toward zero.
    assert abs(body["states"]["theta"][-1]) < 1e-3


def test_simulate_bad_equation_returns_422():
    spec = sho_spec(equations=[{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "-k*x*m"}])
    r = client.post("/simulate", json={"spec": spec})
    assert r.status_code == 422
    assert "unknown symbol 'm'" in r.json()["detail"]


def test_seir_names_E_and_I_allowed():
    # E and I are SymPy's Euler number / imaginary unit, but valid model names here.
    spec = ModelSpec.model_validate(
        {
            "title": "SEIR",
            "state_variables": [
                {"name": "S", "initial_value": 0.99},
                {"name": "E", "initial_value": 0.0},
                {"name": "I", "initial_value": 0.01},
                {"name": "R", "initial_value": 0.0},
            ],
            "parameters": [
                {"name": "beta", "default": 0.5, "min": 0, "max": 2},
                {"name": "sigma", "default": 0.2, "min": 0, "max": 1},
                {"name": "gamma", "default": 0.1, "min": 0, "max": 1},
            ],
            "equations": [
                {"state": "S", "rhs": "-beta*S*I"},
                {"state": "E", "rhs": "beta*S*I - sigma*E"},
                {"state": "I", "rhs": "sigma*E - gamma*I"},
                {"state": "R", "rhs": "gamma*I"},
            ],
            "time_span": {"t_start": 0, "t_end": 200, "n_points": 400},
            "confidence": {"level": "high"},
        }
    )
    res = simulate(spec)
    total = res.states["S"] + res.states["E"] + res.states["I"] + res.states["R"]
    assert np.allclose(total, 1.0, atol=1e-6)  # population conserved
    assert res.states["I"].max() > 0.05  # an epidemic actually happened


def test_solver_timeout(monkeypatch):
    # Van der Pol with mu = 1e5 is extremely stiff; RK45 crawls. With a tiny
    # time budget the solve must stop with a clear message instead of hanging.
    import app.solver as solver_mod

    monkeypatch.setattr(solver_mod, "SOLVE_TIMEOUT_S", 0.3)
    spec = ModelSpec.model_validate(
        {
            "title": "stiff van der Pol",
            "state_variables": [{"name": "x", "initial_value": 2.0}, {"name": "v", "initial_value": 0.0}],
            "parameters": [{"name": "mu", "default": 1e5, "min": 1, "max": 1e6}],
            "equations": [{"state": "x", "rhs": "v"}, {"state": "v", "rhs": "mu*(1 - x**2)*v - x"}],
            "time_span": {"t_start": 0, "t_end": 3000, "n_points": 200},
            "confidence": {"level": "high"},
        }
    )
    import time

    start = time.monotonic()
    with pytest.raises(SimulationError, match="stopped after .*stiff"):
        simulate(spec)
    assert time.monotonic() - start < 3


def test_examples_endpoint():
    items = client.get("/examples").json()
    ids = {i["id"] for i in items}
    assert {"pendulum", "lorenz1963", "sir_prodanov", "kermack1927", "heat_equation", "wave_string", "van_der_pol", "fisher_kpp", "logistic_map", "henon_map", "pendulum_hamiltonian", "henon_heiles", "bouncing_ball", "integrate_and_fire", "hutchinson", "mackey_glass", "langevin_ou", "brownian_trap", "quantum_oscillator", "hydrogen", "cantilever", "euler_buckling", "kuramoto", "spring_chain", "fput"} <= ids
    assert client.get("/examples/lorenz1963").json()["title"].startswith("Deterministic")
    assert client.get("/examples/nope").status_code == 404


def test_all_examples_validate_as_documented():
    from app.main import EXAMPLES
    from app.validation import validate

    expected = {
        "lorenz1963": [True, True, True],
        "sir_prodanov": [True],
        "kermack1927": [True, False],
        "heat_equation": [True],
        "wave_string": [True, True],
        "van_der_pol": [True, True],
        "fisher_kpp": [True],
        "logistic_map": [True, True, True],
        "henon_map": [True, True],
        "pendulum_hamiltonian": [True, True],
        "henon_heiles": [True],
        "bouncing_ball": [True, True],
        "integrate_and_fire": [True, True],
        "hutchinson": [True],
        "mackey_glass": [True],
        "langevin_ou": [True, True],
        "brownian_trap": [True, True],
        "quantum_oscillator": [True, True],
        "hydrogen": [True, True],
        "cantilever": [True, True],
        "euler_buckling": [True, True],
        "kuramoto": [True],
        "spring_chain": [True, True],
        "fput": [True, False],  # the 1955 recurrence time carries a time-step error, see test_network
    }
    for name, spec in EXAMPLES.items():
        if not spec.extractable:
            continue
        results = validate(spec, simulate(spec))
        assert [r.passed for r in results] == expected.get(name, []), (name, results)
