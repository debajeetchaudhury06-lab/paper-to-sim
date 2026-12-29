"""Check Claude's source citations against the PDF's own text.

Claude gives a page, a label and a verbatim quote for each item it extracts.
We do not trust that blindly: the quote is looked up in the text that pypdf
pulls out of the same PDF, and every citation gets a status:

- verified        found on the page Claude named
- page_corrected  found, but on another page (we store the real one)
- not_found       not in the text layer: paraphrased, invented, or taken
                  from an equation / figure that has no usable text
- no_text_layer   the PDF has (almost) no text, e.g. a scan, so nothing
                  can be checked

Matching works on a "squashed" form of the text: Unicode NFKC (turns the
ligature U+FB01 into "fi"), lower case, and every character that is not a
letter or digit removed, spaces included. That makes it immune to the usual
PDF noise: line-break hyphens, lost or doubled spaces, curly vs straight
quotes, dashes. Exact substring search runs first; rapidfuzz's partial_ratio
catches the rest (a word or two different, OCR-ish errors).

A fuzzy match is only accepted if every number in the quote also appears in
the matched stretch of the page. Otherwise "beta = 0.5" would pass as a
near-copy of "beta = 0.3", which is exactly the error a citation should catch.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterator, Optional

from pydantic import BaseModel

from .schemas import Citation, CitationCheck, CitationReport, ModelSpec

FUZZY_MIN = 90.0  # partial_ratio score (0-100) needed to accept an inexact match
MIN_FUZZY_LEN = 15  # squashed quotes shorter than this must match exactly
MIN_CHARS_PER_PAGE = 100  # below this on average, treat the PDF as having no text layer
MAX_PAGES = 200

_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def squash(text: str) -> str:
    """Lower-case letters and digits only. Same rule as frontend/src/lib/highlight.ts."""
    text = unicodedata.normalize("NFKC", text).lower()
    return _NON_WORD.sub("", text)


@dataclass
class PdfText:
    pages: list[str]  # squashed text per page, index 0 = page 1
    raw: list[str] = field(default_factory=list)  # the same pages as extracted, to look for numbers

    @property
    def has_text(self) -> bool:
        if not self.pages:
            return False
        return sum(len(p) for p in self.pages) / len(self.pages) >= MIN_CHARS_PER_PAGE


def read_pdf_text(pdf_bytes: bytes) -> PdfText:
    """Squashed text of every page. A PDF pypdf cannot read counts as having no text."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        raw = []
        for page in reader.pages[:MAX_PAGES]:
            try:
                raw.append(page.extract_text() or "")
            except Exception:  # one broken page should not sink the rest
                raw.append("")
        return PdfText([squash(p) for p in raw], raw)
    except Exception:
        return PdfText([])


def _order(n_pages: int, claimed: int) -> list[int]:
    """0-based page indices: the claimed page first, then outward (claimed±1, ±2, ...)."""
    c = min(max(claimed - 1, 0), n_pages - 1)
    out = [c]
    for d in range(1, n_pages):
        for i in (c - d, c + d):
            if 0 <= i < n_pages:
                out.append(i)
    return out


def locate(quote: str, claimed_page: int, text: PdfText) -> CitationCheck:
    if not text.has_text:
        return CitationCheck(status="no_text_layer")
    needle = squash(quote)
    if not needle:
        return CitationCheck(status="not_found")

    order = _order(len(text.pages), claimed_page)

    def result(idx: int, score: float) -> CitationCheck:
        page = idx + 1
        return CitationCheck(
            status="verified" if page == claimed_page else "page_corrected", found_page=page, score=round(score, 1)
        )

    # 1. exact, nearest page to the claimed one wins (a phrase can repeat)
    for i in order:
        if needle in text.pages[i]:
            return result(i, 100.0)

    # 2. fuzzy: best score wins; ties go to the page nearest the claimed one
    if len(needle) >= MIN_FUZZY_LEN:
        from rapidfuzz import fuzz

        numbers = [squash(n) for n in _NUMBER.findall(quote)]
        best_i, best = -1, 0.0
        for i in order:
            page = text.pages[i]
            if len(page) < len(needle) // 2:
                continue
            al = fuzz.partial_ratio_alignment(needle, page, score_cutoff=FUZZY_MIN)
            if al is None or al.score <= best:
                continue
            window = page[max(al.dest_start - 3, 0) : al.dest_end + 3]
            if all(n in window for n in numbers):
                best_i, best = i, al.score
        if best >= FUZZY_MIN:
            return result(best_i, best)

    return CitationCheck(status="not_found")


# ---- does the quote contain the value? ----------------------------------------------------

