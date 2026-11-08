"""FastAPI entry point."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi import FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from .extractor import MAX_PDF_BYTES, ClaudeAPIError, ExtractionError, extract_spec  # noqa: E402
from .parser import ParseError  # noqa: E402
from .schemas import (  # noqa: E402
    AskRequest,
    AskResponse,
    ExampleInfo,
    ExtractResponse,
    ModelSpec,
    SimulateRequest,
    SimulateResponse,
    TokenUsage,
)
from .solver import SimulationError, cobweb, simulate  # noqa: E402
from .analysis import analyze  # noqa: E402
from .ask import ask  # noqa: E402
from .sanity import run_sanity  # noqa: E402
from .validation import compare_curves, validate  # noqa: E402

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"


def _load_examples() -> dict[str, ModelSpec]:
    """Every *.json in app/examples is a demo spec, keyed by file name."""
    out = {}
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        out[path.stem] = ModelSpec.model_validate_json(path.read_text())
    return out


EXAMPLES = _load_examples()
PENDULUM = EXAMPLES["pendulum"]

app = FastAPI(title="Paper-to-Simulation API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/examples", response_model=list[ExampleInfo])
def list_examples() -> list[ExampleInfo]:
    return [ExampleInfo(id=k, title=v.title, extractable=v.extractable) for k, v in EXAMPLES.items()]


@app.get("/examples/{example_id}", response_model=ModelSpec)
def get_example(example_id: str) -> ModelSpec:
    if example_id not in EXAMPLES:
        raise HTTPException(status_code=404, detail=f"no example '{example_id}'")
    return EXAMPLES[example_id]


# Plain `def` (not async) so FastAPI runs the CPU-bound solve in a threadpool
# instead of blocking the event loop.
@app.post("/simulate", response_model=SimulateResponse)
def run_simulation(req: SimulateRequest) -> SimulateResponse:
    spec = req.spec or PENDULUM
    try:
        result = simulate(spec, params=req.params, initial=req.initial, t_end=req.t_end, n_points=req.n_points)
    except (ParseError, SimulationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    # Stability analysis is cheap (a few dozen small root solves) and depends on
    # the slider values, so it runs with every simulation.
    try:
        analysis = analyze(spec, result.params_used, result)
    except Exception as exc:  # never let analysis break the plot
        analysis = None
        print(f"analysis failed: {exc!r}")

    return SimulateResponse(
        success=result.success,
        message=result.message,
        t=result.t.tolist(),
        states={k: v.tolist() for k, v in result.states.items()},
        params_used=result.params_used,
        initial_used=result.initial_used,
        x=getattr(result, "x", np.array([])).tolist(),
        fields={k: v.tolist() for k, v in getattr(result, "fields", {}).items()},
        validations=validate(spec, result, analysis),
        analysis=analysis,
        curves=compare_curves(spec, result),
        sanity=run_sanity(spec, result, req.params, req.t_end, req.refine_check),
        cobweb=_cobweb(spec, result),
        energy=getattr(result, "energy", np.array([])).tolist(),
        poincare=getattr(result, "poincare", None),
        derived_equations=spec.equations if spec.kind == "hamiltonian" else [],
        events={k: v[:MAX_EVENT_TIMES] for k, v in getattr(result, "events", {}).items()},
    )


MAX_EVENT_TIMES = 2000  # per event, sent to the browser


def _cobweb(spec, result):
    try:
        return cobweb(spec, result)
    except Exception as exc:  # a missing cobweb curve should never break the run
        print(f"cobweb failed: {exc!r}")
        return None


# Also plain `def`: the Claude call blocks for tens of seconds, so it must not
# run on the event loop.
@app.post("/extract", response_model=ExtractResponse)
def run_extraction(file: UploadFile = File(...)) -> ExtractResponse:
    data = file.file.read(MAX_PDF_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="uploaded file is empty")

    try:
        result = extract_spec(data)
    except ValueError as exc:  # not a PDF, too large
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ClaudeAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except ExtractionError as exc:
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "errors": exc.errors}
        ) from None

    return ExtractResponse(
        spec=result.spec,
        attempts=result.attempts,
        model=result.model,
        usage=TokenUsage(input_tokens=result.input_tokens, output_tokens=result.output_tokens),
        warnings=result.warnings,
        attempt_errors=result.attempt_errors,
    )


@app.post("/ask", response_model=AskResponse)
def ask_about_model(req: AskRequest) -> AskResponse:
    # Works for refused papers too: "why can't this be simulated?" is a fair question.
    try:
        res = ask(req.spec, req.question, req.params, req.initial, req.t_end, req.history)
    except ClaudeAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except (ParseError, SimulationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AskResponse(
        answer=res.answer,
        model=res.model,
        usage=TokenUsage(input_tokens=res.input_tokens, output_tokens=res.output_tokens),
    )
