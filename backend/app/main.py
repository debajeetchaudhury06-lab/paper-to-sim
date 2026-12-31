"""FastAPI entry point."""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import numpy as np
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
import json  # noqa: E402

from .access import access_code, is_allowed, paper_guard, question_guard, WRONG_CODE_DELAY_S  # noqa: E402
from .library import LibraryInfo, LibraryPaper, info as library_info, load_library  # noqa: E402
from .extractor import (  # noqa: E402
    MAX_PDF_BYTES,
    ClaudeAPIError,
    ExtractionError,
    citation_warnings,
    extract_spec,
)
from .citations import verify_citations  # noqa: E402
from .rescale import rescale  # noqa: E402
from .units import check_units  # noqa: E402
from .parser import ParseError  # noqa: E402
from .chaos import assess, describe, possible  # noqa: E402
from .diagnose import diagnose  # noqa: E402
from .schemas import (  # noqa: E402
    AskRequest,
    AskResponse,
    DiagnoseRequest,
    Diagnosis,
    ExampleInfo,
    ExtractResponse,
    ModelSpec,
    SimulateRequest,
    SimulateResponse,
    RescaleRequest,
    RescaleResponse,
    TokenUsage,
    UnitReport,
    VerifyCitationsResponse,
    SweepRequest,
    ThresholdRequest,
    ThresholdResult,
)
from .solver import SimulationError, cobweb, simulate  # noqa: E402
from .analysis import analyze  # noqa: E402
from .network_solver import is_phase, simulate_network  # noqa: E402
from .ask import ask  # noqa: E402
from .sanity import run_sanity  # noqa: E402
from . import sweep as sweep_mod  # noqa: E402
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
LIBRARY = load_library()

@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    sweep_mod.shutdown_pool()  # stop sweep workers with the server


app = FastAPI(title="SpecPhys API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/access")
def check_access(x_access_code: str | None = Header(default=None)) -> dict[str, bool]:
    """Asked before an upload, so nobody sends a 20 MB paper only to be told a code is needed."""
    ok = is_allowed(x_access_code)
    if x_access_code and not ok:
        time.sleep(WRONG_CODE_DELAY_S)
    return {"required": access_code() is not None, "ok": ok}


@app.get("/examples", response_model=list[ExampleInfo])
def list_examples() -> list[ExampleInfo]:
    return [ExampleInfo(id=k, title=v.title, extractable=v.extractable) for k, v in EXAMPLES.items()]


@app.get("/examples/{example_id}", response_model=ModelSpec)
def get_example(example_id: str) -> ModelSpec:
    if example_id not in EXAMPLES:
        raise HTTPException(status_code=404, detail=f"no example '{example_id}'")
    return EXAMPLES[example_id]


@app.get("/library", response_model=list[LibraryInfo])
def list_library() -> list[LibraryInfo]:
    return [library_info(k, p) for k, p in LIBRARY.items()]


@app.get("/library/{paper_id}", response_model=LibraryPaper)
def get_library_paper(paper_id: str) -> LibraryPaper:
    if paper_id not in LIBRARY:
        raise HTTPException(status_code=404, detail=f"no paper '{paper_id}' in the library")
    return LIBRARY[paper_id]


