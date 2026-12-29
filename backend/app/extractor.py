"""Send a PDF to Claude and get back a validated ModelSpec.

Flow:
1. PDF goes in as a base64 document block, so Claude reads the real equations,
   tables and captions instead of our own lossy text extraction.
2. One tool, submit_model_spec, whose input schema is generated from the
   Pydantic ModelSpec. Claude is told to answer only by calling it, so the
   reply is JSON in our shape. tool_choice stays "auto": newer models
   (e.g. Sonnet 5.5) reject forced tool use. If Claude answers in text
   instead, that counts as a failed attempt and it is told to call the tool.
3. The tool input is validated with Pydantic and the equations are compiled
   with the Phase 1 safe parser.
4. If that fails, the exact error goes back to Claude as a tool_result and it
   gets one chance to fix it (MAX_ATTEMPTS total).
5. A short smoke-test solve runs on the final spec. A failure there becomes a
   warning, not a retry, because a model that blows up may be correct physics.
6. Every source citation (page, label, quote) is looked up in the PDF's own
   text (citations.py). A citation that is not found is flagged, never
   retried: it says how far to trust that item, not whether the model runs.
"""

from __future__ import annotations

import base64
import copy
import os
from dataclasses import dataclass, field
from typing import Any, Optional

import anthropic

from .citations import clear_checks, verify_citations
from .parser import ParseError
from .prompts import (
    NO_TOOL_PROMPT,
    PATCH_DESCRIPTION,
    PATCH_NAME,
    SYSTEM_PROMPT,
    TOOL_DESCRIPTION,
    TOOL_NAME,
    TRUNCATED,
    USER_PROMPT,
    confirm_prompt,
    repair_prompt,
)
from .provenance import set_strictness
from .repair import MAX_EDITS, SpecError, apply_patch, error_text, find_errors
from .schemas import CitationReport, ModelSpec, clean_paper
from .solver import SimulationError, compile_spec, simulate
from .units import check_units
from .units import summary as unit_summary

MAX_ATTEMPTS = 3  # first try + up to two repairs (bad spec or no tool call)
MAX_PDF_BYTES = 20 * 1024 * 1024  # base64 adds ~33%, API request limit is 32 MB
MAX_TOKENS = 16000  # thinking-by-default models spend part of this before the tool call


class ExtractionError(Exception):
    """Claude kept returning a spec that fails validation."""

    def __init__(self, message: str, errors: list[str]):
        super().__init__(message)
        self.errors = errors


class ClaudeAPIError(Exception):
    """The API call itself failed (auth, rate limit, network, overload)."""


@dataclass
class ExtractionResult:
    spec: ModelSpec
    attempts: int
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    warnings: list[str] = field(default_factory=list)
    attempt_errors: list[str] = field(default_factory=list)
    citations: Optional[CitationReport] = None
    valid_on: int = 1  # the attempt that first gave a valid spec (a later one may only confirm it)


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace $ref/$defs with the referenced schemas inline.

    Keeps the tool schema self-contained and easy for the model to follow.
    """
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                resolved = walk(copy.deepcopy(defs[name]))
                resolved.update({k: walk(v) for k, v in node.items() if k != "$ref"})
                return resolved
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def _strip_app_only(node: Any) -> Any:
    """Remove fields marked x-app-only (e.g. citation.check) so Claude never sees or fills them."""
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            node["properties"] = {k: v for k, v in props.items() if not (isinstance(v, dict) and v.get("x-app-only"))}
            if "required" in node:
                node["required"] = [r for r in node["required"] if r in node["properties"]]
        return {k: _strip_app_only(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_strip_app_only(v) for v in node]
    return node


def tool_definition() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": TOOL_DESCRIPTION,
        "input_schema": _strip_app_only(_inline_refs(ModelSpec.model_json_schema())),
    }


PATCH_TOOL = {
    "name": PATCH_NAME,
    "description": PATCH_DESCRIPTION,
    "input_schema": {
        "type": "object",
        "properties": {
            "edits": {
                "type": "array",
                "maxItems": MAX_EDITS,
                "items": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "e.g. equations[1].rhs or parameters[3]"},
                        "value": {"description": "The new value: text, number, object or list"},
                        "remove": {"type": "boolean", "description": "true to take this entry or field out"},
                    },
                    "required": ["path"],
                },
            }
        },
        "required": ["edits"],
    },
}


def _compile(spec: ModelSpec) -> None:
    """Test-compile. The expressions were parsed already, so this only catches what parsing cannot."""
    if not spec.extractable:
        return
    try:
        if spec.kind == "pde1d":
            from .pde import _compile as compile_pde

            compile_pde(spec)
        elif spec.kind not in ("eigen", "network"):  # their solve in the smoke test exercises the rest
            compile_spec(spec)
    except (ParseError, SimulationError) as exc:
        raise ValueError(error_text([SpecError("(whole spec)", "-", str(exc), "correct it")])) from None


def _check_spec(raw: Any) -> tuple[ModelSpec, list[str]]:
    """Validate and test-compile: the spec and notes on unusable checks. Raises ValueError listing every error."""
    spec, errors, soft = find_errors(raw)
    if spec is None:
        raise ValueError(error_text(errors + soft))
    _compile(spec)
    # A check that cannot be read costs that check, not a retry.
    return spec, [f"a check cannot be used: {e.path}: {e.problem}" for e in soft]


def _solve_problem(spec: ModelSpec) -> Optional[str]:
    """Why the model does not run at its default values, or None."""
    if not spec.extractable:
        return None
    try:
        simulate(spec, n_points=50)
    except SimulationError as exc:
        return str(exc)
    return None


def _spec_warnings(spec: ModelSpec, problem: Optional[str]) -> list[str]:
    if not spec.extractable:
        return []
    # Unit problems are warnings, never a repair retry: labels are often loose while the model is right.
    line = unit_summary(check_units(spec))
    return ([line] if line else []) + ([f"test simulation with default values failed: {problem}"] if problem else [])


def _api_error_detail(exc: anthropic.APIStatusError) -> str:
    """Pull the human-readable reason out of an API error (e.g. low credit balance)."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message") if isinstance(err, dict) else None
        if msg:
            return str(msg)
    try:
        text = exc.response.text
        if text:
            return text
    except Exception:
        pass
    return str(exc)


