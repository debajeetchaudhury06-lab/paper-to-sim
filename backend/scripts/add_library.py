"""Put a paper into the library on the home page, after YOU compared the model with the paper.

    python -m scripts.add_library FILE.specphys.json ../papers/x.pdf --url https://arxiv.org/abs/...
    python -m scripts.add_library --list

FILE comes from the "Save file" button. The script checks the model and the quotes against the PDF, runs it, shows
what to compare, and asks. One "no" and nothing is written. A check may fail: say why in the note.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.analysis import analyze  # noqa: E402
from app.chaos import assess  # noqa: E402
from app.citations import verify_citations  # noqa: E402
from app.library import LIBRARY_DIR, LibraryPaper, load_library  # noqa: E402
from app.schemas import ModelSpec, ValidationResult  # noqa: E402
from app.solver import SimulationError, simulate  # noqa: E402
from app.validation import compare_curves, validate  # noqa: E402


def score(spec: ModelSpec) -> tuple[int, int, list[ValidationResult]]:
    """As the app counts it at the paper's values, without threshold checks (they run on request)."""
    if not spec.extractable:
        return 0, 0, []
    r = simulate(spec)
    chaos = assess(spec, r)
    checks = validate(spec, r, analyze(spec, r.params_used, r), chaos)
    counted = [c.passed if c.checkable else None for c in checks if c.counted]
    counted += [c.passed if c.checkable else None for c in compare_curves(spec, r, chaos) if c.is_check]
    return sum(x is True for x in counted), len(counted), checks


def show(spec: ModelSpec, checks: list[ValidationResult]) -> None:
    print(f"\n{spec.title}\n")
    if not spec.extractable:
        print(f"Refused: {spec.not_extractable_reason}")
        return
    print("Equations")
    if spec.hamiltonian is not None:
        print(f"  H = {spec.hamiltonian.expression}")
    for e in spec.equations:
        print(f"  {e.state}: {e.rhs}")
    for part in (spec.pde, spec.network, spec.eigen):
        if part is not None:
            print("  " + json.dumps(part.model_dump(mode="json", exclude_none=True), ensure_ascii=False)[:1500])
    print("Parameters")
    for p in spec.parameters:
        print(f"  {p.name} = {p.default:g} {p.units}   ({p.description})")
    if spec.state_variables:
        print("Starting values")
        for s in spec.state_variables:
            print(f"  {s.name} = {s.initial_value:g} {s.units}")
    if checks:
        print("Checks")
    for c in checks:
        got = "not measured" if c.computed is None else f"{c.computed:.6g}"
        mark = "not counted" if not c.counted else "ok" if c.passed else "FAILS" if c.passed is False else "not checkable"
        print(f"  {c.quantity}: paper {c.expected:g}, simulation {got} {c.units}   [{mark}; {c.level or 'no source'}]")


QUESTIONS = (
    "Is every equation the same as in the paper, sign by sign",
    "Is every parameter and starting value the same as in the paper",
    "Does the paper print every expected value used in the checks",
)
REFUSED = ("Have you read the paper, and is it right that there is no model to simulate",)


def main(argv: Optional[list[str]] = None, ask: Callable[[str], str] = input, folder: Path = LIBRARY_DIR) -> int:
    ap = argparse.ArgumentParser(description="Add a checked paper to the library")
    ap.add_argument("file", type=Path, nargs="?")
    ap.add_argument("pdf", type=Path, nargs="?")
    ap.add_argument("--url", help="link to the paper, for example its arXiv page")
    ap.add_argument("--id", help="short name; default: from the title")
    ap.add_argument("--replace", action="store_true", help="overwrite an entry with the same name")
    ap.add_argument("--list", action="store_true", help="show what is in the library")
    args = ap.parse_args(argv)

    if args.list:
        for k, p in load_library(folder).items():
            print(f"{k}: {p.passed}/{p.total}, checked by {p.checked_by} on {p.checked_on}")
        return 0
    if not (args.file and args.pdf and args.url):
        ap.error("give the saved file, the PDF and --url")

    try:
        saved = json.loads(args.file.read_text())
        if saved.get("format") != "specphys-bundle":
            print(f"{args.file.name} was not made with the Save file button.")
            return 2
        spec = ModelSpec.model_validate(saved["spec"])
        original = ModelSpec.model_validate(saved["original"]) if saved.get("original") else None
        pdf = args.pdf.read_bytes()
    except (OSError, ValueError, KeyError) as exc:
        print(f"Cannot read the input: {exc}")
        return 2
    if not pdf.startswith(b"%PDF-"):
        print(f"{args.pdf.name} is not a PDF.")
        return 2
    sha = hashlib.sha256(pdf).hexdigest()
    was = (saved.get("paper") or {}).get("sha256")
    if was and was != sha:
        print(f"{args.pdf.name} is not the PDF this model was read from. Use the same file.")
        return 2

    name = args.id or re.sub(r"[^a-z0-9]+", "_", spec.title.lower()).strip("_")[:40].strip("_")
    if not re.fullmatch(r"[a-z0-9_]{1,60}", name):
        print("The name may hold only a-z, 0-9 and _. Give one with --id.")
        return 2
    path = folder / f"{name}.json"
    if path.exists() and not args.replace:
        print(f"'{name}' is already in the library. Use --replace, or another --id.")
        return 2

    report = verify_citations(spec, pdf)
    if original is not None:
        verify_citations(original, pdf)
    try:
        passed, total, checks = score(spec)
    except SimulationError as exc:
        print(f"The model does not run: {exc}")
        return 1
    show(spec, checks)
    if original is not None:
        print("\nThis model was changed after the extraction. The library will say so.")
    print(f"\nQuotes found in the PDF: {report.verified + report.page_corrected} of {report.total}. Score: {passed}/{total}\n")

    for q in QUESTIONS if spec.extractable else REFUSED:
        if ask(f"{q}? (yes/no): ").strip().lower() not in ("y", "yes"):
            print("Not added. Fix it in the Edit tab, save the file again, and rerun this.")
            return 1
    who = ask("Your name, shown on the site: ").strip()
    note = ask("Anything a reader should know, such as why a check fails? (Enter to skip): ").strip()
    try:
        entry = LibraryPaper(
            spec=spec, original=original, pins=saved.get("pins") or [], url=args.url, paper_sha256=sha, checked_by=who,
            checked_on=dt.date.today().isoformat(), note=note, model=(saved.get("extraction") or {}).get("model"), passed=passed, total=total,
        )
    except ValueError as exc:
        print(f"Not added: {exc}")
        return 1
    folder.mkdir(exist_ok=True)
    path.write_text(json.dumps(entry.model_dump(mode="json"), indent=1, ensure_ascii=False) + "\n")
    print(f"Added '{name}'. Commit and deploy to put it on the site.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
