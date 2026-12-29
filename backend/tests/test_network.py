"""Networks: parser safety, vectorised sums against plain loops, solver against exact results."""

import math

import numpy as np
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from pydantic import ValidationError
from scipy.interpolate import CubicSpline

from app.main import app
from app.network_parser import Names, expand, parse_indexed
from app.network_solver import _rhs, _setup, build_coupling, compile_network, jac_pattern
from app.parser import ParseError
from app.schemas import CouplingSpec, ModelSpec
from app.solver import simulate
from app.validation import validate

CONF = {"level": "high", "note": "test"}


def P(name, v, lo=-100, hi=100):
    return {"name": name, "default": v, "min": lo, "max": hi}


def net(size=6, eq="omega[i] + K*sum(j, A[i,j]*sin(theta[j] - theta[i]))", coupling=None, params=(), **g):
    network = {
        "size": size,
        "fields": [{"name": "theta", "initial": {"dist": {"type": "uniform", "a": "0", "b": "2*pi", "seed": 3}}}],
        "node_parameters": [{"name": "omega", "value": {"dist": {"type": "normal", "a": "0", "b": "1", "seed": 1}}}],
        "couplings": [coupling or {"topology": "all_to_all", "normalize": "size"}],
        "equations": [{"state": "theta", "rhs": eq}],
        "observables": [{"name": "r", "expression": "sqrt(mean(i, cos(theta[i]))^2 + mean(i, sin(theta[i]))^2)"}],
        **g,
    }
    return {"title": "t", "kind": "network", "network": network, "parameters": [P("K", 1.5), *params],
            "time_span": {"t_start": 0, "t_end": 10, "n_points": 201}, "confidence": CONF}


def kuramoto(N=500, K=2.0, gamma=0.5, t_end=60):
    s = net(N, "omega[i] + K/N*sum(j, sin(theta[j] - theta[i]))", params=[P("gamma", gamma)])
    s["network"]["node_parameters"][0]["value"] = {"dist": {"type": "lorentzian", "a": "0", "b": "gamma"}}
    s["network"]["couplings"] = []
    s["parameters"][0]["default"] = K
    s["time_span"] = {"t_start": 0, "t_end": t_end, "n_points": 601}
    return s


def chain(N=16, mode=3, alpha=0.0, t_end=100, boundary="fixed"):
    force = "k*(x[i+1] - 2*x[i] + x[i-1]) + alpha*((x[i+1] - x[i])^2 - (x[i] - x[i-1])^2)"
    bond = "0.5*k*{d}^2 + alpha/3*{d}^3"
    s = net(N)
    s["parameters"] = [P("k", 1.0), P("m", 1.0, 0.1), P("alpha", alpha)]
    s["network"].update(
        boundary=boundary, node_parameters=[], couplings=[],
        fields=[{"name": "x", "initial": {"expr": f"sin(pi*{mode}*i/(N+1))"}}, {"name": "v", "initial": {"expr": "0"}}],
        equations=[{"state": "x", "rhs": "v[i]"}, {"state": "v", "rhs": f"({force})/m"}],
        observables=[
            {"name": "x1", "expression": "x[1]"},
            # Bonds i = 1..N reach the right wall; the bond to the left wall is added by hand.
            {"name": "E", "expression": f"sum(i, 0.5*m*v[i]^2 + {bond.format(d='(x[i+1] - x[i])')}) + {bond.format(d='x[1]')}"},
        ],
    )
    s["time_span"] = {"t_start": 0, "t_end": t_end, "n_points": 2001}
    return s


