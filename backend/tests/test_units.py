"""Dimensional and unit-consistency check: parsing, rules, inference, planted bugs, demos."""

import copy

import pytest
from fastapi.testclient import TestClient

from app.main import EXAMPLES, app
from app.schemas import ModelSpec
from app.units import check_units, fmt, parse_units, summary

# ---- helpers -----------------------------------------------------------------------------


def ode(states, params, eqs, targets=(), time_units=None, **extra) -> ModelSpec:
    d = {
        "title": "units test",
        "state_variables": [{"name": n, "units": u, "initial_value": 1.0} for n, u in states],
        "parameters": [{"name": n, "units": u, "default": v, "min": 0, "max": 10 * v + 1} for n, u, v in params],
        "equations": [{"state": s, "rhs": r} for s, r in eqs],
        "time_span": {"t_end": 10},
        "time_units": time_units,
        "validation_targets": list(targets),
        "confidence": {"level": "high"},
    }
    d.update(extra)
    return ModelSpec.model_validate(d)


def sev(report, severity):
    return [i for i in report.issues if i.severity == severity]


SIR = dict(
    states=[("S", "individuals"), ("I", "individuals"), ("R", "individuals")],
    params=[("beta", "1/(individual*day)", 3e-4), ("gamma", "1/day", 0.1)],
    eqs=[("S", "-beta*S*I"), ("I", "beta*S*I - gamma*I"), ("R", "gamma*I")],
)


# ---- parsing -----------------------------------------------------------------------------


@pytest.mark.parametrize("text,expect", [
    ("1/day", "1/day"), ("per day", "1/day"), ("cells per mL", "individual/ml"), ("m/s^2", "m/s²"),
    ("m s⁻¹", "m/s"), ("μM", "μM"), ("m/s (scaled)", "m/s"), ("[mV]", "mV"), ("rad/s", "1/s"),
    ("1/time", "1/time"), ("individuals", "individual"), ("dimensionless", "dimensionless"),
    ("per iteration", "dimensionless"), ("spikes/ms", "1/ms"), ("%", "%"),
])
def test_parse_common_unit_strings(text, expect):
    q = parse_units(text).q
    assert q is not None, text
    assert fmt(q) == expect


@pytest.mark.parametrize("text", ["", "a.u.", "scaled", "arbitrary units", "x; import os", "furlongs of joy",
                                  "10**100000 m", "m" * 100])
def test_unparseable_or_unsafe_strings_are_unknown(text):
    assert parse_units(text).q is None


def test_degree_keeps_its_scale():
    q = parse_units("deg").q
    assert q.dimensionless and abs(q.to("dimensionless").magnitude - 0.0174533) < 1e-6


# ---- consistent models -------------------------------------------------------------------


def test_consistent_sir_in_counts_infers_days():
    r = check_units(ode(**SIR))
    assert r.status == "ok" and r.time_units == "day" and r.time_units_inferred
    assert r.checked >= 4 and r.unchecked == 0


def test_declared_time_units_are_used():
    r = check_units(ode(**SIR, time_units="days"))
    assert r.status == "ok" and not r.time_units_inferred


def test_all_dimensionless_model():
    r = check_units(ode([("x", "dimensionless")], [("a", "dimensionless", 1.0)], [("x", "a*x")],
                        time_units="dimensionless"))
    assert r.status == "ok" and r.all_dimensionless


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_every_demo_has_no_mismatch_or_conversion(name):
    r = check_units(EXAMPLES[name])
    assert not sev(r, "mismatch") and not sev(r, "conversion"), [i.message for i in r.issues]
    assert r.status == "ok", name


# ---- planted bugs ------------------------------------------------------------------------


def test_mixed_day_and_hour_rates_need_a_conversion():
    spec = ode([("x", "mol")], [("k1", "1/day", 1.0), ("k2", "1/h", 1.0)], [("x", "-k1*x - k2*x")])
    r = check_units(spec)
    conv = sev(r, "conversion")
    assert r.status == "warnings" and conv and "24" in conv[0].message