# Plain `def` (not async) so FastAPI runs the CPU-bound solve in a threadpool
# instead of blocking the event loop.
@app.post("/simulate", response_model=SimulateResponse)
def run_simulation(req: SimulateRequest) -> SimulateResponse:
    spec = req.spec or PENDULUM
    # Dimensional check first. Warnings only (cached per spec, so slider moves cost nothing);
    # it never stops the solve.
    units = check_units(spec)
    try:
        if spec.kind == "network" and spec.extractable:
            result = simulate_network(spec, req.params, req.initial, req.t_end, req.n_points, req.node_window)
        else:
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

    try:
        chaos = assess(spec, result) if req.chaos_check else None
        chaos_info = describe(spec, result, chaos)
    except Exception as exc:  # as above: without it, checks simply count as usual
        chaos = chaos_info = None
        print(f"chaos test failed: {exc!r}")

    return SimulateResponse(
        success=result.success,
        message=result.message,
        t=result.t.tolist(),
        states={k: v.tolist() for k, v in result.states.items()},
        params_used=result.params_used,
        initial_used=result.initial_used,
        x=[] if spec.kind == "eigen" else getattr(result, "x", np.array([])).tolist(),
        fields={k: v.tolist() for k, v in getattr(result, "fields", {}).items()},
        validations=validate(spec, result, analysis, chaos),
        chaos=chaos_info,
        chaos_possible=not req.chaos_check and possible(spec),
        analysis=analysis,
        curves=compare_curves(spec, result, chaos),
        sanity=run_sanity(spec, result, req.params, req.t_end, req.refine_check),
        cobweb=_cobweb(spec, result),
        energy=getattr(result, "energy", np.array([])).tolist(),
        poincare=getattr(result, "poincare", None),
        derived_equations=spec.equations if spec.kind == "hamiltonian" else [],
        events={k: v[:MAX_EVENT_TIMES] for k, v in getattr(result, "events", {}).items()},
        **_ensemble_summary(result),
        eigen=_eigen_output(result) if spec.kind == "eigen" else None,
        network=_network_output(spec, result) if spec.kind == "network" else None,
        units=units,
    )


def _network_output(spec, result) -> dict:
    """Per-node values, rounded to 6 significant digits: enough for a plot, half the bytes.

    Phases are sent within one turn, [0, 2 pi). A fast oscillator's phase runs into the thousands,
    and 6 digits of that would lose its position on the circle.
    """
    phases = {f.name for f in spec.network.fields if is_phase(f.units)}
    nodes = {k: np.mod(v, 2 * np.pi) if k in phases else v for k, v in result.nodes.items()}
    return {
        "size": next(iter(result.nodes.values())).shape[1],
        "t": result.t_nodes.tolist(),
        "fields": {k: [[float(f"{x:.6g}") for x in row] for row in v.tolist()] for k, v in nodes.items()},
        "node_parameters": {k: v.tolist() for k, v in result.node_parameters.items()},
        "frames_per_cycle": result.frames_per_cycle,
    }


def _eigen_output(result) -> dict:
    pot = result.potential
    return {
        "x": result.x.tolist(),
        "values": result.values.tolist(),
        "modes": result.modes.tolist(),
        "potential": None if pot is None else [None if not np.isfinite(v) else float(v) for v in pot],
        "dropped": result.dropped,
    }


MAX_EVENT_TIMES = 2000  # per event, sent to the browser


def _ensemble_summary(result) -> dict:
    """For stochastic models: spread across paths and a few sample paths (the mean is in `states`)."""
    from .stochastic import SAMPLE_PATHS

    ens = getattr(result, "ensemble", None) or {}
    if not ens:
        return {}
    return {
        "spread": {k: v.std(axis=0, ddof=1).tolist() for k, v in ens.items()},
        "samples": {k: v[:SAMPLE_PATHS].tolist() for k, v in ens.items()},
        "paths": int(next(iter(ens.values())).shape[0]),
    }


def _cobweb(spec, result):
    try:
        return cobweb(spec, result)
    except Exception as exc:  # a missing cobweb curve should never break the run
        print(f"cobweb failed: {exc!r}")
        return None


