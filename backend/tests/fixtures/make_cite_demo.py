"""Regenerate tests/fixtures/cite_demo.pdf (needs reportlab: pip install reportlab).

A short, made-up SIR "paper" written for this project, so it has no copyright
issues and can ship with the repo. It is built to exercise the citation
verifier:
- the journal prints page numbers 347-349 while the file pages are 1-3
- page 2 is set in two columns and one word is hyphenated across a line break
- page 1 uses the "fi" ligature character (U+FB01) in running text
- the spec (cite_demo.spec.json) points one citation at the wrong page and
  paraphrases another, so the UI shows all three badge colours

Run from backend/:  python -m tests.fixtures.make_cite_demo
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

OUT = Path(__file__).with_name("cite_demo.pdf")
W, H = A4
FONT = "Helvetica"
for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",):
    if Path(path).exists():  # a TTF font so the U+FB01 ligature is a real glyph
        pdfmetrics.registerFont(TTFont("DejaVu", path))
        FONT = "DejaVu"


def lines(c: canvas.Canvas, x: float, y: float, text: list[str], size: float = 10.5, lead: float = 14) -> float:
    c.setFont(FONT, size)
    for line in text:
        c.drawString(x, y, line)
        y -= lead
    return y


def header(c: canvas.Canvas, printed_page: int) -> None:
    c.setFont(FONT, 8)
    c.drawString(60, H - 40, "Journal of Toy Epidemics 12 (2026)")
    c.drawRightString(W - 60, H - 40, f"p. {printed_page}")


def main() -> None:
    c = canvas.Canvas(str(OUT), pagesize=A4)

    # ---- file page 1 (printed 347) -------------------------------------------------
    header(c, 347)
    c.setFont(FONT, 15)
    c.drawString(60, H - 80, "A minimal SIR model of a single epidemic wave")
    lines(c, 60, H - 100, ["D. Example, Department of Physics"], size=9)
    y = lines(c, 60, H - 130, [
        "1. Introduction",
        "",
        "We study the classic susceptible-infected-removed model for a closed population.",
        "Births, deaths and migration are neglected over the course of one wave, and the",
        "population is normalised so that the three fractions add up to one.",
        "The model is the simplest one that still \ufb01ts the shape of a typical outbreak.",
        "",
        "2. Model",
        "",
        "The fractions S, I and R evolve according to the system",
    ])
    c.setFont("Times-Italic", 12)
    c.drawString(120, y - 8, "dS/dt = \u2212\u03b2 S I,   dI/dt = \u03b2 S I \u2212 \u03b3 I,   dR/dt = \u03b3 I")
    c.setFont(FONT, 10.5)
    c.drawRightString(W - 60, y - 8, "(1)")
    lines(c, 60, y - 40, [
        "where beta is the transmission rate and gamma is the removal rate. The basic",
        "reproduction number is the ratio of the two rates.",
    ])
    c.showPage()

    # ---- file page 2 (printed 348): two columns ------------------------------------
    header(c, 348)
    lines(c, 60, H - 80, ["3. Parameters and initial state"])
    left = [
        "For the reference run we take a",
        "transmission rate beta = 0.3 per day",
        "and a removal rate gamma = 0.1 per",
        "day, which gives a basic reproduc-",
        "tion number of three.",
        "",
        "These values are typical of a fast",
        "respiratory infection and are used",
        "throughout this note.",
    ]
    right = [
        "At the start of the outbreak one",
        "person in a thousand is infected,",
        "so the initial infected fraction is",
        "0.001 and the susceptible fraction",
        "is 0.999. Nobody has recovered yet.",
        "",
        "Table 1 lists the values used.",
    ]
    lines(c, 60, H - 110, left)
    lines(c, 310, H - 110, right)
    y = lines(c, 60, H - 260, [
        "Table 1. Parameter values of the reference run.",
        "beta    0.3 per day    transmission rate",
        "gamma   0.1 per day    removal rate",
    ], size=9.5)
    c.showPage()

    # ---- file page 3 (printed 349) -------------------------------------------------
    header(c, 349)
    lines(c, 60, H - 80, [
        "4. Results",
        "",
        "Integrating system (1) with these values, the infected fraction rises to a single",
        "peak of 0.301 at t = 38.4 days and then decays.",
        "By the end of the wave the removed fraction reaches 0.941, so about six percent",
        "of the population is never infected.",
        "",
        "Fig. 1. Infected fraction I(t) for the reference run.",
    ])
    c.showPage()
    c.save()
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
