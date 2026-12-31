"""Benchmark: how good is the extraction, measured.

Compares each paper in eval/cases.json with facts a person read in the paper:
  - the model kind, or that the paper must be refused
  - the number of states, parameter values (1%), initial values
  - numbers the paper prints that the spec should pick up as checks
and reports the rates listed in METRICS, with 95% intervals.

Usage (from backend/, venv active):

    python -m scripts.eval                     # score the specs saved in papers/ (free, no API)
    python -m scripts.eval --check             # are the cases complete, and is every PDF there? (free)
    python -m scripts.eval --live              # extract every PDF, then score (costs tokens)
    python -m scripts.eval --live --repeat 3   # how stable extraction is
    python -m scripts.fetch_papers             # download the PDFs that have a link
    python -m scripts.add_case ../papers/x.pdf # add a paper: asks for the facts you read in it

Results are printed and saved to eval/results/<time>-<label>.{md,json}.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
import time
import traceback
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
from app.chaos import assess  # noqa: E402
from app.sanity import run_sanity  # noqa: E402
from app.solver import SimulationError, simulate  # noqa: E402
from app.units import check_units  # noqa: E402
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
    read_by_ai: bool = False
    attempts: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    seconds: Optional[float] = None
    confidence: Optional[str] = None
    n_assumptions: Optional[int] = None
    cites_found: Optional[int] = None  # citations whose quote was found in the PDF text (any page)
    cites_total: Optional[int] = None
    # The facts behind the rates in the summary. None: does not apply to this paper.
    should_work: Optional[bool] = None
    kind: Optional[str] = None  # what the paper should give
    accepted: Optional[bool] = None  # the spec claims a model
    valid_on: Optional[int] = None  # live: attempt that first gave a valid spec; 0 if none did
    kind_ok: Optional[bool] = None
    params: Optional[tuple[int, int]] = None  # hand-listed values found, listed
    numbers: Optional[tuple[int, int]] = None  # printed numbers the spec picked up as checks, listed
    checks: Optional[tuple[int, int]] = None  # the spec's own checks passed, checkable
    units_ok: Optional[bool] = None
    sanity: Optional[tuple[int, int]] = None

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
            results = validate(spec, r, analyze(spec, r.params_used, r), assess(spec, r))
            passed = sum(1 for v in results if v.passed)
            out.append(
                Criterion(f">= {need} paper check(s) pass", passed >= need, f"{passed}/{len(results)} passed")
            )
        except SimulationError as exc:
            out.append(Criterion(f">= {need} paper check(s) pass", False, f"simulation failed: {exc}"))

    return out


def model_facts(res: CaseResult, spec: ModelSpec, expect: dict[str, Any]) -> None:
    """Fill in what the summary counts. Never raises: a model that does not run counts as failed checks."""
    res.accepted = spec.extractable
    if not res.should_work or not spec.extractable:
        return
    if "kind" in expect:
        # A mechanical system may be written with H or with its equations; both are right.
        same = {"ode", "hamiltonian"}
        res.kind_ok = spec.kind == expect["kind"] or {spec.kind, expect["kind"]} == same
    if expect.get("param_values"):
        have = [p.default for p in spec.parameters]
        res.params = sum(any(_close(d, v) for d in have) for v in expect["param_values"]), len(expect["param_values"])
    if expect.get("printed_numbers"):
        listed = [t.expected_value for t in [*spec.validation_targets, *spec.threshold_checks] if t.expected_value is not None]
        want = [n["value"] for n in expect["printed_numbers"]]
        res.numbers = sum(any(_close(d, v) for d in listed) for v in want), len(want)
    res.units_ok = not any(i.severity in ("mismatch", "conversion") for i in check_units(spec).issues)
    try:
        r = simulate(spec)
        done = [v for v in validate(spec, r, analyze(spec, r.params_used, r), assess(spec, r)) if v.checkable and v.counted]
        res.checks = sum(bool(v.passed) for v in done), len(done)
        sane = [s for s in run_sanity(spec, r, {}, None, False) if s.passed is not None]
        res.sanity = sum(bool(s.passed) for s in sane), len(sane)
    except SimulationError:
        res.checks = 0, len(spec.validation_targets)


def wilson(hits: int, n: int) -> tuple[float, float]:
    """95% interval for a rate. Honest for small n: 0 of 10 still allows a true rate up to 28%."""
    if n == 0:
        return 0.0, 1.0
    z, p = 1.96, hits / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / (1 + z * z / n)), min(1.0, (mid + half) / (1 + z * z / n))


def rates(results: list[CaseResult], live: bool) -> list[tuple[str, int, int]]:
    """(metric, hits, out of) over all runs."""
    good = [r for r in results if r.should_work is True]
    bad = [r for r in results if r.should_work is False]

    def pairs(name: str) -> tuple[int, int]:
        got = [getattr(r, name) for r in good if getattr(r, name) is not None]
        return sum(g[0] for g in got), sum(g[1] for g in got)

    def flags(name: str) -> tuple[int, int]:
        got = [getattr(r, name) for r in good if getattr(r, name) is not None]
        return sum(got), len(got)

    out = []
    if live:
        tried = [r for r in results if r.valid_on is not None]
        out += [("Valid on the first try", sum(r.valid_on == 1 for r in tried), len(tried)),
                ("Valid within three tries", sum(r.valid_on > 0 for r in tried), len(tried))]
    cited = [r for r in results if r.cites_total]
    out += [
        ("Right kind of model", *flags("kind_ok")),
        ("Expected parameter values found", *pairs("params")),
        ("Printed numbers picked up as checks", *pairs("numbers")),
        ("Checks against the paper passed", *pairs("checks")),
        ("Units consistent", *flags("units_ok")),
        ("Conservation and sign checks passed", *pairs("sanity")),
        ("Quotes found in the PDF", sum(r.cites_found or 0 for r in cited), sum(r.cites_total or 0 for r in cited)),
        ("Good papers wrongly refused", sum(r.accepted is False for r in good), sum(r.accepted is not None for r in good)),
        ("Unusable papers wrongly accepted", sum(r.accepted is True for r in bad), sum(r.accepted is not None for r in bad)),
    ]
    return out


def check_cases(cases: list[dict]) -> list[str]:
    """What is missing before a live run means anything."""
    out = []
    for c in cases:
        e, pdf = c["expect"], ROOT / c["pdf"]
        if not pdf.exists():
            out.append(f"{c['id']}: no PDF at {c['pdf']}" + (f" (download: {c['url']})" if c.get("url") else ""))
        elif c.get("sha256") and hashlib.sha256(pdf.read_bytes()).hexdigest() != c["sha256"]:
            out.append(f"{c['id']}: the PDF is not the version the facts were read from")
        if e.get("extractable") and not (e.get("printed_numbers") or e.get("param_values")):
            out.append(f"{c['id']}: no expected number listed, so only the structure is scored")
    return out


def load_cases(path: Path, only: Optional[list[str]]) -> list[dict]:
    cases = json.loads(path.read_text())["cases"]
    other = path.with_name("cases_ai.json")
    if path.name == "cases.json" and other.exists():
        # A person's reading always replaces Claude's reading of the same paper.
        known = {c["id"] for c in cases}
        cases += [c for c in json.loads(other.read_text())["cases"] if c["id"] not in known]
    return [c for c in cases if not only or c["id"] in only]


def _citation_stats(res: CaseResult, spec: ModelSpec, pdf: Path) -> None:
    """Reported alongside the score, not part of it: a missing quote does not make the model wrong."""
    if not pdf.exists():
        return
    rep = verify_citations(spec.model_copy(deep=True), pdf.read_bytes())
    res.cites_found, res.cites_total = rep.verified + rep.page_corrected, rep.total


def run_saved(case: dict, specs_dir: Path) -> CaseResult:
    res = CaseResult(id=case["id"], run=1, should_work=case["expect"].get("extractable"), kind=case["expect"].get("kind"))
    path = specs_dir / f"{case['id']}.spec.json"
    if not path.exists():
        res.error = f"no saved spec at {path}"
        return res
    return guarded(res, lambda: _score_file(res, case, path))


def _score_file(res: CaseResult, case: dict, path: Path) -> CaseResult:
    try:
        spec = ModelSpec.model_validate_json(path.read_text())
    except Exception as exc:
        res.error = f"invalid spec: {exc}"
        return res
    res.criteria = score_spec(spec, case["expect"])
    model_facts(res, spec, case["expect"])
    res.confidence = spec.confidence.level.value
    res.n_assumptions = len(spec.assumptions)
    _citation_stats(res, spec, ROOT / case["pdf"])
    return res


def run_live(case: dict, run: int, model: Optional[str], out_dir: Path, client=None) -> CaseResult:
    res = CaseResult(id=case["id"], run=run, should_work=case["expect"].get("extractable"), kind=case["expect"].get("kind"))
    pdf = ROOT / case["pdf"]
    if not pdf.exists():
        res.error = f"PDF not found: {pdf}"
        return res
    start = time.monotonic()
    try:
        ex = extract_spec(pdf.read_bytes(), client=client, model=model, cache_instructions=True)
    except (ValueError, ClaudeAPIError) as exc:
        res.error = str(exc)  # says nothing about the paper, so it is not kept for --rescore
        return res
    except ExtractionError as exc:
        res.error = f"{exc}: {'; '.join(e.splitlines()[0] for e in exc.errors)}"
        res.seconds, res.valid_on = time.monotonic() - start, 0
        save_meta(res, out_dir, model or os.getenv("CLAUDE_MODEL"))
        return res
    res.seconds = time.monotonic() - start
    res.valid_on = ex.valid_on
    res.attempts, res.input_tokens, res.output_tokens = ex.attempts, ex.input_tokens, ex.output_tokens
    res.confidence = ex.spec.confidence.level.value
    res.n_assumptions = len(ex.spec.assumptions)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{case['id']}.run{run}.spec.json").write_text(ex.spec.model_dump_json(indent=2))
    save_meta(res, out_dir, model or os.getenv("CLAUDE_MODEL"))

    def score() -> CaseResult:
        res.criteria = score_spec(ex.spec, case["expect"])
        model_facts(res, ex.spec, case["expect"])
        return res

    guarded(res, score)
    if ex.citations is not None:
        res.cites_found = ex.citations.verified + ex.citations.page_corrected
        res.cites_total = ex.citations.total
    return res


META = ("error", "attempts", "input_tokens", "output_tokens", "seconds", "valid_on")


def save_meta(res: CaseResult, out_dir: Path, model: Optional[str]) -> None:
    """Written right after each paper, so a crash or Ctrl+C later loses nothing that was paid for."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data = {k: getattr(res, k) for k in META} | {"model": model}
    (out_dir / f"{res.id}.run{res.run}.meta.json").write_text(json.dumps(data, indent=2))