# Also plain `def`: the Claude call blocks for tens of seconds, so it must not
# run on the event loop.
@app.post("/sweep")
def run_sweep(req: SweepRequest) -> StreamingResponse:
    """Stream sweep results as newline-delimited JSON, one line per finished chunk of runs."""
    spec = req.spec
    if req.parameter not in {p.name for p in spec.parameters}:
        raise HTTPException(status_code=422, detail=f"'{req.parameter}' is not a parameter of this model")
    if not req.high > req.low:
        raise HTTPException(status_code=422, detail="high must be greater than low")
    if req.mode == "bifurcation":
        if spec.kind in ("pde1d", "eigen"):
            raise HTTPException(status_code=422, detail="bifurcation diagrams are for ODEs, maps and Hamiltonian models")
        # Network models: a bifurcation diagram follows an observable, e.g. the order parameter r.
        names = [s_.name for s_ in (spec.network.observables if spec.kind == "network" else spec.state_variables)]
        variable = req.variable or (names[0] if names else None)
        if variable not in names:
            raise HTTPException(status_code=422, detail=f"'{req.variable}' is not a state variable")
    else:
        variable = None
        if req.measure is None:
            raise HTTPException(status_code=422, detail="measure mode needs measure (metric and expression or event)")
        try:
            ModelSpec.model_validate({**spec.model_dump(), "threshold_checks": [], "validation_targets": [
                req.measure.as_target("sweep").model_dump()]})
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"this measure does not fit the model: {exc}") from None

    def lines():
        for msg in sweep_mod.sweep(spec, req.parameter, req.low, req.high, req.n, req.mode, req.measure, variable,
                                   req.params, req.initial, req.t_end):
            yield json.dumps(msg) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.post("/threshold", response_model=list[ThresholdResult])
def run_thresholds(req: ThresholdRequest) -> list[ThresholdResult]:
    """Run every threshold check of the spec (each is a coarse sweep plus bisection)."""
    out = []
    for tc in req.spec.threshold_checks:
        try:
            out.append(ThresholdResult(**sweep_mod.find_threshold(req.spec, tc, req.params, req.initial)))
        except Exception as exc:  # report, do not 500: one bad check should not hide the others
            out.append(ThresholdResult(quantity=tc.quantity, parameter=tc.parameter, expected=tc.expected_value,
                                       found=False, note=f"search failed: {exc}"))
    return out


class SpecFile(BaseModel):
    spec: ModelSpec
    original: Optional[ModelSpec] = None


@app.post("/spec/check", response_model=SpecFile)
def check_spec(req: SpecFile) -> SpecFile:
    """A model from a file, which anyone may have edited: same validation as an extraction, missing fields filled in."""
    return req


@app.post("/diagnose", response_model=Diagnosis)
def run_diagnosis(req: DiagnoseRequest) -> Diagnosis:
    """Test possible reasons for one failed check. Up to 100 runs or 40 s; the check's result never changes."""
    if not req.spec.extractable or req.check >= len(req.spec.validation_targets):
        raise HTTPException(status_code=422, detail="there is no such check")
    return diagnose(req.spec, req.check, req.params, req.initial, req.t_end)


@app.post("/extract", response_model=ExtractResponse, dependencies=[Depends(paper_guard)])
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
        citations=result.citations,
    )


def _read_pdf_upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_PDF_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="uploaded file is empty")
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status_code=400, detail="PDF is too large (max 20 MB)")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="file is not a PDF")
    return data


@app.post("/citations/verify", response_model=VerifyCitationsResponse)
def verify_spec_citations(file: UploadFile = File(...), spec: str = Form(...)) -> VerifyCitationsResponse:
    """Check a spec's citations against a PDF attached after the fact (spec loaded from JSON)."""
    data = _read_pdf_upload(file)
    try:
        model = ModelSpec.model_validate_json(spec)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid spec: {exc}") from None
    report = verify_citations(model, data)
    return VerifyCitationsResponse(spec=model, citations=report, warnings=citation_warnings(report))


@app.post("/units", response_model=UnitReport)
def run_unit_check(spec: ModelSpec) -> UnitReport:
    """Dimensional check on its own (it also comes with every /simulate response)."""
    return check_units(spec)


@app.post("/units/rescale", response_model=RescaleResponse)
def suggest_rescaling(req: RescaleRequest) -> RescaleResponse:
    """Dimensionless groups and natural scales from the parameters' units (suggestions only)."""
    return rescale(req.spec, req.params)


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(question_guard)])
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
