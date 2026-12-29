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
from pydantic import ValidationError

from .citations import clear_checks, verify_citations
from .parser import ParseError
from .prompts import NO_TOOL_PROMPT, SYSTEM_PROMPT, TOOL_DESCRIPTION, TOOL_NAME, USER_PROMPT, repair_prompt
from .schemas import CitationReport, ModelSpec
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


def _check_spec(raw: dict[str, Any]) -> ModelSpec:
    """Validate and test-compile. Raises ValueError with a readable message."""
    try:
        spec = ModelSpec.model_validate(raw)
    except ValidationError as exc:
        lines = []
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            lines.append(f"- {loc}: {err['msg']}")
        raise ValueError("schema validation failed:\n" + "\n".join(lines)) from None

    if spec.extractable:
        try:
            if spec.kind == "pde1d":
                from .pde import _compile as compile_pde

                compile_pde(spec)
            elif spec.kind in ("eigen", "network"):
                pass  # coefficients were parsed by the schema; the solve below exercises the rest
            else:
                compile_spec(spec)
        except ParseError as exc:
            raise ValueError(f"equation parsing failed: {exc}") from None
        except SimulationError as exc:
            raise ValueError(str(exc)) from None

    return spec


def _smoke_test(spec: ModelSpec) -> list[str]:
    if not spec.extractable:
        return []
    out = []
    # Unit problems are warnings, never a repair retry: labels are often loose while the model is right.
    line = unit_summary(check_units(spec))
    if line:
        out.append(line)
    try:
        simulate(spec, n_points=50)
    except SimulationError as exc:
        out.append(f"test simulation with default values failed: {exc}")
    return out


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
    spec = _check_spec(raw)
    return spec, _smoke_test(spec)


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


def _find_tool_use(response: Any) -> Any:
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == TOOL_NAME:
            return block
    return None


def extract_spec(
    pdf_bytes: bytes,
    client: Optional[anthropic.Anthropic] = None,
    model: Optional[str] = None,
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

    errors: list[str] = []
    in_tok = out_tok = 0

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                tools=[tool],
                # Forced tool_choice ("tool"/"any") is rejected by some models,
                # so leave it on auto and enforce the call ourselves below.
                tool_choice={"type": "auto"},
                messages=messages,
            )
        except anthropic.APIStatusError as exc:
            raise ClaudeAPIError(f"Claude API error {exc.status_code}: {_api_error_detail(exc)}") from None
        except anthropic.APIConnectionError as exc:
            raise ClaudeAPIError(f"could not reach Claude API: {exc}") from None

        in_tok += response.usage.input_tokens
        out_tok += response.usage.output_tokens

        block = _find_tool_use(response)
        if block is None:
            reason = getattr(response, "stop_reason", None)
            errors.append(f"attempt {attempt}: Claude answered without calling {TOOL_NAME} (stop_reason={reason})")
            if attempt == MAX_ATTEMPTS:
                break
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": NO_TOOL_PROMPT})
            continue
        if getattr(response, "stop_reason", None) == "max_tokens":
            errors.append(f"attempt {attempt}: response hit max_tokens, spec is truncated")
            # A truncated spec will fail validation below anyway; the repair
            # message tells Claude what went wrong.

        try:
            spec = _check_spec(block.input)
        except ValueError as exc:
            errors.append(f"attempt {attempt}: {exc}")
            if attempt == MAX_ATTEMPTS:
                break
            # Feed the error back as the tool result and let Claude fix it.
            messages.append({"role": "assistant", "content": response.content})
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "is_error": True,
                            "content": repair_prompt(str(exc)),
                        }
                    ],
                }
            )
            continue

        clear_checks(spec)
        report = verify_citations(spec, pdf_bytes)
        return ExtractionResult(
            spec=spec,
            attempts=attempt,
            model=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            warnings=_smoke_test(spec) + citation_warnings(report),
            attempt_errors=errors,
            citations=report,
        )

    raise ExtractionError(f"could not get a valid spec after {MAX_ATTEMPTS} attempts", errors)