def test_sum_of_different_dimensions_is_a_mismatch():
    spec = ode([("y", "m"), ("v", "m/s")], [("g", "m/s^2", 9.81)], [("y", "v"), ("v", "-g + v")],
               time_units="s")
    r = check_units(spec)
    assert any("dv/dt" in i.where for i in sev(r, "mismatch"))


def test_wrong_rhs_units():
    spec = ode([("x", "m")], [("k", "1/s", 1.0)], [("x", "k")], time_units="s")
    r = check_units(spec)
    assert sev(r, "mismatch") and "needs m/s" in sev(r, "mismatch")[0].message


def test_sir_with_fraction_and_counts_mixed():
    # S labelled a fraction while the others are counts: S*I/N then has the wrong units
    spec = ode([("S", "dimensionless"), ("I", "individuals")],
               [("beta", "1/day", 0.3), ("N", "individuals", 1000.0)],
               [("S", "-beta*S*I/N"), ("I", "beta*S*I/N")], time_units="day")
    r = check_units(spec)
    assert any("dI/dt" in i.where for i in sev(r, "mismatch")) or any("dS/dt" in i.where for i in sev(r, "mismatch"))


def test_check_in_ms_against_model_in_s_gets_converted_value():
    spec = ode([("x", "m")], [("k", "1/s", 2.0)], [("x", "-k*x")], time_units="s",
               validation_targets=[{"quantity": "time of min", "expected_value": 500.0, "units": "ms",
                                    "expression": "x", "metric": "time_of_min"}])
    r = check_units(spec)
    c = sev(r, "conversion")
    assert c and "0.5 s" in c[0].message and c[0].suggestion.startswith("Set the expected value to 0.5")


def test_check_with_wrong_dimension():
    spec = ode([("x", "m")], [("k", "1/s", 2.0)], [("x", "-k*x")], time_units="s",
               validation_targets=[{"quantity": "period", "expected_value": 3.0, "units": "m",
                                    "expression": "x", "metric": "period"}])
    assert sev(check_units(spec), "mismatch")


def test_hz_for_angular_frequency_is_noted():
    spec = ode([("x", "m"), ("v", "m/s")], [("w", "1/s", 2.0)], [("x", "v"), ("v", "-w**2*x")], time_units="s",
               validation_targets=[{"quantity": "omega", "expected_value": 2.0, "units": "Hz", "expression": "x",
                                    "metric": "angular_frequency"}])
    assert any("2π" in i.message for i in sev(check_units(spec), "note"))


def test_sin_of_degrees_is_noted():
    spec = ode([("th", "deg"), ("w", "1/s")], [("g", "1/s^2", 1.0)], [("th", "w"), ("w", "-g*sin(th)")],
               time_units="s")
    r = check_units(spec)
    assert any("degrees" in i.message for i in r.issues)


def test_exp_of_dimensional_quantity_is_a_mismatch():
    spec = ode([("x", "m")], [("k", "1/s", 1.0)], [("x", "-k*x*exp(x)")], time_units="s")
    assert any("exp()" in i.message for i in sev(check_units(spec), "mismatch"))


def test_log_of_dimensional_quantity_is_a_note():
    spec = ode([("N", "individuals")], [("r", "1/day", 1.0), ("K", "individuals", 100.0)],
               [("N", "r*N*log(N)")], time_units="day")
    r = check_units(spec)
    assert any("log()" in i.message for i in sev(r, "note"))
    spec2 = ode([("N", "individuals")], [("r", "1/day", 1.0), ("K", "individuals", 100.0)],
                [("N", "r*N*log(K/N)")], time_units="day")
    assert not any("log()" in i.message for i in check_units(spec2).issues)


