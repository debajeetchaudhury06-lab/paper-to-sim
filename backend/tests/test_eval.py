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


# ---- benchmark (v4.0) ------------------------------------------------------------------------

NEGATIVE = {"title": "Survey", "extractable": False, "not_extractable_reason": "statistics only", "confidence": {"level": "high"}}


def bench(tmp_path, monkeypatch, replies, expects):
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    cases = []
    for i, e in enumerate(expects):
        (tmp_path / f"p{i}.pdf").write_bytes(b"%PDF-1.4 fake")
        cases.append({"id": f"p{i}", "pdf": f"p{i}.pdf", "expect": e})
    (tmp_path / "cases.json").write_text(json.dumps({"cases": cases}))
    ev.main(["--cases", str(tmp_path / "cases.json"), "--live", "--model", "m", "--out", str(tmp_path / "out")], client=FakeClient(*replies))
    return next((tmp_path / "out").glob("*.md")).read_text()


def test_rates_count_what_they_say(tmp_path, monkeypatch):
    lorenz = EXAMPLES["lorenz1963"].model_dump(mode="json")
    kermack = EXAMPLES["kermack1927"].model_dump(mode="json")
    broken = {**lorenz, "equations": lorenz["equations"][:2]}
    good = {**LORENZ_EXPECT, "kind": "ode", "param_values": [10, 28, 99], "printed_numbers": [{"what": "peak", "value": 48.3}, {"what": "x", "value": 7}]}
    md = bench(tmp_path, monkeypatch,
               [lorenz, broken, kermack, NEGATIVE, lorenz, NEGATIVE],
               [good, {"extractable": True, "kind": "map"}, {"extractable": True}, {"extractable": False}, {"extractable": False}])
    for row in ("| Valid on the first try | 4/5 | 80% |", "| Valid within three tries | 5/5 |", "| Right kind of model | 1/2 |",
                "| Expected parameter values found | 2/3 |", "| Printed numbers picked up as checks | 1/2 |",
                "| Checks against the paper passed | 4/5 |",  # Lorenz 3 of 3, Kermack 1 of 2
                "| Good papers wrongly refused | 1/3 |", "| Unusable papers wrongly accepted | 1/2 |"):
        assert row in md, row + "\n" + md


def test_failed_extraction_counts_as_invalid(tmp_path, monkeypatch):
    bad = {"title": "x"}
    md = bench(tmp_path, monkeypatch, [bad, bad, bad], [{"extractable": True}])
    assert "| Valid within three tries | 0/1 |" in md


def test_wilson_interval():
    lo, hi = ev.wilson(0, 10)
    assert lo == 0 and round(hi, 3) == 0.278
    lo, hi = ev.wilson(27, 30)
    assert round(lo, 2) == 0.74 and round(hi, 2) == 0.97
    assert ev.wilson(0, 0) == (0.0, 1.0)


def test_check_reports_what_is_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 other version")
    (tmp_path / "c.json").write_text(json.dumps({"cases": [
        {"id": "a", "pdf": "a.pdf", "sha256": "0" * 64, "expect": {"extractable": True}},
        {"id": "b", "pdf": "b.pdf", "url": "https://x.org/b", "expect": {"extractable": False}}]}))
    assert ev.main(["--check", "--cases", str(tmp_path / "c.json")]) == 1
    out = capsys.readouterr().out
    assert "not the version" in out and "no expected number listed" in out and "https://x.org/b" in out and "1 that should be refused" in out


def test_add_case_asks_and_saves(tmp_path, monkeypatch):
    from scripts import add_case

    monkeypatch.setattr(add_case, "ROOT", tmp_path)
    pdf = tmp_path / "Lorenz (1963).pdf"
    pdf.write_bytes(b"%PDF-1.4 x")
    cases = tmp_path / "cases.json"
    cases.write_text('{"cases": []}')
    answers = iter(["", "maybe", "y", "odes", "ODE", "3", "10, 28 8/3", "0 1 0", "first peak", "48,3", "48.3", "Fig. 2", "", "done"])
    assert add_case.main([str(pdf), "--cases", str(cases)], ask=lambda _: next(answers)) == 0
    c = json.loads(cases.read_text())["cases"][0]
    assert c["id"] == "lorenz_1963" and len(c["sha256"]) == 64 and c["expect"] == {
        "extractable": True, "kind": "ode", "n_states": 3, "param_values": [10, 28, 8 / 3], "initial_values": [0, 1, 0],
        "printed_numbers": [{"what": "first peak", "value": 48.3, "where": "Fig. 2"}]}
    answers = iter(["https://x.org", "n", "experiment only"])
    pdf2 = tmp_path / "exp.pdf"
    pdf2.write_bytes(b"%PDF-1.4 y")
    add_case.main([str(pdf2), "--cases", str(cases)], ask=lambda _: next(answers))
    assert json.loads(cases.read_text())["cases"][1]["expect"] == {"extractable": False}


