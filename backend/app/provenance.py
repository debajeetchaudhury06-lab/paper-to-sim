"""Where a checked number came from, and whether the check may count in the score.

text       the number is inside a quote that was found in the PDF          counts
quote      the quote was found without the number, or only the number was  counts, amber
scan       the PDF has no text to search                                   counts, amber
figure     read off a plot: inside or outside a band, never pass or fail   does not count
none       no quote, or neither the quote nor the number is in the PDF     does not count
unchecked  the spec was opened without its PDF                             counts, marked
None       a built-in or hand-written model with no sources at all         counts

There is no percentage: nothing here could calibrate one.
"""

from __future__ import annotations

from typing import Optional

from .citations import quote_has_value
from .schemas import ModelSpec, ThresholdCheck, ValidationTarget

FIGURE_BAND = 0.02  # of the axis range: about how well a point can be read off a printed plot
FIGURE_BAND_NO_AXIS = 0.05  # of the value, when the axis range is not known
COUNTED = {"text", "quote", "scan", "unchecked", None}

# These depend on the length of the run, on sampling or on counting, not on the paper's rounding.
OWN_TOLERANCE = {"lyapunov", "front_speed", "orbit_period", "event_count", "oscillation_count"}


def has_sources(spec: ModelSpec) -> bool:
    lists = (spec.state_variables, spec.parameters, spec.assumptions, spec.validation_targets, spec.threshold_checks,
             spec.reference_curves)
    return any(x.citation is not None for items in lists for x in items)


def level_of(spec: ModelSpec, item: ValidationTarget | ThresholdCheck) -> tuple[Optional[str], str]:
    """(level, one sentence for the reader)."""
    if getattr(item, "source", None) == "figure":
        return "figure", "Read off a figure, so it is only compared with a range and does not count in the score."
    c = item.citation
    if c is None:
        if not has_sources(spec):
            return None, ""
        return "none", "No passage of the paper was given for this number, so it does not count in the score."
    if c.check is None:
        return "unchecked", "The source was not checked, because the paper's PDF is not attached."
    if c.check.status == "no_text_layer":
        return "scan", "The PDF is a scan with no text to search. Compare the number with the page yourself."
    if c.check.status == "not_found":
        if c.check.value_on_page:
            return "quote", "The quote was not found word for word, but the number is printed on that page."
        return "none", "Neither the quote nor the number was found in the PDF, so this does not count in the score."
    if item.expected_value is not None and quote_has_value(c.quote_snippet, item.expected_value) is False:
        return "quote", "The quote was found in the PDF, but this number is not in it. Read the lines around it."
    return "text", "The number is inside a quote found in the PDF."


def figure_band(vt: ValidationTarget) -> float:
    """Half the width of the range a value read off a plot is compared with."""
    if vt.axis_range:
        return FIGURE_BAND * abs(vt.axis_range[1] - vt.axis_range[0])
    return FIGURE_BAND_NO_AXIS * abs(vt.expected_value or 0.0)


def set_strictness(spec: ModelSpec) -> None:
    """After an extraction: how strict a check is follows from the printed digits, not from Claude, which chose
    1% for a number in one run and 0.2% in the next. Kept as Claude gave it: a tolerance above the usual limit with
    a stated reason ("about 50"), checks with their own source of error, and numbers with no printed digits."""
    from .validation import LOOSE_TOLERANCE, printed_tolerance

    for t in [*spec.validation_targets, *spec.threshold_checks]:
        if t.expected_value is None:
            continue
        if getattr(t, "source", None) == "figure":
            t.tolerance = t.tolerance_reason = t.printed_value = None
            continue
        metric = getattr(t, "metric", None)
        if (metric is not None and metric.value in OWN_TOLERANCE) or getattr(t, "statistic", None):
            continue
        if t.printed_value is None and t.citation is not None:
            from .diagnose import printed_text

            t.printed_value = printed_text(t, t.expected_value)
        small = t.tolerance is None or t.tolerance <= LOOSE_TOLERANCE
        if small and t.expected_value and printed_tolerance(t.printed_value, t.expected_value) is not None:
            t.tolerance = t.tolerance_reason = None