def saved_runs(case_id: str, out: Path) -> dict[str, dict[int, dict]]:
    """{stamp: {run: facts}} of every saved live run of one paper, failed extractions included."""
    runs: dict[str, dict[int, dict]] = {}

    def slot(stamp: str, run: int) -> dict:
        return runs.setdefault(stamp, {}).setdefault(run, {})

    for f in out.glob("*-live.json"):  # reports of finished runs, also from before the meta files existed
        for r in json.loads(f.read_text()):
            if r["id"] == case_id and (r.get("valid_on") == 0 or r.get("input_tokens")):
                slot(f.name.removesuffix("-live.json"), r["run"]).update({k: r.get(k) for k in META if k != "error"})
                if r.get("valid_on") == 0:
                    slot(f.name.removesuffix("-live.json"), r["run"])["error"] = r["error"]
    for f in out.glob(f"*-specs/{case_id}.run*.json"):
        run, what = f.name.removeprefix(f"{case_id}.run").split(".")[:2]
        here = slot(f.parent.name.removesuffix("-specs"), int(run))
        here.update(json.loads(f.read_text()) if what == "meta" else {"spec": f})
    return runs


def rescore(case: dict, out: Path) -> tuple[list[CaseResult], str, int]:
    """Score the newest live run of a paper again, without the API. Also its stamp and how many older runs there are."""
    runs = saved_runs(case["id"], out)
    if not runs:
        return [], "", 0
    stamp = max(runs)
    results = []
    for run, facts in sorted(runs[stamp].items()):
        res = CaseResult(id=case["id"], run=run, should_work=case["expect"].get("extractable"), kind=case["expect"].get("kind"))
        if "spec" in facts:
            res = guarded(res, lambda: _score_file(res, case, facts["spec"]))
        for k in META:
            if k != "error" and facts.get(k) is not None:
                setattr(res, k, facts[k])
        if "spec" not in facts:
            res.error = facts.get("error") or "no model was saved"
        results.append(res)
    return results, stamp, sum(len(r) for s, r in runs.items() if s != stamp)


