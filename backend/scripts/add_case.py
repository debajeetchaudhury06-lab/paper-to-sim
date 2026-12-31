"""Add a paper to the benchmark. Asks for facts YOU read in the paper.

    python -m scripts.add_case ../papers/x.pdf

Fill it in before you extract the paper with the app. Looking at the result first makes it easy to write
down what the app found instead of what the paper says.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from scripts.eval import BACKEND, ROOT

KINDS = ["ode", "hamiltonian", "network", "dde", "sde", "map", "pde1d", "eigen"]


def number(text: str) -> float:
    m = re.fullmatch(r"\s*([-+]?[\d.]+)\s*/\s*([\d.]+)\s*", text)  # 8/3
    return float(m[1]) / float(m[2]) if m else float(text)


def ask_case(pdf: Path, ask: Callable[[str], str] = input) -> dict[str, Any]:
    def repeat(prompt: str, read: Callable[[str], Any]) -> Any:
        while True:
            try:
                return read(ask(prompt).strip())
            except (ValueError, ZeroDivisionError):
                print("  Not understood, try again.")

    def numbers(text: str) -> list[float]:
        return [number(x) for x in re.split(r"[,;\s]+(?![/])", text) if x] if text else []

    def one_of(options: list[str]) -> Callable[[str], str]:
        def read(text: str) -> str:
            if text.lower() not in options:
                raise ValueError(text)
            return text.lower()

        return read

    case: dict[str, Any] = {"id": re.sub(r"\W+", "_", pdf.stem).strip("_").lower()}
    case["pdf"] = str(pdf.resolve().relative_to(ROOT)) if pdf.resolve().is_relative_to(ROOT) else str(pdf.resolve())
    case["sha256"] = hashlib.sha256(pdf.read_bytes()).hexdigest()
    url = ask("Link where the PDF can be downloaded (Enter to skip): ").strip()
    if url:
        case["url"] = url
    case["read_by"] = "a person"
    works = repeat("Should SpecPhys be able to simulate this paper? (y/n): ", one_of(["y", "n"])) == "y"
    if not works:
        case["expect"] = {"extractable": False}
        case["why"] = ask("Why not? (e.g. purely experimental): ").strip()
        return case
    expect: dict[str, Any] = {"extractable": True, "kind": repeat(f"Kind of model ({', '.join(KINDS)}): ", one_of(KINDS))}
    states = repeat("Number of state variables or fields (Enter to skip): ", lambda s: int(s) if s else None)
    if states:
        expect["n_states"] = states
    values = repeat("Parameter values printed in the paper, separated by spaces (e.g. 10 28 8/3): ", numbers)
    if values:
        expect["param_values"] = values
    if expect["kind"] == "ode":
        start = repeat("Initial values printed in the paper (Enter if not stated): ", numbers)
        if start:
            expect["initial_values"] = start
    print("Now the results the paper prints, such as a peak or a period. Enter an empty name to finish.")
    found = []
    while True:
        what = ask("  What is it (e.g. peak of I): ").strip()
        if not what:
            break
        found.append({"what": what, "value": repeat("  Its value: ", number), "where": ask("  Where (e.g. p. 4, Fig. 2): ").strip()})
    if found:
        expect["printed_numbers"] = found
    case["expect"] = expect
    case["why"] = ask("Anything to note? (Enter to skip): ").strip()
    return case


def save(case: dict[str, Any], path: Path) -> None:
    data = json.loads(path.read_text())
    if any(c["id"] == case["id"] for c in data["cases"]):
        raise SystemExit(f"'{case['id']}' is already in {path.name}. Remove it there first, or rename the PDF.")
    data["cases"].append(case)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def main(argv: Optional[list[str]] = None, ask: Callable[[str], str] = input) -> int:
    ap = argparse.ArgumentParser(description="Add a paper to the benchmark")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--cases", type=Path, default=BACKEND / "eval" / "cases.json")
    args = ap.parse_args(argv)
    if not args.pdf.exists() or not args.pdf.read_bytes().startswith(b"%PDF-"):
        print(f"{args.pdf} is not a PDF.")
        return 2
    case = ask_case(args.pdf, ask)
    save(case, args.cases)
    print(f"Added '{case['id']}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
