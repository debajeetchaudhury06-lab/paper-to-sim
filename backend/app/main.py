"""FastAPI entry point."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .parser import ParseError
from .schemas import ModelSpec, SimulateRequest, SimulateResponse
from .solver import SimulationError, simulate

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"
PENDULUM = ModelSpec.model_validate_json((EXAMPLES_DIR / "pendulum.json").read_text())

app = FastAPI(title="Paper-to-Simulation API", version="0.1.0")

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