def test_bare_number_added_to_dimensional_term_is_a_note():
    spec = ode([("v", "m/s")], [("k", "1/s", 1.0)], [("v", "9.81 - k*v")], time_units="s")
    r = check_units(spec)
    assert any("plain number" in i.message for i in sev(r, "note")) and r.status == "ok"


def test_symbolic_power_of_dimensional_base():
    spec = ode([("x", "m")], [("n", "dimensionless", 2.0), ("k", "1/s", 1.0)], [("x", "-k*x**n")], time_units="s")
    assert any("not a fixed number" in i.message for i in sev(check_units(spec), "mismatch"))


def test_sde_noise_units():
    base = EXAMPLES["langevin_ou"].model_dump()
    bad = copy.deepcopy(base)
    bad["parameters"] = [dict(p, units="m/s") if p["name"] == "sigma" else p for p in bad["parameters"]]
    r = check_units(ModelSpec.model_validate(bad))
    assert any("noise" in i.where for i in sev(r, "mismatch"))


def test_delay_must_be_a_time():
    base = EXAMPLES["mackey_glass"].model_dump()
    base["parameters"] = [dict(p, units="individuals") if p["name"] == "tau" else p for p in base["parameters"]]
    r = check_units(ModelSpec.model_validate(base))
    assert any("delay" in i.message for i in sev(r, "mismatch"))
    base2 = EXAMPLES["mackey_glass"].model_dump()
    base2["parameters"] = [dict(p, units="h") if p["name"] == "tau" else p for p in base2["parameters"]]
    assert sev(check_units(ModelSpec.model_validate(base2)), "conversion")


def test_hamiltonian_must_be_energy_like():
    base = EXAMPLES["pendulum_hamiltonian"].model_dump()
    base["hamiltonian"]["H"] = "p_theta**2/2 + w0*(1 - cos(theta))"  # w0 instead of w0**2
    r = check_units(ModelSpec.model_validate(base))
    assert any("Hamiltonian" in i.where for i in sev(r, "mismatch"))


def test_pde_needs_one_over_length_squared():
    base = EXAMPLES["heat_equation"].model_dump()
    base["parameters"] = [dict(p, units="1/time") for p in base["parameters"]]  # k without length^2
    r = check_units(ModelSpec.model_validate(base))
    assert any("∂u/∂t" in i.where for i in sev(r, "mismatch"))


def test_pde_space_units_inferred():
    base = EXAMPLES["fisher_kpp"].model_dump()
    base["pde"]["space_units"] = None
    base["time_units"] = None
    r = check_units(ModelSpec.model_validate(base))
    assert r.time_units_inferred and r.space_units_inferred and r.space_units == "length"


def test_eigenvalue_units_follow_from_the_operator():
    base = EXAMPLES["cantilever"].model_dump()
    base["validation_targets"][0]["units"] = "rad/ms"
    r = check_units(ModelSpec.model_validate(base))
    assert sev(r, "conversion")  # omega in 1/s, paper value in rad/ms
    base["validation_targets"][0]["units"] = "N"
    assert sev(check_units(ModelSpec.model_validate(base)), "mismatch")


def test_threshold_units_against_parameter():
    base = EXAMPLES["mackey_glass"].model_dump()
    base["threshold_checks"][0]["units"] = "h"
    r = check_units(ModelSpec.model_validate(base))
    assert any("threshold" in i.where for i in sev(r, "conversion"))


def test_implausible_inferred_time_is_reported():
    # a state labelled with a symbol name: K parses as kelvin, so the implied time is time·K
    spec = ode([("N", "individuals / K")], [("r", "1/time", 1.0), ("K", "individuals", 10.0)],
               [("N", "r*N*(1 - N/K)")])
    r = check_units(spec)
    assert any(i.where == "time units" and i.severity == "mismatch" for i in r.issues)


