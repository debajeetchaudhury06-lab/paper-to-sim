"""FastAPI entry point."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi import FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from .extractor import MAX_PDF_BYTES, ClaudeAPIError, ExtractionError, extract_spec  # noqa: E402
from .parser import ParseError  # noqa: E402
from .schemas import (  # noqa: E402
    ExtractResponse,
    ModelSpec,
    SimulateRequest,
    SimulateResponse,
    TokenUsage,
)
from .solver import SimulationError, simulate  # noqa: E402

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"
PENDULUM = ModelSpec.model_validate_json((EXAMPLES_DIR / "pendulum.json").read_text())

app = FastAPI(title="Paper-to-Simulation API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/examples/pendulum", response_model=ModelSpec)
def get_pendulum() -> ModelSpec:
    return PENDULUM


# Plain `def` (not async) so FastAPI runs the CPU-bound solve in a threadpool
# instead of blocking the event loop.
@app.post("/simulate", response_model=SimulateResponse)
def run_simulation(req: SimulateRequest) -> SimulateResponse:
    spec = req.spec or PENDULUM
    try:
        result = simulate(spec, params=req.params, initial=req.initial, t_end=req.t_end, n_points=req.n_points)
    except (ParseError, SimulationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    return SimulateResponse(
        success=result.success,
        message=result.message,
        t=result.t.tolist(),
        states={k: v.tolist() for k, v in result.states.items()},
        params_used=result.params_used,
        initial_used=result.initial_used,
    )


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
    )