def guarded(res: CaseResult, work) -> CaseResult:
    """A crash in the app is a failure of this paper, not the end of the whole run."""
    try:
        return work()
    except Exception as exc:
        traceback.print_exc()
        res.error = f"the app crashed: {type(exc).__name__}: {exc}"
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
    lines += ["", "## Rates", "", "| Measure | Result | Rate | 95% interval |", "|---|---|---|---|"]
    for name, hits, n in rates(results, live):
        if n:
            lo, hi = wilson(hits, n)
            lines.append(f"| {name} | {hits}/{n} | {100 * hits / n:.0f}% | {100 * lo:.0f} to {100 * hi:.0f}% |")
        else:
            lines.append(f"| {name} | - | - | no data |")
    kinds: dict[str, int] = {}
    for r in results:
        k = "should be refused" if r.should_work is False else (r.kind or "kind not given")
        kinds[k] = kinds.get(k, 0) + (r.run == 1)
    ai = sum(r.read_by_ai and r.run == 1 for r in results)
    lines += ["", "Papers: " + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())) + "."]
    if ai:
        lines += ["", f"For {ai} of these {len({r.id for r in results})} papers the expected values were read by Claude (AI), not by a person. "
                  "Claude also does the extraction, so a mistake it makes both times is not caught."]
    lines += ["",
              "Values from one paper are not independent, so the intervals for values and quotes are too narrow."]
    if live:
        lines += ["", "## Cost", ""]
    cited = [r for r in results if r.cites_total]
    if cited and live:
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
                f"- Tokens per paper, in + out: median {statistics.median((r.input_tokens or 0) + (r.output_tokens or 0) for r in done):,.0f},"
                f" largest {max((r.input_tokens or 0) + (r.output_tokens or 0) for r in done):,}",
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
    ap.add_argument("--all", action="store_true", help="with --live: count papers without a PDF as errors")
    ap.add_argument("--rescore", action="store_true", help="score the newest saved live run of each paper again (free, no API)")
    ap.add_argument("--check", action="store_true", help="only report what is missing in the cases")
    args = ap.parse_args(argv)

    cases = load_cases(args.cases, args.only)
    if args.live and not args.all:
        gone = [c["id"] for c in cases if not (ROOT / c["pdf"]).exists()]
        if gone:
            print(f"Skipped, no PDF: {', '.join(gone)}")
        cases = [c for c in cases if c["id"] not in gone]
    if args.check:
        missing = check_cases(cases)
        good = sum(bool(c["expect"].get("extractable")) for c in cases)
        print("\n".join(missing) or "Every case is complete.")
        print(f"\n{len(cases)} papers: {good} that should work, {len(cases) - good} that should be refused.")
        return 1 if missing else 0
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = f"live {args.model or os.getenv('CLAUDE_MODEL', '?')}" if args.live else f"saved specs in {args.specs.name}/"
    results: list[CaseResult] = []
    notes: list[str] = []
    if args.rescore:
        args.live, label = True, "saved live runs, scored again"
        never = []
        for case in cases:
            got, when, older = rescore(case, args.out)
            for r in got:
                r.read_by_ai = "Claude" in case.get("read_by", "")
            results += got
            if not got:
                never.append(case["id"])
            else:
                notes.append(f"- {case['id']}: run of {when}" + (f" ({older} older, not counted)" if older else ""))
        if never:
            notes.append(f"- Not run yet: {', '.join(never)}")
        cases = []
    for case in cases:
        for run in range(1, (args.repeat if args.live else 1) + 1):
            print(f"{case['id']} run {run} ...", flush=True)
            r = (
                run_live(case, run, args.model, args.out / f"{stamp}-specs", client=client)
                if args.live
                else run_saved(case, args.specs)
            )
            r.read_by_ai = "Claude" in case.get("read_by", "")
            got, total = r.score
            print(f"  {'ERROR ' + r.error if r.error else f'{got}/{total}'}")
            results.append(r)

    md = report(results, label, args.live)
    if notes:
        md += "\n## Which runs\n\n" + "\n".join(notes) + "\n"
    print("\n" + md)
    args.out.mkdir(parents=True, exist_ok=True)
    slug = "rescore" if args.rescore else "live" if args.live else "saved"
    (args.out / f"{stamp}-{slug}.md").write_text(md)
    (args.out / f"{stamp}-{slug}.json").write_text(
        json.dumps([asdict(r) | {"score": r.score} for r in results], indent=2)
    )
    print(f"saved eval/results/{stamp}-{slug}.md")
    return 0 if all(r.all_passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