def test_unknown_units_are_skipped_not_guessed():
    spec = ode([("x", "a.u.")], [("k", "1/s", 1.0)], [("x", "-k*x")], time_units="s")
    r = check_units(spec)
    assert r.unchecked >= 1 and not sev(r, "mismatch")
    assert any("state x" == i.where for i in sev(r, "note"))


def test_events_reset_units():
    base = EXAMPLES["bouncing_ball"].model_dump()
    base["events"][0]["reset"][0]["value"] = "-e*v*y"
    assert any("reset" in i.where for i in sev(check_units(ModelSpec.model_validate(base)), "mismatch"))


def test_summary_line():
    spec = ode([("x", "mol")], [("k1", "1/day", 1.0), ("k2", "1/h", 1.0)], [("x", "-k1*x - k2*x")])
    assert summary(check_units(spec)) == "unit check: 1 missing unit conversion (see Checks, Units)"
    assert summary(check_units(EXAMPLES["lorenz1963"])) is None


def test_checker_never_raises_and_refusals_are_unchecked():
    spec = ModelSpec.model_validate({"title": "x", "extractable": False, "not_extractable_reason": "2D PDE",
                                     "confidence": {"level": "low"}})
    assert check_units(spec).status == "unchecked"


# ---- API ---------------------------------------------------------------------------------


def test_simulate_returns_units_and_still_runs_with_warnings():
    client = TestClient(app)
    spec = ode([("x", "mol")], [("k1", "1/day", 1.0), ("k2", "1/h", 1.0)], [("x", "-k1*x - k2*x")])
    r = client.post("/simulate", json={"spec": spec.model_dump()})
    assert r.status_code == 200
    body = r.json()
    assert body["success"] and body["units"]["status"] == "warnings"


def test_units_endpoint():
    client = TestClient(app)
    r = client.post("/units", json=EXAMPLES["kermack1927"].model_dump())
    assert r.status_code == 200 and r.json()["time_units"] == "week"


def test_units_demo_fixture_flags_three_conversions():
    spec = ModelSpec.model_validate_json(open("tests/fixtures/units_demo.spec.json").read())
    r = check_units(spec)
    assert len(sev(r, "conversion")) == 3 and r.time_units == "day"


# ---- physical constants written as bare numbers (found on a real extraction) ---------------

LAYERED = "(288 - 0.0065*h)*Heaviside(11000 - h) + 216.5*Heaviside(h - 11000)"


def test_bare_physical_constants_give_one_unnamed_issue():
    spec = ode([("h", "m"), ("v", "m/s")], [("k", "m/(s^2*K)", 1.0)], [("h", "-v"), ("v", f"k*({LAYERED})")],
               time_units="s", targets=[{"quantity": "T", "expected_value": 288.0, "units": "K",
                                         "expression": LAYERED, "metric": "max"}])
    r = check_units(spec)
    assert not sev(r, "mismatch") and not sev(r, "note") and len(sev(r, "unnamed")) == 1
    issue = sev(r, "unnamed")[0]
    assert "288" in issue.message and "0.0065" in issue.message and "dv/dt" in issue.where and "check 'T'" in issue.where
    assert r.status == "warnings" and "need names and units" in summary(r)


def test_named_constants_check_clean():
    spec = ode([("h", "m"), ("v", "m/s")],
               [("k", "m/(s^2*K)", 1.0), ("T0", "K", 288.0), ("lapse", "K/m", 0.0065), ("T1", "K", 216.5), ("h1", "m", 11000.0)],
               [("h", "-v"), ("v", "k*((T0 - lapse*h)*Heaviside(h1 - h) + T1*Heaviside(h - h1))")], time_units="s")
    r = check_units(spec)
    assert r.status == "ok" and not r.issues


def test_ordinary_numbers_do_not_excuse_a_mismatch():
    spec = ode([("x", "m")], [("k", "1/s", 1.0)], [("x", "0.5*k + 2*k*x**2")], time_units="s")
    r = check_units(spec)
    assert len(sev(r, "mismatch")) == 2 and not sev(r, "unnamed")
