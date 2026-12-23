"""Extract a model spec from a paper, or check one you got from Claude.ai.

Usage (from backend/, venv active):

    # Live extraction through the API (needs API credits)
    python -m scripts.extract_cli ../papers/sir_prodanov.pdf

    # Print the prompt to paste into Claude.ai along with the PDF
    python -m scripts.extract_cli --print-chat-prompt > ../papers/chat_prompt.md

    # Check a spec you saved from Claude.ai (no API needed)
    python -m scripts.extract_cli --from-json ../papers/sir_prodanov.spec.json

Both paths run the same validation, safe parsing and a test simulation.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.extractor import (  # noqa: E402
    ClaudeAPIError,
    ExtractionError,
    check_spec_json,
    extract_spec,
    tool_definition,
)
from app.prompts import chat_prompt  # noqa: E402
from app.schemas import ModelSpec  # noqa: E402
from app.solver import SimulationError, simulate  # noqa: E402
from app.validation import validate  # noqa: E402


def load_pasted_json(path: Path) -> dict:
    """Read JSON saved from a chat reply. Tolerates a ```json fence around it."""
    text = path.read_text(encoding="utf-8").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    return json.loads(text)


def print_summary(spec: ModelSpec, warnings: list[str]) -> None:
    print(f"title: {spec.title}")
    print(f"confidence: {spec.confidence.level.value} ({spec.confidence.note})")

    if not spec.extractable:
        print(f"\nNOT EXTRACTABLE: {spec.not_extractable_reason}")
        return

    if spec.kind == "pde1d" and spec.pde:
        p = spec.pde
        print(f"\nPDE on {p.space_var} in [{p.x_min}, {p.x_max}], {p.n_grid} grid points")
        for f in p.fields:
            print(f"  field {f.name} [{f.units}]  {f.description}")
            print(f"    initial: {f.name}({p.space_var},0) = {f.initial}")
            print(f"    left: {f.left.type} {f.left.value}   right: {f.right.type} {f.right.value}")
        for e in p.equations:
            print(f"  d{e.field}/d{spec.independent_var} = {e.rhs}")

    print("\nstates:" if spec.kind != "pde1d" else "")
    for s in spec.state_variables:
        print(f"  {s.name} = {s.initial_value} [{s.units}]  {s.description}")
    print("parameters:")
    for p in spec.parameters:
        print(f"  {p.name} = {p.default} in [{p.min}, {p.max}] [{p.units}]  {p.description}")
    print("equations:")
    n = spec.independent_var
    if spec.kind == "eigen" and spec.eigen:
        e = spec.eigen
        term = lambda ts: " + ".join(f"({t.coef}) {e.function}{chr(39) * t.order if t.order < 4 else '\'\'\'\''}" for t in ts)  # noqa: E731
        print(f"  {term(e.A)} = {e.eigenvalue_name} [{term(e.B)}]  on [{e.x_min}, {e.x_max}]")
        print(f"  boundaries: {e.left.type} / {e.right.type}; {e.points()} points; {e.n_modes} modes")
    if spec.kind == "hamiltonian" and spec.hamiltonian:
        print(f"  H = {spec.hamiltonian.H}")
        print("  pairs: " + ", ".join(f"({pr.q}, {pr.p})" for pr in spec.hamiltonian.pairs))
        print("  derived equations of motion:")
    for e in spec.equations:
        print(f"  {e.state}[{n}+1] = {e.rhs}" if spec.kind == "map" else f"  d{e.state}/d{n} = {e.rhs}")
    for h in spec.history:
        print(f"  history {h.state}(t <= t0) = {h.rhs}")
    for z in spec.noise:
        print(f"  noise on {z.state}: {z.rhs} dW")
    if spec.ensemble:
        print(f"  ensemble: {spec.ensemble.paths} paths, seed {spec.ensemble.seed}, {spec.ensemble.substeps} substeps")
    for tc in spec.threshold_checks:
        print(f"  threshold: {tc.quantity}: {tc.parameter} in {tc.search_range}, {tc.measure.metric.value} crosses "
              f"{tc.crosses:g}; paper {tc.expected_value:g}")
    for ev in spec.events:
        resets = ", ".join(f"{x.state} -> {x.value}" for x in ev.reset) or "record only"
        print(f"  event {ev.name}: {ev.condition} crosses 0 ({ev.direction}); {resets}{' [terminal]' if ev.terminal else ''}")
    if spec.time_span is None:
        pass  # eigen models have no time
    elif spec.kind == "map":
        print(f"iterations: {spec.time_span.t_start:g} to {spec.time_span.t_end:g}")
    else:
        print(f"time: {spec.time_span.t_start} to {spec.time_span.t_end}, {spec.time_span.n_points} points")
    print("assumptions:")
    for a in spec.assumptions:
        print(f"  - {a.target}: {a.value}  ({a.reason})")
    if spec.validation_targets:
        for vt in spec.validation_targets:
            reason = f" [reason: {vt.tolerance_reason}]" if vt.tolerance_reason else ""
            print(
                f"validation target: {vt.quantity} = {vt.expected_value} {vt.units} "
                f"(tol {vt.tolerance}){reason} @ {vt.location_in_paper}"
            )
    else:
        print("validation targets: none")

    for w in warnings:
        print(f"WARNING: {w}")

    if spec.extractable:
        from app.units import check_units

        rep = check_units(spec)
        t_note = f", time in {rep.time_units}{' (inferred)' if rep.time_units_inferred else ''}" if rep.time_units else ""
        print(f"\nunits: {rep.status}, {rep.checked} comparisons checked, {rep.unchecked} skipped{t_note}")
        for i in rep.issues:
            if i.severity != "info":
                print(f"  {i.severity.upper():10s} {i.where}: {i.message}")

    try:
        sim = simulate(spec)
        print("\nsimulation OK, final values:")
        for name, arr in sim.states.items():
            print(f"  {name}(t_end) = {arr[-1]:.6g}   max = {arr.max():.6g}")
        for name, arr in getattr(sim, "fields", {}).items():
            print(f"  {name}: final profile range [{arr[-1].min():.6g}, {arr[-1].max():.6g}], overall max {arr.max():.6g}")
        results = validate(spec, sim)
        if not results:
            print("\nvalidation: no targets")
        else:
            passed = sum(1 for v in results if v.passed)
            print(f"\nvalidation: {passed} of {len(results)} match the paper")
        events_of = {vt.quantity: vt.event for vt in spec.validation_targets}
        for v in results:
            if not v.checkable:
                print(f"  NOT CHECKED  {v.quantity}: {v.note}")
            else:
                verdict = "PASS" if v.passed else "FAIL"
                print(
                    f"  {verdict}  {v.metric}({v.expression or events_of.get(v.quantity) or ''}) = {v.computed:.6g}, paper {v.expected:.6g}, "
                    f"{v.error_kind} error {v.error:.2%} (tol {v.tolerance:.2%})"
                )
    except SimulationError as exc:
        print(f"\nsimulation failed: {exc}")


def run_from_json(path: Path) -> int:
    try:
        raw = load_pasted_json(path)
    except json.JSONDecodeError as exc:
        print(f"INVALID JSON in {path.name}: {exc}")
        print("Make sure you copied the whole code block from the chat reply.")
        return 2
    try:
        spec, warnings = check_spec_json(raw)
    except ValueError as exc:
        print(f"SPEC REJECTED:\n{exc}")
        print("\nPaste this error back into the Claude.ai chat and ask it to fix the spec.")
        return 2

    # Rewrite the file as clean, validated JSON (drops any ``` fence).
    path.write_text(spec.model_dump_json(indent=2))
    print(f"spec OK: {path}\n")
    print_summary(spec, warnings)
    return 0