def test_papers_read_by_claude_are_counted_apart(tmp_path):
    person = {"id": "a", "pdf": "papers/a.pdf", "read_by": "a person", "expect": {"extractable": True}}
    (tmp_path / "cases.json").write_text(json.dumps({"cases": [person]}))
    ai = [{**person, "read_by": "Claude (AI)"}, {**person, "id": "b", "read_by": "Claude (AI)"}]
    (tmp_path / "cases_ai.json").write_text(json.dumps({"cases": ai}))
    got = ev.load_cases(tmp_path / "cases.json", None)
    assert [(c["id"], c["read_by"]) for c in got] == [("a", "a person"), ("b", "Claude (AI)")]
    rows = [ev.CaseResult(id=c["id"], run=1, read_by_ai="Claude" in c["read_by"]) for c in got]
    assert "For 1 of these 2 papers the expected values were read by Claude (AI)" in ev.report(rows, "x", True)


def test_shipped_ai_cases_are_marked_and_complete():
    ai = json.loads((ev.BACKEND / "eval" / "cases_ai.json").read_text())["cases"]
    assert len(ai) == 10 and all(c["read_by"] == "Claude (AI)" and c["url"].startswith("https://") for c in ai)
    assert sum(not c["expect"]["extractable"] for c in ai) == 2


def test_fetch_papers_skips_what_is_not_a_pdf(tmp_path, monkeypatch, capsys):
    from scripts import fetch_papers as fp

    cases = [{"id": n, "pdf": f"papers/{n}.pdf", "url": n, "expect": {}} for n in ("good", "html", "have")]
    monkeypatch.setattr(fp, "ROOT", tmp_path)
    monkeypatch.setattr(fp, "load_cases", lambda *_: cases)
    monkeypatch.setattr(fp.time, "sleep", lambda _: None)
    (tmp_path / "papers").mkdir()
    (tmp_path / "papers/have.pdf").write_bytes(b"mine")
    assert fp.main(get=lambda u: b"%PDF-1.4" if u == "good" else b"<html>") == 1
    assert (tmp_path / "papers/good.pdf").exists() and not (tmp_path / "papers/html.pdf").exists()
    assert (tmp_path / "papers/have.pdf").read_bytes() == b"mine" and "Download it in the browser" in capsys.readouterr().out


def test_a_crash_is_one_failed_paper_and_can_be_scored_again(tmp_path, monkeypatch):
    lorenz = EXAMPLES["lorenz1963"].model_dump(mode="json")
    real, calls = ev.analyze, []

    def crash_once(*a):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return real(*a)

    monkeypatch.setattr(ev, "analyze", crash_once)
    exp = {"extractable": True, "kind": "ode"}
    md = bench(tmp_path, monkeypatch, [lorenz, lorenz, {"x": 1}, {"x": 1}, {"x": 1}], [exp, exp, exp])
    assert "the app crashed: RuntimeError: boom" in md and "| p1 | 1 | 2/2 | all correct |" in md

    # Scored again without a client: the crash is gone, the failed extraction still counts, tokens are kept.
    assert ev.main(["--rescore", "--cases", str(tmp_path / "cases.json"), "--out", str(tmp_path / "out")]) == 1
    md = next((tmp_path / "out").glob("*-rescore.md")).read_text()
    assert "| p0 | 1 | 2/2 | all correct |" in md and "| p2 | 1 | 0/0 | error |" in md
    assert "| Valid within three tries | 2/3 |" in md and "Average tokens per paper" in md


def test_rescore_reads_runs_from_before_the_meta_files(tmp_path, capsys):
    out = tmp_path / "out"
    spec = EXAMPLES["lorenz1963"].model_dump_json()
    for stamp in ("20260101-000000", "20270101-000000"):
        (out / f"{stamp}-specs").mkdir(parents=True)
        (out / f"{stamp}-specs/a.run1.spec.json").write_text(spec)
    (tmp_path / "cases.json").write_text(json.dumps({"cases": [
        {"id": n, "pdf": f"{n}.pdf", "expect": {"extractable": True}} for n in ("a", "b")]}))
    assert ev.main(["--rescore", "--cases", str(tmp_path / "cases.json"), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "a: run of 20270101-000000 (1 older, not counted)" in text and "Not run yet: b" in text