def check_spec_json(raw: dict[str, Any]) -> tuple[ModelSpec, list[str]]:
    """Validate a spec obtained outside the API (e.g. pasted from Claude.ai).

    Same checks as the live extraction path: schema, safe parse, smoke test.
    Raises ValueError with a readable message if the spec is invalid.
    """
    spec, notes = _check_spec(raw)
    return spec, notes + _spec_warnings(spec, _solve_problem(spec))


def paper_warnings(paper: Any, dropped: int) -> list[str]:
    if paper is not None and dropped:  # a missing summary is explained in the Paper tab, not here
        return [f"{dropped} part{'s' if dropped > 1 else ''} of the paper summary could not be used and were left out"]
    return []


def citation_warnings(report: CitationReport) -> list[str]:
    if report.total == 0:
        return []
    if not report.text_layer:
        return ["the PDF has no text layer (scanned?), so citations could not be checked against it"]
    if report.not_found:
        return [
            f"{report.not_found} of {report.total} citations were not found in the PDF text "
            "(quoted from an equation or figure, or not verbatim); check those items by hand"
        ]
    return []


def _read_reply(response: Any, can_patch: bool) -> tuple[list[Any], Optional[tuple[str, Any]]]:
    """(every tool call, what to act on). Several patch calls in one reply are one patch."""
    calls = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
    specs = [b.input for b in calls if b.name == TOOL_NAME]
    patches = [b.input for b in calls if b.name == PATCH_NAME]
    if specs:
        return calls, (TOOL_NAME, specs[-1])
    if patches and can_patch:
        edits = [p.get("edits") if isinstance(p, dict) else None for p in patches]
        # Anything that is not a list is passed on as it is, and apply_patch says what is wrong with it.
        return calls, (PATCH_NAME, sum(edits, []) if all(isinstance(e, list) for e in edits) else None)
    return calls, None