TOPOLOGIES = [
    {"topology": "all_to_all"},
    {"topology": "all_to_all", "normalize": "degree"},
    {"topology": "ring", "neighbors": 2, "normalize": "degree"},
    {"topology": "chain", "neighbors": 1},
    {"topology": "lattice2d", "rows": 3, "cols": 4, "periodic": True},
    {"topology": "lattice2d", "rows": 3, "cols": 4, "normalize": "degree"},
    {"topology": "edges", "edges": [[1, 2, 0.5], [3, 1, -2.0], [12, 5, 1.0]], "directed": True},
    {"topology": "edges", "edges": [[1, 2, 0.5], [3, 1, -2.0]], "normalize": "size"},
    {"topology": "matrix", "matrix": np.random.default_rng(0).normal(size=(12, 12)).round(2).tolist()},
]
BODIES = [  # (text, plain Python, separable)
    ("A[i,j]*sin(theta[j] - theta[i] - 0.3)", lambda a, b: math.sin(b - a - 0.3), True),
    ("A[i,j]*(theta[j] - theta[i])", lambda a, b: b - a, True),
    ("-A[i,j]*theta[i]*cos(2*theta[j])/(1 + theta[j]^2)", lambda a, b: -a * math.cos(2 * b) / (1 + b * b), True),
    ("A[i,j]", lambda a, b: 1.0, True),
    ("A[i,j]*tanh(theta[j] - theta[i])", lambda a, b: math.tanh(b - a), False),
    ("A[i,j]*(theta[j] - theta[i])^3", lambda a, b: (b - a) ** 3, False),
]


def dense(c, n):
    k = build_coupling(CouplingSpec(**c), n)
    return k.matrix.toarray() if k.matrix is not None else k.weight * (1 - np.eye(n))


@pytest.mark.parametrize("c", TOPOLOGIES, ids=lambda c: c["topology"])
@pytest.mark.parametrize("text,fn,separable", BODIES)
def test_vectorised_sum_equals_plain_loops(c, text, fn, separable):
    spec = ModelSpec(**net(12, f"omega[i] + K*sum(j, {text})", c))
    model, p = compile_network(spec), {"K": 1.5}
    fixed, y = _setup(spec, p)
    A = dense(c, 12)
    want = [fixed["omega"][i, 0] + 1.5 * sum(A[i, j] * fn(y[i], y[j]) for j in range(12)) for i in range(12)]
    np.testing.assert_allclose(_rhs(model, spec, p, fixed)(0.0, y), want, rtol=1e-12, atol=1e-12)
    assert model.plan[0].startswith("separated") == separable


def test_topologies_by_hand():
    np.testing.assert_array_equal(dense({"topology": "ring"}, 4), [[0, 1, 0, 1], [1, 0, 1, 0], [0, 1, 0, 1], [1, 0, 1, 0]])
    np.testing.assert_array_equal(dense({"topology": "chain"}, 3), [[0, 1, 0], [1, 0, 1], [0, 1, 0]])
    lat = dense({"topology": "lattice2d", "rows": 2, "cols": 3}, 6)
    assert [int(v) for v in lat.sum(1)] == [2, 3, 2, 2, 3, 2] and lat[0, 1] == lat[0, 3] == 1 and lat[2, 3] == 0
    # A[i,j] is the effect of j on i: edge [1, 2] must drive node 1, not node 2.
    e = dense({"topology": "edges", "edges": [[1, 2, 5.0]], "directed": True}, 2)
    np.testing.assert_array_equal(e, [[0, 5], [0, 0]])
    e = dense({"topology": "edges", "edges": [[1, 2, 5.0], [3, 2, 1.0]]}, 3)  # undirected: both ways
    np.testing.assert_array_equal(e, [[0, 5, 0], [5, 0, 1], [0, 1, 0]])
    torus = dense({"topology": "lattice2d", "rows": 3, "cols": 4, "periodic": True}, 12)
    assert set(np.flatnonzero(torus[0])) == {1, 3, 4, 8} and (torus.sum(1) == 4).all() and (torus == torus.T).all()


