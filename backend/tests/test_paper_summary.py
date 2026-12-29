"""The paper summary is an extra: it must be checked like other citations and must never cost a model."""

import json
from pathlib import Path

import pytest

from app.citations import verify_citations
from app.extractor import extract_spec
from app.schemas import ModelSpec, PaperSummary, clean_paper
from tests.test_extract import BAD_SPEC, FAKE_PDF, GOOD_SPEC, NOT_EXTRACTABLE, FakeClient

FIX = Path(__file__).parent / "fixtures"
DEMO = json.loads((FIX / "paper_demo.spec.json").read_text())
PAPER = DEMO["paper"]


def run(*replies):
    client = FakeClient(*replies)
    return extract_spec(FAKE_PDF, client=client, model="m"), client


def test_summary_is_kept_and_its_quotes_are_checked():
    spec = ModelSpec(**DEMO)
    verify_citations(spec, (FIX / "cite_demo.pdf").read_bytes())
    p = spec.paper
    quotes = [x.citation for x in [p.question, *p.background, *p.method, *p.results, *p.figures, *p.limitations]]
    assert len(quotes) == 9 and all(c.check.status == "verified" for c in quotes)
    assert p.conclusion is None  # the toy paper has none, and that is allowed


def test_invented_quote_is_caught():
    d = json.loads(json.dumps(DEMO))
    d["paper"]["results"][0]["citation"]["quote_snippet"] = "the epidemic killed half of the population within days"
    spec = ModelSpec(**d)
    verify_citations(spec, (FIX / "cite_demo.pdf").read_bytes())
    assert spec.paper.results[0].citation.check.status == "not_found"


@pytest.mark.parametrize("bad", [
    "just text", 7, [], {"results": "text"}, {"results": [{"text": ""}]}, {"year": "soon"}, {"figures": [{"text": "no label"}]},
    {"question": {"text": "x" * 5000}}, {"unknown": 1}, {"authors": {"a": 1}},
])
def test_a_broken_summary_never_costs_an_attempt(bad):
    res, _ = run({**GOOD_SPEC, "paper": bad})
    assert res.attempts == 1 and res.spec.extractable and not res.attempt_errors
    ModelSpec(**{**GOOD_SPEC, "paper": bad})  # nor stops a saved file from opening


def test_usable_parts_survive_and_the_loss_is_reported():
    raw = {**PAPER, "year": "unknown", "results": [
        {"text": "kept", "citation": {"page_number": 0, "quote_snippet": ""}}, {"text": ""}, *[{"text": f"r{i}"} for i in range(9)]]}
    paper, dropped = clean_paper(raw)
    assert paper.title == PAPER["title"] and paper.year is None
    assert paper.results[0].text == "kept" and paper.results[0].citation is None and len(paper.results) == 7
    assert dropped == 6  # the year, a bad citation, an empty entry, three entries over the limit of 8
    res, _ = run({**GOOD_SPEC, "paper": raw})
    assert any("6 parts of the paper summary" in w for w in res.warnings)


def test_summary_survives_a_repair_without_being_sent_again():
    res, client = run({**BAD_SPEC, "paper": PAPER}, GOOD_SPEC)
    assert res.attempts == 2 and res.spec.paper.title == PAPER["title"]
    assert "leave the paper field out" in client.messages.calls[1]["messages"][-1]["content"][0]["content"]


def test_refused_paper_still_gets_a_summary():
    res, _ = run({**NOT_EXTRACTABLE, "paper": PAPER})
    assert not res.spec.extractable and res.spec.paper.results


def test_missing_summary_is_fine():
    res, client = run(GOOD_SPEC)
    assert res.spec.paper is None and res.warnings == []
    assert "paper" in client.messages.calls[0]["tools"][0]["input_schema"]["properties"]


def test_round_trip():
    spec = ModelSpec(**DEMO)
    assert ModelSpec.model_validate_json(spec.model_dump_json()).paper == spec.paper == PaperSummary(**PAPER)
