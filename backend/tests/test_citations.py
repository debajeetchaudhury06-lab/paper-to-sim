"""Source citations: schema, text matching, PDF verification, tool schema, endpoint."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.citations import (
    PdfText,
    iter_citations,
    locate,
    quote_has_value,
    read_pdf_text,
    squash,
    verify_citations,
)
from app.extractor import citation_warnings, tool_definition
from app.main import EXAMPLES, app
from app.schemas import Citation, ModelSpec

FIX = Path(__file__).parent / "fixtures"
PDF = (FIX / "cite_demo.pdf").read_bytes()


def demo_spec() -> ModelSpec:
    return ModelSpec.model_validate_json((FIX / "cite_demo.spec.json").read_text())


def pages(*texts: str) -> PdfText:
    # pad so each page clears the "has a text layer" bar
    return PdfText([squash(t + " filler text " * 20) for t in texts])


# ---- normalisation -----------------------------------------------------------------


def test_squash_handles_ligatures_hyphens_spaces_and_quotes():
    assert squash("still \ufb01ts the shape") == squash("still fits the shape")
    assert squash("basic reproduc-\ntion number") == squash("basic reproduction number")
    assert squash("rate  beta=0.3\u2009per day") == squash("rate beta = 0.3 per day")
    assert squash("\u201cclosed\u201d population \u2014 no births") == squash('"closed" population - no births')


# ---- locate ------------------------------------------------------------------------


def test_exact_on_claimed_page_is_verified():
    t = pages("intro", "the transmission rate beta = 0.3 per day", "results")
    c = locate("transmission rate beta = 0.3 per day", 2, t)
    assert (c.status, c.found_page, c.score) == ("verified", 2, 100.0)


def test_wrong_page_is_corrected():
    t = pages("intro", "the transmission rate beta = 0.3 per day", "results")
    c = locate("transmission rate beta = 0.3 per day", 3, t)
    assert (c.status, c.found_page) == ("page_corrected", 2)


def test_repeated_phrase_prefers_page_nearest_the_claim():
    t = pages("we use beta = 0.3 per day", "x", "y", "we use beta = 0.3 per day", "z")
    assert locate("we use beta = 0.3 per day", 5, t).found_page == 4
    assert locate("we use beta = 0.3 per day", 1, t).found_page == 1


def test_claimed_page_beyond_the_document_is_clamped():
    t = pages("a", "the removal rate gamma = 0.1 per day")
    c = locate("removal rate gamma = 0.1 per day", 40, t)
    assert (c.status, c.found_page) == ("page_corrected", 2)


def test_small_typo_still_matches_fuzzily():
    t = pages("for the reference run we take a transmission rate beta = 0.3 per day")
    c = locate("we take a transmision rate beta = 0.3 per day", 1, t)
    assert c.status == "verified" and 90 <= c.score < 100


def test_fuzzy_match_with_a_different_number_is_rejected():
    # the one error a citation must catch: right sentence, wrong value
    t = pages("for the reference run we take a transmission rate beta = 0.3 per day")
    assert locate("we take a transmission rate beta = 0.5 per day", 1, t).status == "not_found"


def test_paraphrase_is_not_found():
    t = pages("by the end of the wave the removed fraction reaches 0.941")
    assert locate("the final size of the epidemic is 0.941", 1, t).status == "not_found"


def test_short_quotes_must_match_exactly():
    t = pages("beta = 0.3")
    assert locate("beta 0.4", 1, t).status == "not_found"
    assert locate("beta = 0.3", 1, t).status == "verified"


def test_no_text_layer():
    t = PdfText(["", "", "ab"])
    assert locate("anything at all here", 1, t).status == "no_text_layer"
    assert locate("anything", 1, PdfText([])).status == "no_text_layer"


# ---- real PDF ----------------------------------------------------------------------


def test_reads_fixture_pdf_by_file_page_not_printed_page():
    t = read_pdf_text(PDF)
    assert len(t.pages) == 3 and t.has_text
    # the journal prints "p. 348" on file page 2
    assert locate("transmission rate beta = 0.3 per day", 2, t).status == "verified"
    assert locate("transmission rate beta = 0.3 per day", 348, t).status == "page_corrected"


def test_two_columns_and_hyphenated_line_break():
    t = read_pdf_text(PDF)
    assert locate("which gives a basic reproduction number of three", 2, t).status == "verified"
    assert locate("so the initial infected fraction is 0.001", 2, t).status == "verified"


def test_ligature_in_pdf_matches_plain_quote():
    t = read_pdf_text(PDF)
    assert locate("the simplest one that still fits the shape of a typical outbreak", 1, t).status == "verified"


def test_demo_spec_gets_every_status():
    spec = demo_spec()
    rep = verify_citations(spec, PDF)
    assert (rep.total, rep.verified, rep.page_corrected, rep.not_found) == (9, 7, 1, 1)
    assert rep.text_layer and rep.pages == 3
    i0 = spec.state_variables[1].citation
    assert i0.check.status == "page_corrected" and i0.check.found_page == 2
    assert spec.validation_targets[2].citation.check.status == "not_found"
    assert spec.assumptions[1].citation is None


def test_garbage_bytes_count_as_no_text():
    rep = verify_citations(demo_spec(), b"%PDF-1.4 not really a pdf")
    assert not rep.text_layer and rep.verified == 0
    assert citation_warnings(rep)[0].startswith("the PDF has no text layer")


def test_warning_counts_missing_quotes():
    rep = verify_citations(demo_spec(), PDF)
    assert citation_warnings(rep) == [
        "1 of 9 citations were not found in the PDF text (quoted from an equation or figure, "
        "or not verbatim); check those items by hand"
    ]


# ---- schema ------------------------------------------------------------------------


def test_citation_is_optional_so_old_specs_and_demos_still_load():
    for spec in EXAMPLES.values():
        assert list(iter_citations(spec)) == []


def test_citation_validation():
    c = Citation(page_number=3, location_label="  ", quote_snippet="  two   spaces\n here ")
    assert c.location_label is None and c.quote_snippet == "two spaces here"
    with pytest.raises(ValidationError):
        Citation(page_number=0, quote_snippet="x")
    with pytest.raises(ValidationError):
        Citation(page_number=1, quote_snippet="x" * 301)
    with pytest.raises(ValidationError):
        Citation(page_number=1, quote_snippet="   ")


def test_citations_found_on_every_item_type():
    spec = demo_spec().model_dump()
    spec["kind"] = "ode"
    cit = {"page_number": 1, "quote_snippet": "q"}
    spec["threshold_checks"] = [{
        "quantity": "epidemic threshold", "parameter": "beta", "search_range": [0.05, 0.3],
        "measure": {"metric": "max", "expression": "I"}, "crosses": 0.0011, "expected_value": 0.1,
        "citation": cit,
    }]
    spec["reference_curves"] = [{
        "label": "I", "expression": "I", "points": [[0, 0.001], [10, 0.01]], "kind": "digitized",
        "source": "Fig. 1", "citation": cit,
    }]
    m = ModelSpec.model_validate(spec)
    assert len(list(iter_citations(m))) == 11


def test_tool_schema_asks_for_citations_but_hides_check():
    schema = json.dumps(tool_definition()["input_schema"])
    assert schema.count('"quote_snippet"') >= 8
    assert '"check"' not in schema and "x-app-only" not in schema
    assert '"page_number"' in schema and '"location_label"' in schema


def test_claude_cannot_preset_a_check():
    # even if a check sneaks into the tool input, verification overwrites it
    spec = demo_spec()
    spec.validation_targets[2].citation.check = None
    raw = spec.model_dump()
    raw["validation_targets"][2]["citation"]["check"] = {"status": "verified", "found_page": 3, "score": 100}
    m = ModelSpec.model_validate(raw)
    verify_citations(m, PDF)
    assert m.validation_targets[2].citation.check.status == "not_found"


# ---- endpoint ----------------------------------------------------------------------


def test_verify_endpoint():
    client = TestClient(app)
    spec = demo_spec()
    r = client.post(
        "/citations/verify",
        files={"file": ("cite_demo.pdf", PDF, "application/pdf")},
        data={"spec": spec.model_dump_json()},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["citations"]["verified"] == 7
    assert body["spec"]["state_variables"][1]["citation"]["check"]["found_page"] == 2
    assert len(body["warnings"]) == 1


def test_verify_endpoint_rejects_non_pdf_and_bad_spec():
    client = TestClient(app)
    r = client.post("/citations/verify", files={"file": ("x.pdf", b"hello", "application/pdf")},
                    data={"spec": demo_spec().model_dump_json()})
    assert r.status_code == 400
    r = client.post("/citations/verify", files={"file": ("x.pdf", PDF, "application/pdf")},
                    data={"spec": "{\"title\": 1}"})
    assert r.status_code == 422


def test_demo_spec_simulates_and_matches_its_paper():
    from app.solver import simulate
    from app.validation import validate

    spec = demo_spec()
    res = simulate(spec)
    results = validate(spec, res)
    assert all(v.passed for v in results), [(v.quantity, v.actual) for v in results]


# ---- is the number itself in the quote? ----------------------------------------------


@pytest.mark.parametrize("quote,value", [
    ("The initial value of h used is 40, 000m.", 40000),
    ("a population of 40 000 people", 40000),
    ("taken to be 0.18m2[4] throughout the dive", 0.18),
    ("is the molar mass of air, a constant 0.029kgmol\u22121 [5]", 0.029),
    ("atmospheric pressure at sea level (101325 P a [4])", 101325),
    ("we use G = 6.674 \u00d7 10\u221211 in SI units", 6.674e-11),
    ("b = 8/3 as usual", 8 / 3),
    ("with b = 2.667", 8 / 3),
    ("35% of the hosts", 0.35),
    ("a rate of \u22120.5 per day", -0.5),
])
def test_value_is_found_in_quote(quote, value):
    assert quote_has_value(quote, value) is True


@pytest.mark.parametrize("quote,value", [
    ("P0 is the atmospheric pressure at sea level", 101325),
    ("a constant value of 1.4 [7] used", 1.53865),
    ("a constant value of 1.4 used", 1.38),  # close is not the same
    ("the drag coefficient [4]", 4),  # a reference, not a value
    ("an area in m2", 2),
])
def test_value_missing_from_quote(quote, value):
    assert quote_has_value(quote, value) is False


def test_zero_is_not_looked_for():
    assert quote_has_value("the ball starts from rest", 0) is None


def test_verify_reports_quotes_without_their_number():
    spec = demo_spec()
    assert verify_citations(spec, PDF).value_missing == 0
    spec.parameters[1].default = 0.2  # the quote says 0.1
    rep = verify_citations(spec, PDF)
    assert rep.value_missing == 1 and spec.parameters[1].citation.check.value_in_quote is False
    assert spec.assumptions[0].citation.check.value_in_quote is None