@pytest.mark.parametrize("boundary", ["periodic", "fixed", "free"])
def test_scalar_expansion_matches_solver(boundary):
    eq = "omega[i] + K*sum(j, A[i,j]*sin(theta[j] - theta[i])) + 0.1*(theta[i+1] - 2*theta[i] + theta[i-1]) + mean(j, cos(theta[j]))"
    spec = ModelSpec(**net(5, eq, {"topology": "ring"}, boundary=boundary))
    model, p = compile_network(spec), {"K": 1.5}
    fixed, y = _setup(spec, p)

    def symbol(name, k):
        return sp.Symbol(name if k is None else f"{name}_{k + 1}")

    values = {symbol("K", None): 1.5, **{symbol("theta", k): y[k] for k in range(5)},
              **{symbol("omega", k): fixed["omega"][k, 0] for k in range(5)}}
    got = [float(expand(model.equations[0], {"i": k}, symbol, 5, model.couplings, boundary, frozenset({"theta"})).subs(values))
           for k in range(5)]
    np.testing.assert_allclose(_rhs(model, spec, p, fixed)(0.0, y), got, rtol=1e-12)


@pytest.mark.parametrize("bad", [
    "__import__('os').system('x')", "().__class__", "theta.__class__", "theta[i].real", "[theta[i] for i in (1,)]",
    "(lambda: 1)()", "eval('1')", "sum(j, open(j))", "theta['a']", "theta[0:2]", "theta[i][i]", "theta[theta[i]]",
    "theta[i+K]", "theta[i+9]", "theta[7]", "theta[0]", "theta[True]", "theta", "A", "A[i,j]", "sum(j, A[j,i])",
    "sum(j, A[i,j] + theta[j])", "sum(j, A[i,j]*A[i,j])", "sum(i, theta[i])", "sum(K, 1)", "sum(j, sum(k, theta[k]))",
    "sum(j, theta[j], theta[j])", "sum(j=1)", "sum(*theta)", "theta[j]", "K[i]", "K if K else 1", "K < 1", "f'{K}'",
    "9 if 1 else 2", "K := 3", "sum(j, B[i,j])", "(" * 300 + "K" + ")" * 300, "+".join(["K"] * 500), "K\x00",
])
def test_rejected(bad):
    names = Names(frozenset({"K", "t"}), frozenset({"theta"}), frozenset({"A"}), 6)
    with pytest.raises(ParseError):
        parse_indexed(bad, names, "i")


def test_huge_powers_do_not_hang():
    names = Names(frozenset({"K"}))
    parse_indexed("9**9**9**9", names, None)  # kept as floats: becomes inf when evaluated, no big integers


@pytest.mark.parametrize("change,msg", [
    ({"couplings": [{"topology": "ring", "neighbors": 3}]}, "at most 2 neighbours"),
    ({"couplings": [{"topology": "matrix", "matrix": [[0, 1], [1, 0]]}]}, "6 x 6"),
    ({"couplings": [{"topology": "matrix"}]}, "required"),
    ({"couplings": [{"topology": "ring", "matrix": [[0]]}]}, "not used"),
    ({"couplings": [{"topology": "lattice2d", "rows": 2, "cols": 2}]}, "rows x cols"),
    ({"couplings": [{"topology": "edges", "edges": [[1, 7, 1]]}]}, "outside nodes"),
    ({"couplings": [{"topology": "edges", "edges": [[1.5, 2, 1]]}]}, "whole numbers"),
    ({"couplings": [{"topology": "edges", "edges": [[1, 2]]}]}, "whole numbers"),
    ({"couplings": [{"topology": "edges", "edges": [[1, 2, 1], [2, 1, 1]]}]}, "listed twice"),
    ({"node_parameters": [{"name": "omega", "value": {"values": [1, 2]}}]}, "2 values"),
    ({"node_parameters": [{"name": "omega", "value": {}}]}, "exactly one"),
    ({"node_parameters": [{"name": "K", "value": {"expr": "i"}}]}, "used twice"),
    ({"equations": []}, "exactly one equation per field"),
    ({"observables": [{"name": "r", "expression": "theta[i]"}]}, "index must be one of"),
    ({"size": 1001}, "less than or equal to 1000"),
])
def test_schema_rules(change, msg):
    with pytest.raises(ValidationError, match=msg):
        ModelSpec(**net(**change))


