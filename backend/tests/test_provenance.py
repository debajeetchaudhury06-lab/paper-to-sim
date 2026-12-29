"""Where checked numbers come from, what counts, and how strict a check is."""

import io
import json

import pytest

from app.citations import PdfText, squash, verify_citations
from app.main import EXAMPLES
from app.provenance import figure_band, level_of, set_strictness
from app.schemas import ModelSpec
from app.solver import simulate
from app.validation import validate
from tests.test_diagnose import oscillator

PAGE = ("In this work the measured period was 6.283 seconds for the free oscillator, as listed in the table of results. "
        "The amplitude was about one metre and the damping was too small to measure with this simple apparatus.")


def spec_with(quote="the measured period was 6.283 seconds", page=1, expected=6.283, **target) -> ModelSpec:
    raw = oscillator()
    raw["validation_targets"][0].update(
        expected_value=expected, citation=None if quote is None else {"page_number": page, "quote_snippet": quote}, **target)
    raw["parameters"][0]["citation"] = {"page_number": 1, "quote_snippet": "the free oscillator"}
    return ModelSpec.model_validate(raw)


def checked(spec, page=PAGE):
    verify_citations(spec, b"", PdfText([squash(page)], [page]))
    return validate(spec, simulate(spec))[0]


@pytest.mark.parametrize("kwargs,level,counted", [
    ({}, "text", True),
    ({"quote": "as listed in the table of results"}, "quote", True),
    ({"quote": "a sentence that is nowhere in this paper"}, "quote", True),  # but 6.283 is on the page
    ({"quote": "a sentence that is nowhere in this paper", "expected": 6.29}, "none", False),
    ({"quote": None}, "none", False),
])
def test_levels(kwargs, level, counted):
    r = checked(spec_with(**kwargs))
    assert (r.level, r.counted) == (level, counted) and r.level_text


def test_short_number_on_the_page_proves_nothing():
    r = checked(spec_with(quote="a sentence that is nowhere in this paper", expected=6.3), PAGE + " There were 6.3 of them.")
    assert r.level == "none"


def test_scan_and_unchecked_count():
    s = spec_with()
    assert validate(s, simulate(s))[0].level == "unchecked"
    r = checked(s, "x")
    assert r.level == "scan" and r.counted


def test_model_without_any_source_counts_as_before():
    for name, spec in EXAMPLES.items():
        for t in spec.validation_targets:
            assert level_of(spec, t) == (None, ""), name


def test_edited_number_loses_its_text_level():
    s = spec_with()
    checked(s)
    s.validation_targets[0].expected_value = 6.5
    assert level_of(s, s.validation_targets[0])[0] == "quote"


def test_figure_value_is_a_band_and_never_a_pass():
    s = spec_with(source="figure", axis_range=[0, 10], expected=6.2)
    r = checked(s)
    assert r.level == "figure" and r.passed is None and not r.counted
    assert r.band == pytest.approx([6.0, 6.4]) and r.in_band is True
    assert checked(spec_with(source="figure", axis_range=[0, 2], expected=6.2)).in_band is False
    assert figure_band(spec_with(source="figure", expected=6.0).validation_targets[0]) == pytest.approx(0.3)


@pytest.mark.parametrize("bad", [[1], [2, 2], [0, float("inf")], []])
def test_bad_axis_range_is_dropped_not_rejected(bad):
    assert spec_with(source="figure", axis_range=bad).validation_targets[0].axis_range is None


def test_same_number_gets_the_same_strictness():
    """Three uploads of one paper gave the top speed 1%, 0.2% and 0.2%."""
    seen = set()
    for tol in (None, 0.0, 0.002, 0.01, 0.05):
        s = spec_with(expected=444.8, printed_value="444.8", tolerance=tol)
        set_strictness(s)
        seen.add(validate(s, simulate(s))[0].tolerance)
    assert seen == {0.002}


def test_strictness_reads_digits_from_the_quote():
    s = spec_with(tolerance=0.03)
    set_strictness(s)
    t = s.validation_targets[0]
    assert t.printed_value == "6.283" and t.tolerance is None


@pytest.mark.parametrize("target", [
    {"tolerance": 0.1, "tolerance_reason": "the paper says about", "printed_value": "6.283"},
    {"tolerance": 0.02, "metric": "oscillation_count", "printed_value": "6.283"},
    {"tolerance": 0.02, "quote": "the damping was too small to measure"},
])
def test_claudes_tolerance_is_kept_where_digits_do_not_decide(target):
    s = spec_with(**target)
    set_strictness(s)
    assert s.validation_targets[0].tolerance == target["tolerance"]


def test_extraction_sets_strictness():
    from app.extractor import extract_spec
    from tests.test_extract import FakeClient

    raw = oscillator()
    raw["validation_targets"][0].update(expected_value=6.283, printed_value="6.283", tolerance=0.04)
    res = extract_spec(b"%PDF-1.4 fake", client=FakeClient(raw), model="m")
    assert res.spec.validation_targets[0].tolerance is None
