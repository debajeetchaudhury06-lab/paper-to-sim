import json

from app.main import EXAMPLES
from app.schemas import ModelSpec
from scripts import eval as ev
from tests.test_extract import FakeClient, TEXT_ONLY

LORENZ_EXPECT = {"extractable": True, "n_states": 3, "param_values": [10, 2.6667, 28], "initial_values": [0, 1, 0], "min_checks_passed": 1}


def names(crit):
    return {c.name: c.passed for c in crit}


def test_correct_spec_scores_full():
    crit = ev.score_spec(EXAMPLES["lorenz1963"], LORENZ_EXPECT)
    assert all(c.passed for c in crit) and len(crit) == 7


def test_wrong_parameter_and_ic_are_caught():
    d = EXAMPLES["lorenz1963"].model_dump()
    d["parameters"][1]["default"] = 20.0  # r = 20 instead of 28
    d["state_variables"][1]["initial_value"] = 0.5
    crit = names(ev.score_spec(ModelSpec.model_validate(d), LORENZ_EXPECT))
    assert crit["parameter value 28"] is False
    assert crit["initial conditions"] is False
    assert crit["parameter value 10"] is True


def test_forced_ode_on_pde_paper_is_caught():
    # Extracting *something* from the heat-equation paper is the failure mode.
    crit = ev.score_spec(EXAMPLES["sir_prodanov"], {"extractable": False})
    assert [c.passed for c in crit] == [False]


REFUSED = ModelSpec.model_validate(
    {"title": "2D PDE paper", "extractable": False, "not_extractable_reason": "2D PDE", "confidence": {"level": "high"}}
)


def test_wrong_refusal_is_caught():
    crit = ev.score_spec(REFUSED, LORENZ_EXPECT)
    assert crit[0].passed is False and len(crit) == 1


def test_checks_criterion_counts_paper_checks():
    crit = names(ev.score_spec(EXAMPLES["kermack1927"], {"min_checks_passed": 2}))
    assert crit[">= 2 paper check(s) pass"] is False  # Kermack: 1 of 2, by design


def test_saved_mode_end_to_end(tmp_path):
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "lorenz1963.spec.json").write_text(EXAMPLES["lorenz1963"].model_dump_json())
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps({"cases": [
        {"id": "lorenz1963", "pdf": "x.pdf", "expect": LORENZ_EXPECT},
        {"id": "missing", "pdf": "y.pdf", "expect": {"extractable": True}},
    ]}))
    code = ev.main(["--cases", str(cases), "--specs", str(specs), "--out", str(tmp_path / "out")])
    assert code == 1  # the missing spec is an error
    md = next((tmp_path / "out").glob("*.md")).read_text()
    assert "| lorenz1963 | 1 | 7/7 | all correct |" in md and "Papers fully correct: **1/2**" in md


def test_live_mode_with_fake_claude(tmp_path, monkeypatch):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps({"cases": [{"id": "lorenz1963", "pdf": "paper.pdf", "expect": LORENZ_EXPECT}]}))
    spec = json.loads(EXAMPLES["lorenz1963"].model_dump_json())
    code = ev.main(
        ["--cases", str(cases), "--live", "--model", "m", "--out", str(tmp_path / "out")],
        client=FakeClient(TEXT_ONLY, spec),
    )
    assert code == 0
    md = next((tmp_path / "out").glob("*.md")).read_text()
    assert "| 2 | 2,000/400 |" in md  # 2 attempts (one nudge), tokens summed
    assert "first-try success 0/1" in md
    assert list((tmp_path / "out").glob("*-specs/lorenz1963.run1.spec.json"))