def test_inseparable_all_to_all_is_capped():
    with pytest.raises(ValidationError, match="cannot be split"):
        ModelSpec(**net(500, "sum(j, tanh(theta[j] - theta[i]))"))


@pytest.mark.parametrize("K", [1.5, 2.0, 4.0])
def test_kuramoto_order_parameter(K):
    """Lorentzian frequencies: r = sqrt(1 - Kc/K) with Kc = 2 gamma (Kuramoto 1975)."""
    spec = ModelSpec(**kuramoto(K=K))
    res = simulate(spec)
    r = res.states["r"][300:].mean()
    assert r == pytest.approx(math.sqrt(1 - 1.0 / K), abs=0.01)


def test_kuramoto_below_threshold_is_incoherent():
    assert simulate(ModelSpec(**kuramoto(K=0.5))).states["r"][300:].mean() < 0.1


@pytest.mark.parametrize("mode", [1, 3, 16])
def test_spring_chain_normal_mode(mode):
    """Fixed ends: x_i(t) = sin(pi q i/(N+1)) cos(w t), w = 2 sqrt(k/m) sin(pi q / (2(N+1)))."""
    res = simulate(ModelSpec(**chain(16, mode)))
    w = 2 * math.sin(math.pi * mode / 34)
    np.testing.assert_allclose(res.states["x1"], math.sin(math.pi * mode / 17) * np.cos(w * res.t), atol=1e-6)


def test_fput_energy():
    E = simulate(ModelSpec(**chain(32, 1, alpha=0.25, t_end=500))).states["E"]
    assert np.ptp(E) / E[0] < 1e-6


def test_stiff_chain_uses_sparse_bdf():
    s = chain(100, 1)
    s["network"].update(
        fields=[{"name": "x", "initial": {"expr": "sin(pi*i/(N+1))"}}],
        equations=[{"state": "x", "rhs": "k*(x[i+1] - 2*x[i] + x[i-1])"}],
        observables=[{"name": "x1", "expression": "x[1]"}])
    s["parameters"][0].update(default=1e4, max=1e5)
    s["time_span"] = {"t_start": 0, "t_end": 0.1, "n_points": 101}
    s["solver_hints"] = {"stiff": True}
    spec = ModelSpec(**s)
    assert jac_pattern(compile_network(spec), spec).nnz == 3 * 100 - 2
    res = simulate(spec)
    lam = 4e4 * math.sin(math.pi / 202) ** 2
    assert "BDF" in res.message
    np.testing.assert_allclose(res.states["x1"], math.sin(math.pi / 101) * np.exp(-lam * res.t), rtol=1e-5)


def test_repeatable_and_slider_moves_the_frequencies():
    spec = ModelSpec(**kuramoto(50, t_end=5))
    a, b, c = simulate(spec), simulate(spec), simulate(spec, params={"gamma": 1.0})
    np.testing.assert_array_equal(a.states["r"], b.states["r"])
    assert not np.allclose(a.states["r"], c.states["r"])


def test_check_and_endpoint():
    s = kuramoto(200)
    s["validation_targets"] = [{"quantity": "order parameter", "expression": "r", "metric": "time_average",
                                "t_window": [30, 60], "expected_value": math.sqrt(0.5), "tolerance": 0.02}]
    spec = ModelSpec(**s)
    assert validate(spec, simulate(spec))[0].passed
    reply = TestClient(app).post("/simulate", json={"spec": s})
    assert reply.status_code == 200, reply.text
    assert reply.json()["validations"][0]["passed"] and list(reply.json()["states"]) == ["r"]


# ---- integration (v3.9): output, units, Ask, sweeps, extraction path, demos ----------------


