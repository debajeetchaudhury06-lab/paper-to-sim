"""Evaluation harness: how good is the extraction, measured.

Scores each paper in eval/cases.json against hand-checked expectations:
  - extractable flag correct (incl. refusing non-ODE papers)
  - number of state variables
  - the paper's parameter values present among the defaults (any names, 1%)
  - initial conditions (as a multiset)
  - at least N of the spec's own checks against the paper pass
and reports attempts, tokens and time per paper.

Usage (from backend/, venv active):

    # score the specs already saved in papers/ (free, no API)
    python -m scripts.eval

    # run live extraction on every PDF, save the specs, then score (costs tokens)
    python -m scripts.eval --live --model claude-sonnet-5-5

    # repeat live runs to see how stable extraction is
    python -m scripts.eval --live --repeat 3

Results are printed as a table and saved to eval/results/<time>-<label>.{md,json}.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
load_dotenv(BACKEND / ".env")

from app.analysis import analyze  # noqa: E402
from app.citations import verify_citations  # noqa: E402
from app.extractor import ClaudeAPIError, ExtractionError, extract_spec  # noqa: E402
from app.schemas import ModelSpec  # noqa: E402
from app.solver import SimulationError, simulate  # noqa: E402
from app.validation import validate  # noqa: E402

REL_TOL = 0.01


@dataclass
class Criterion:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class CaseResult:
    id: str
    run: int
    criteria: list[Criterion] = field(default_factory=list)
    error: Optional[str] = None
    attempts: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    seconds: Optional[float] = None
    confidence: Optional[str] = None
    n_assumptions: Optional[int] = None
    cites_found: Optional[int] = None  # citations whose quote was found in the PDF text (any page)
    cites_total: Optional[int] = None

    @property
    def score(self) -> tuple[int, int]:
        return sum(c.passed for c in self.criteria), len(self.criteria)

    @property
    def all_passed(self) -> bool:
        return self.error is None and all(c.passed for c in self.criteria)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= REL_TOL * max(abs(b), 1e-12) or abs(a - b) < 1e-9


def score_spec(spec: ModelSpec, expect: dict[str, Any]) -> list[Criterion]:
    out: list[Criterion] = []

    want = expect.get("extractable")
    if want is not None:
        out.append(
            Criterion(
                "extractable" if want else "refuses (not an ODE model)",
                spec.extractable == want,
                "" if spec.extractable == want else f"got extractable={spec.extractable}",
            )
        )
    if not spec.extractable:
        return out  # nothing else to score for a refusal

    if "kind" in expect:
        out.append(Criterion(f"model kind {expect['kind']}", spec.kind == expect["kind"], f"got {spec.kind}"))

    if "n_states" in expect:
        n = len(spec.pde.fields) if spec.kind == "pde1d" and spec.pde else len(spec.state_variables)
        out.append(Criterion(f"{expect['n_states']} state variables", n == expect["n_states"], f"got {n}"))

    defaults = [p.default for p in spec.parameters]
    for v in expect.get("param_values", []):
        hit = next((d for d in defaults if _close(d, v)), None)
        out.append(Criterion(f"parameter value {v:g}", hit is not None, "" if hit is not None else f"defaults {defaults}"))

    if "initial_values" in expect and spec.kind == "ode":
        got = sorted(s.initial_value for s in spec.state_variables)
        want_ic = sorted(expect["initial_values"])
        ok = len(got) == len(want_ic) and all(_close(a, b) for a, b in zip(got, want_ic))
        out.append(Criterion("initial conditions", ok, "" if ok else f"got {got}"))

    if "min_checks_passed" in expect:
        need = expect["min_checks_passed"]
        try:
            r = simulate(spec)
            results = validate(spec, r, analyze(spec, r.params_used, r))
            passed = sum(1 for v in results if v.passed)
            out.append(
                Criterion(f">= {need} paper check(s) pass", passed >= need, f"{passed}/{len(results)} passed")
            )
        except SimulationError as exc:
            out.append(Criterion(f">= {need} paper check(s) pass", False, f"simulation failed: {exc}"))

    return out


def load_cases(path: Path, only: Optional[list[str]]) -> list[dict]:
    cases = json.loads(path.read_text())["cases"]
    return [c for c in cases if not only or c["id"] in only]


def _citation_stats(res: CaseResult, spec: ModelSpec, pdf: Path) -> None:
    """Reported alongside the score, not part of it: a missing quote does not make the model wrong."""
    if not pdf.exists():
        return
    rep = verify_citations(spec.model_copy(deep=True), pdf.read_bytes())
    res.cites_found, res.cites_total = rep.verified + rep.page_corrected, rep.total


def run_saved(case: dict, specs_dir: Path) -> CaseResult:
    res = CaseResult(id=case["id"], run=1)
    path = specs_dir / f"{case['id']}.spec.json"
    if not path.exists():
        res.error = f"no saved spec at {path}"
        return res
    try:
        spec = ModelSpec.model_validate_json(path.read_text())
    except Exception as exc:
        res.error = f"invalid spec: {exc}"
        return res
    res.criteria = score_spec(spec, case["expect"])
    res.confidence = spec.confidence.level.value
    res.n_assumptions = len(spec.assumptions)
    _citation_stats(res, spec, ROOT / case["pdf"])
    return res


def run_live(case: dict, run: int, model: Optional[str], out_dir: Path, client=None) -> CaseResult:
    res = CaseResult(id=case["id"], run=run)
    pdf = ROOT / case["pdf"]
    if not pdf.exists():
        res.error = f"PDF not found: {pdf}"
        return res
    start = time.monotonic()
    try:
        ex = extract_spec(pdf.read_bytes(), client=client, model=model)
    except (ValueError, ClaudeAPIError) as exc:
        res.error = str(exc)
        return res
    except ExtractionError as exc:
        res.error = f"{exc}: {'; '.join(e.splitlines()[0] for e in exc.errors)}"
        res.seconds = time.monotonic() - start
        return res
    res.seconds = time.monotonic() - start
    res.attempts, res.input_tokens, res.output_tokens = ex.attempts, ex.input_tokens, ex.output_tokens
    res.confidence = ex.spec.confidence.level.value
    res.n_assumptions = len(ex.spec.assumptions)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{case['id']}.run{run}.spec.json").write_text(ex.spec.model_dump_json(indent=2))
    res.criteria = score_spec(ex.spec, case["expect"])
    if ex.citations is not None:
        res.cites_found = ex.citations.verified + ex.citations.page_corrected
        res.cites_total = ex.citations.total
    return res


def report(results: list[CaseResult], label: str, live: bool) -> str:
    lines = [f"# Extraction evaluation: {label}", "", f"Generated {datetime.now():%Y-%m-%d %H:%M}", ""]
    head = "| Paper | Run | Score | Result |"
    sep = "|---|---|---|---|"
    if live:
        head += " Attempts | Tokens in/out | Time |"
        sep += "---|---|---|"
    lines += [head + " Confidence | Citations found | Failed criteria |", sep + "---|---|---|"]
    for r in results:
        got, total = r.score
        verdict = "error" if r.error else ("all correct" if r.all_passed else "partial")
        row = f"| {r.id} | {r.run} | {got}/{total} | {verdict} |"
        if live:
            tok = f"{r.input_tokens:,}/{r.output_tokens:,}" if r.input_tokens is not None else "-"
            secs = f"{r.seconds:.0f}s" if r.seconds is not None else "-"
            row += f" {r.attempts or '-'} | {tok} | {secs} |"
        failed = r.error or "; ".join(f"{c.name} ({c.detail})" for c in r.criteria if not c.passed) or "-"
        cites = f"{r.cites_found}/{r.cites_total}" if r.cites_total else "-"
        lines.append(row + f" {r.confidence or '-'} | {cites} | {failed} |")

    crit = [c for r in results for c in r.criteria]
    ok_cases = sum(r.all_passed for r in results)
    lines += [
        "",
        "## Summary",
        "",
        f"- Papers fully correct: **{ok_cases}/{len(results)}**",
        f"- Criteria passed: **{sum(c.passed for c in crit)}/{len(crit)}**"
        + (f" ({100 * sum(c.passed for c in crit) / len(crit):.0f}%)" if crit else ""),
        f"- Errors: {sum(1 for r in results if r.error)}",
    ]
    cited = [r for r in results if r.cites_total]
    if cited:
        found = sum(r.cites_found or 0 for r in cited)
        total = sum(r.cites_total or 0 for r in cited)
        lines.append(f"- Citations found in the PDF text: **{found}/{total}** ({100 * found / total:.0f}%)")
    if live:
        done = [r for r in results if r.input_tokens is not None]
        if done:
            n = len(done)
            lines += [
                f"- Average attempts: {sum(r.attempts or 0 for r in done) / n:.2f}"
                f" (first-try success {sum(1 for r in done if r.attempts == 1)}/{n})",
                f"- Average tokens per paper: {sum(r.input_tokens or 0 for r in done) / n:,.0f} in /"
                f" {sum(r.output_tokens or 0 for r in done) / n:,.0f} out",
                f"- Average time per paper: {sum(r.seconds or 0 for r in done) / n:.0f}s",
            ]
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None, client=None) -> int:
    ap = argparse.ArgumentParser(description="Score extraction against hand-checked expectations")
    ap.add_argument("--cases", type=Path, default=BACKEND / "eval" / "cases.json")
    ap.add_argument("--live", action="store_true", help="run extraction on each PDF (uses the API)")
    ap.add_argument("--model", help="override CLAUDE_MODEL")
    ap.add_argument("--repeat", type=int, default=1, help="live runs per paper")
    ap.add_argument("--specs", type=Path, default=ROOT / "papers", help="folder of saved <id>.spec.json")
    ap.add_argument("--only", nargs="*", help="case ids to run")
    ap.add_argument("--out", type=Path, default=BACKEND / "eval" / "results")
    args = ap.parse_args(argv)

    cases = load_cases(args.cases, args.only)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    import os

    label = f"live {args.model or os.getenv('CLAUDE_MODEL', '?')}" if args.live else f"saved specs in {args.specs.name}/"
    results: list[CaseResult] = []
    for case in cases:
        for run in range(1, (args.repeat if args.live else 1) + 1):
            print(f"{case['id']} run {run} ...", flush=True)
            r = (
                run_live(case, run, args.model, args.out / f"{stamp}-specs", client=client)
                if args.live
                else run_saved(case, args.specs)
            )
            got, total = r.score
            print(f"  {'ERROR ' + r.error if r.error else f'{got}/{total}'}")
            results.append(r)

    md = report(results, label, args.live)
    print("\n" + md)
    args.out.mkdir(parents=True, exist_ok=True)
    slug = "live" if args.live else "saved"
    (args.out / f"{stamp}-{slug}.md").write_text(md)
    (args.out / f"{stamp}-{slug}.json").write_text(
        json.dumps([asdict(r) | {"score": r.score} for r in results], indent=2)
    )
    print(f"saved eval/results/{stamp}-{slug}.md")
    return 0 if all(r.all_passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