def run_live(pdf: Path, model: str | None) -> int:
    print(f"Extracting from {pdf.name} ... (this can take 30-90 s)")
    try:
        res = extract_spec(pdf.read_bytes(), model=model)
    except (ValueError, ClaudeAPIError) as exc:
        print(f"ERROR: {exc}")
        return 1
    except ExtractionError as exc:
        print(f"EXTRACTION FAILED: {exc}")
        for e in exc.errors:
            print(e)
        return 2

    # Save first, but never lose a paid extraction to a file problem.
    out = save_spec(pdf.with_suffix(".spec.json"), res.spec.model_dump_json(indent=2))

    print(f"\nmodel: {res.model} | attempts: {res.attempts} | tokens in/out: {res.input_tokens}/{res.output_tokens}")
    for err in res.attempt_errors:
        print(f"  fixed after: {err.splitlines()[0]}")
    print_summary(res.spec, res.warnings)
    print(f"\nsaved: {out}" if out else "\nNOT SAVED: see the message above; the spec JSON is printed below.")
    if not out:
        print(res.spec.model_dump_json(indent=2))
    return 0


def save_spec(path: Path, text: str) -> Path | None:
    """Write the spec; on failure try a .recovered.json next to it, then give up gracefully."""
    for target in (path, path.with_name(path.name.replace(".spec.json", ".spec.recovered.json"))):
        try:
            target.write_text(text)
            if target != path:
                print(f"could not write {path.name}, saved to {target.name} instead")
            return target
        except OSError as exc:
            print(f"could not write {target}: {exc}")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract or check an ODE model spec")
    ap.add_argument("pdf", type=Path, nargs="?", help="paper PDF for live extraction")
    ap.add_argument("--model", help="override CLAUDE_MODEL for this run")
    ap.add_argument("--from-json", type=Path, metavar="SPEC", help="check a spec saved from Claude.ai")
    ap.add_argument("--print-chat-prompt", action="store_true", help="print the Claude.ai extraction prompt")
    args = ap.parse_args()

    if args.print_chat_prompt:
        print(chat_prompt(tool_definition()["input_schema"]))
        return 0
    if args.from_json:
        if not args.from_json.is_file():
            print(f"no such file: {args.from_json}")
            return 1
        return run_from_json(args.from_json)
    if args.pdf:
        if not args.pdf.is_file():
            print(f"no such file: {args.pdf}")
            return 1
        return run_live(args.pdf, args.model)

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