def test_endpoint_returns_nodes():
    s = kuramoto(20, t_end=5)
    d = TestClient(app).post("/simulate", json={"spec": s}).json()
    g = d["network"]
    assert g["size"] == 20 and len(g["fields"]["theta"]) == len(g["t"]) == 601
    assert len(g["fields"]["theta"][0]) == len(g["node_parameters"]["omega"]) == 20
    th = np.array(g["fields"]["theta"][-1])  # the sent node values reproduce the observable
    assert abs(np.exp(1j * th).mean()) == pytest.approx(d["states"]["r"][-1], abs=1e-4)
    assert d["units"]["status"] != "warnings"


def test_node_output_is_capped():
    d = TestClient(app).post("/simulate", json={"spec": kuramoto(1000, t_end=1)}).json()
    assert len(d["network"]["t"]) == 40 and len(d["t"]) == 601


def test_unit_check_finds_mistakes():
    from app.main import EXAMPLES
    from app.units import check_units

    def issues(name, edit):
        d = EXAMPLES[name].model_dump()
        edit(d)
        return [(i.severity, i.where) for i in check_units(ModelSpec(**d)).issues]

    def rhs(k, text):
        return lambda d: d["network"]["equations"][k].update(rhs=text)

    assert issues("spring_chain", lambda d: None) == []
    # Hooke's law without the mass: N instead of m/s^2, inside and outside a sum.
    assert ("mismatch", "dv[i]/dt") in issues("spring_chain", rhs(1, "k*(x[i+1] - 2*x[i] + x[i-1])"))
    assert ("mismatch", "dv[i]/dt") in issues("spring_chain", rhs(1, "sum(j, k*(x[j] - x[i]))"))
    assert ("mismatch", "dv[i]/dt") in issues("spring_chain", rhs(1, "k/m*(x[i+1] + v[i])"))
    # Coupling per hour, everything else per second.
    assert ("conversion", "dtheta[i]/dt") in issues("kuramoto", lambda d: d["parameters"][0].update(units="1/hour"))


def test_measured_sweep_and_bifurcation_on_an_observable():
    client = TestClient(app)
    base = {"spec": kuramoto(50, t_end=20), "parameter": "K", "low": 0.2, "high": 4, "n": 4}
    r = client.post("/sweep", json={**base, "mode": "measure", "measure": {"metric": "time_average", "expression": "r", "t_window": [10, 20]}})
    assert r.status_code == 200 and "gap" not in r.text
    assert client.post("/sweep", json={**base, "mode": "bifurcation", "variable": "r"}).status_code == 200
    assert client.post("/sweep", json={**base, "mode": "bifurcation", "variable": "theta"}).status_code == 422


def test_ask_summary_and_extraction_path():
    from app.ask import _summarise
    from app.extractor import check_spec_json

    spec = ModelSpec(**kuramoto(20, t_end=5))
    d = _summarise(spec, {}, {}, None)
    assert "20 coupled units" in d["model_kind"] and "theta[i]" in d["equations_per_node"] and "r" in d["states"]
    _, warnings = check_spec_json(kuramoto(20, t_end=5))
    assert not any("failed" in w for w in warnings)
    bad = kuramoto(20)
    bad["network"]["equations"][0]["rhs"] = "omega[i] + K*sin(theta)"
    with pytest.raises(ValueError, match="one value per node"):  # the message Claude gets for its repair try
        check_spec_json(bad)


def test_other_kinds_reject_a_network_block():
    s = net()
    s["kind"] = "ode"
    with pytest.raises(ValidationError, match="only for kind 'network'"):
        ModelSpec(**s)