_REF_MARK = re.compile(r"\[\d+(?:\s*[,\-\u2013]\s*\d+)*\]")  # "[4]" is a reference, not a value
_START = r"(?<![\w.])(?<![A-Za-z][-\u2212\u2013])"  # not the 2 of m2, the 0 of P0 or the 1 of s-1
_PLAIN = re.compile(_START + r"\d+(?:\.\d+)?|" + _START + r"\.\d+")
_GROUPED = re.compile(_START + r"\d{1,3}(?:[,\s]\s?\d{3})+(?!\d)(?:\.\d+)?")  # 40,000  40, 000  40 000
_EXP = re.compile(_START + r"(\d+(?:\.\d+)?)\s*(?:[eE]|[\u00d7x*\u00b7]\s*10\s*\^?\s*\{?)\s*([-+\u2212\u2013]?)\s*(\d{1,3})")
_RATIO = re.compile(_START + r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)")


def quote_has_value(quote: str, value: float) -> Optional[bool]:
    """Whether the number appears in the quote, in any of the usual ways of printing it.

    Every plausible reading of the digits is tried, so the answer leans towards True. None for 0,
    which papers nearly always state in words ("starts from rest").
    """
    if value == 0:
        return None
    text = _REF_MARK.sub(" ", unicodedata.normalize("NFKC", quote))
    target = abs(value)
    found: list[float] = []
    for m in _GROUPED.finditer(text):
        found.append(float(re.sub(r"[,\s]", "", m[0])))
    for m in _EXP.finditer(text):
        found.append(float(f"{m[1]}e{'-' if m[2] and m[2] != '+' else ''}{m[3]}"))
    for m in _RATIO.finditer(text):
        if float(m[2]):
            found.append(float(m[1]) / float(m[2]))
    for m in _PLAIN.finditer(text):
        x = float(m[0])
        found.append(x)
        if text[m.end() :].lstrip().startswith("%"):
            found.append(x / 100)
        # A rounded print of the value counts from three digits on: 2.67 for 8/3.
        decimals = len(m[0].partition(".")[2])
        if len(m[0].replace(".", "").lstrip("0")) >= 3 and round(target, decimals) == x:
            return True
    return any(abs(x - target) <= 1e-6 * target for x in found)


def iter_valued(spec: ModelSpec) -> Iterator[tuple[Citation, float]]:
    """Citations that stand behind one number, with that number."""
    for items, attr in (
        (spec.state_variables, "initial_value"),
        (spec.parameters, "default"),
        (spec.validation_targets, "expected_value"),
        (spec.threshold_checks, "expected_value"),
    ):
        for it in items:
            v = getattr(it, attr)
            if it.citation is not None and v is not None:
                yield it.citation, float(v)


def iter_citations(node: object) -> Iterator[Citation]:
    """Every Citation anywhere inside a spec, in document order."""
    if isinstance(node, Citation):
        yield node
    elif isinstance(node, BaseModel):
        for name in type(node).model_fields:
            yield from iter_citations(getattr(node, name))
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from iter_citations(item)


def verify_citations(spec: ModelSpec, pdf_bytes: bytes, text: Optional[PdfText] = None) -> CitationReport:
    """Set citation.check on every citation of the spec (in place) and summarise."""
    text = text or read_pdf_text(pdf_bytes)
    counts = {"verified": 0, "page_corrected": 0, "not_found": 0}
    total = 0
    for c in iter_citations(spec):
        total += 1
        c.check = locate(c.quote_snippet, c.page_number, text)
        if c.check.status in counts:
            counts[c.check.status] += 1
    missing = 0
    for c, value in iter_valued(spec):
        if c.check is not None and c.check.status in ("verified", "page_corrected"):
            c.check.value_in_quote = quote_has_value(c.quote_snippet, value)
            missing += c.check.value_in_quote is False
        elif c.check is not None and c.check.status == "not_found" and c.page_number <= len(text.raw):
            # Text in tables and next to equations often comes out garbled, so a right quote can be missed. A number
            # with three or more digits is unlikely to stand on the page by chance; "2" or "60" proves nothing.
            digits = f"{abs(value):.12e}".split("e")[0].replace(".", "").rstrip("0")
            c.check.value_on_page = len(digits) >= 3 and quote_has_value(text.raw[c.page_number - 1], value) is True
    return CitationReport(
        pages=len(text.pages), text_layer=text.has_text, total=total, value_missing=missing, **counts
    )


def clear_checks(spec: ModelSpec) -> None:
    """Drop any check values (Claude must not set them; an old check is stale for a new PDF)."""
    for c in iter_citations(spec):
        c.check = None