def extract_spec(
    pdf_bytes: bytes,
    client: Optional[anthropic.Anthropic] = None,
    model: Optional[str] = None,
    cache_instructions: bool = False,
) -> ExtractionResult:
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("file is not a PDF")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError(f"PDF is too large ({len(pdf_bytes) // (1024 * 1024)} MB, max 20 MB)")

    model = model or os.getenv("CLAUDE_MODEL")
    if not model:
        raise ClaudeAPIError("CLAUDE_MODEL is not set in backend/.env")
    if client is None:
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise ClaudeAPIError("ANTHROPIC_API_KEY is not set in backend/.env")
        client = anthropic.Anthropic(timeout=300.0, max_retries=2)

    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode("ascii")
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64},
                },
                {"type": "text", "text": USER_PROMPT},
            ],
        }
    ]
    tool = tool_definition()

    system: Any = SYSTEM_PROMPT
    if cache_instructions:
        # Tools and instructions are the same for every paper. Writing them to the cache costs 25% extra, so it
        # pays only when papers follow each other within minutes: the benchmark, not a single upload.
        system = [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]

    errors: list[str] = []
    in_tok = out_tok = 0
    paper, paper_dropped = None, 0  # the summary survives a rejected spec, so a repair need not repeat it
    raw: Any = None  # the last spec Claude sent, which patches apply to
    fallback: Optional[tuple[ModelSpec, list[str], str]] = None  # valid, but it does not run at its defaults
    valid_on = 0

    def finish(spec: ModelSpec, notes: list[str], problem: Optional[str], attempt: int) -> ExtractionResult:
        spec.paper = paper
        clear_checks(spec)
        report = verify_citations(spec, pdf_bytes)
        set_strictness(spec)
        return ExtractionResult(
            spec=spec,
            attempts=attempt,
            valid_on=valid_on,
            model=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            warnings=notes + _spec_warnings(spec, problem) + citation_warnings(report) + paper_warnings(paper, paper_dropped),
            attempt_errors=errors,
            citations=report,
        )

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=[tool] if raw is None else [tool, PATCH_TOOL],
                # Forced tool_choice ("tool"/"any") is rejected by some models,
                # so leave it on auto and enforce the call ourselves below.
                tool_choice={"type": "auto"},
                messages=messages,
            )
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            if fallback is not None:
                return finish(*fallback, attempt - 1)  # a valid spec is in hand: do not lose it
            if isinstance(exc, anthropic.APIStatusError):
                raise ClaudeAPIError(f"Claude API error {exc.status_code}: {_api_error_detail(exc)}") from None
            raise ClaudeAPIError(f"could not reach Claude API: {exc}") from None

        u = response.usage
        # input_tokens leaves out whatever went through the cache.
        in_tok += u.input_tokens + sum(getattr(u, k, None) or 0 for k in ("cache_read_input_tokens", "cache_creation_input_tokens"))
        out_tok += u.output_tokens
        truncated = getattr(response, "stop_reason", None) == "max_tokens"

        calls, reply = _read_reply(response, can_patch=isinstance(raw, dict))
        if reply is None:
            if fallback is not None:
                return finish(*fallback, attempt)
            reason = getattr(response, "stop_reason", None)
            errors.append(f"attempt {attempt}: Claude answered without calling {TOOL_NAME} (stop_reason={reason})")
            if attempt == MAX_ATTEMPTS:
                break
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": c.id, "is_error": True, "content": NO_TOOL_PROMPT} for c in calls
            ] or NO_TOOL_PROMPT})
            continue

        how, sent = reply
        try:
            if how == PATCH_NAME:
                if fallback is not None and not sent:
                    return finish(*fallback, attempt)  # Claude confirms: the model really does this
                raw = apply_patch(raw, sent)
            else:
                raw = dict(sent) if isinstance(sent, dict) else sent
            if isinstance(raw, dict):
                found, n = clean_paper(raw.pop("paper", None))
                if found is not None:
                    paper, paper_dropped = found, n
            spec, notes = _check_spec(raw)
        except ValueError as exc:
            if fallback is not None:
                return finish(*fallback, attempt)  # the change broke it; keep the version that was valid
            text = TRUNCATED if truncated else str(exc)
            errors.append(f"attempt {attempt}: {text}")
            if attempt == MAX_ATTEMPTS:
                break
            prompt = repair_prompt(text, paper_saved=paper is not None, patch=not truncated and isinstance(raw, dict))
        else:
            valid_on = valid_on or attempt
            problem = _solve_problem(spec)
            if problem is None or attempt == MAX_ATTEMPTS or fallback is not None:
                return finish(spec, notes, problem, attempt)
            # Valid, but it does not run. A sign error does that, and so do some true models: ask once.
            fallback = (spec, notes, problem)
            errors.append(f"attempt {attempt}: valid, but the test run failed: {problem}")
            prompt = confirm_prompt(problem)

        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": [
            # The API wants an answer to every tool call, and the last one is what Claude reads.
            {"type": "tool_result", "tool_use_id": c.id, "is_error": True, "content": prompt if c is calls[-1] else "See below."}
            for c in calls
        ]})

    raise ExtractionError(f"could not get a valid spec after {MAX_ATTEMPTS} attempts", errors)