def test_fput_recurrence_time_is_a_time_step_effect():
    """The demo's failing check: 157 periods is reported; the converged value is 146.5. The leapfrog
    scheme with the report's step (dt^2 = 1/8) and 31 moving masses lands on 157."""
    n, al, dt = 31, 0.25, math.sqrt(1 / 8)
    shape = np.sin(np.pi * np.arange(1, n + 1) / (n + 1))
    w = 2 * math.sin(math.pi / 64)
    period, x = 2 * math.pi / w, shape.copy()

    def force(x):
        d = np.diff(np.concatenate(([0.0], x, [0.0])))
        return np.diff(d + al * d * d)

    v, e = dt / 2 * force(x), []
    for _ in range(int(11000 / dt)):
        x = x + dt * v
        v1 = v + dt * force(x)
        e.append(((v + v1) / 2 @ shape) ** 2 + w * w * (x @ shape) ** 2)
        v = v1
    e = np.array(e)
    t = dt * np.arange(1, e.size + 1)
    late = t > 5000
    assert t[late][e[late].argmax()] / period == pytest.approx(157, abs=0.5)

    from app.main import EXAMPLES

    spec = EXAMPLES["fput"]
    check = validate(spec, simulate(spec))[1]
    assert not check.passed and check.computed / period == pytest.approx(146.5, abs=0.5)


# ---- per-node frames (v3.9b) ----------------------------------------------------------------


def test_node_window_gives_detail_without_touching_the_checks():
    from app.main import EXAMPLES

    client, spec = TestClient(app), EXAMPLES["fput"].model_dump()
    whole = client.post("/simulate", json={"spec": spec, "t_end": 6000}).json()
    part = client.post("/simulate", json={"spec": spec, "t_end": 6000, "node_window": [1000, 1500]}).json()
    assert part["t"] == whole["t"] and part["states"] == whole["states"] and part["validations"] == whole["validations"]
    g = part["network"]
    assert g["t"][0] == 1000 and g["t"][-1] == 1500 and len(g["fields"]["x"]) == len(g["t"]) == 645
    # Two views of one run agree where they overlap.
    k = next(i for i, t in enumerate(whole["network"]["t"]) if 1000 < t < 1500)
    x = CubicSpline(g["t"], g["fields"]["x"])(whole["network"]["t"][k])
    np.testing.assert_allclose(x, whole["network"]["fields"]["x"][k], atol=1e-4)
    assert whole["network"]["frames_per_cycle"] < 5 < g["frames_per_cycle"]  # 5 is where the UI warns


def test_coarse_frames_are_reported():
    from app.main import EXAMPLES
    from app.network_solver import simulate_network

    assert simulate_network(EXAMPLES["fput"]).frames_per_cycle < 5
    assert simulate_network(EXAMPLES["spring_chain"]).frames_per_cycle > 20
    # x_1 has 100/11.48 = 8.7 periods in the run: the count itself is right.
    r = simulate_network(EXAMPLES["spring_chain"])
    assert r.t_nodes.size / r.frames_per_cycle == pytest.approx(100 / 11.48, abs=0.6)
    still = chain(8, 1)
    still["network"]["fields"][0]["initial"] = {"expr": "0"}
    assert simulate_network(ModelSpec(**still)).frames_per_cycle is None


@pytest.mark.parametrize("window", [[-1, 5], [5, 5], [6, 5], [5, 1000]])
def test_bad_node_window(window):
    r = TestClient(app).post("/simulate", json={"spec": kuramoto(20, t_end=10), "node_window": window})
    assert r.status_code == 422 and "node_window" in r.text


def test_sent_phases_give_the_same_order_parameter():
    from app.main import EXAMPLES

    d = TestClient(app).post("/simulate", json={"spec": EXAMPLES["kuramoto"].model_dump()}).json()
    th = np.array(d["network"]["fields"]["theta"])
    assert th.min() >= 0 and th.max() <= 2 * np.pi + 1e-5  # one turn, although the fastest node makes hundreds
    r = np.abs(np.exp(1j * th).mean(axis=1))
    np.testing.assert_allclose(r, np.interp(d["network"]["t"], d["t"], d["states"]["r"]), atol=1e-5)
