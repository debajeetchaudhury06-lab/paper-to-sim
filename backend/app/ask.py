"""Answer questions about the loaded model, grounded in what is on screen.

Claude gets the spec plus a compact summary of the current simulation (slider
values, ranges of each variable, check results, fixed points, curve scores).
The PDF is not sent again: questions are about the model as extracted, and
skipping the PDF keeps each question to a few thousand tokens.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Optional

import anthropic
import numpy as np

from .analysis import analyze
from .extractor import ClaudeAPIError, _api_error_detail
from .schemas import AskMessage, ModelSpec
from .solver import SimulationError, simulate
from .validation import compare_curves, validate

MAX_TOKENS = 2000

SYSTEM = """You are a physics tutor helping a student explore a mathematical model that was extracted from a research paper and is being simulated in an app. The student can move sliders for the parameters and see plots.

Ground every answer in the CONTEXT below: the model spec, the current slider values and the numbers from the current simulation. Rules:
- Use the model's own variable and parameter names.
- Only quote numbers that appear in the context, or that follow from it by short, shown reasoning. If a question needs a number you do not have, say which slider move or plot would show it.
- If the question needs the paper's text beyond what the spec records, say that the paper itself would need checking.
- When it helps, suggest one concrete thing to try in the app (e.g. "drag r below 24.74 and watch the Stability tab").
- Be concise: about 150 words unless the student asks for more. Plain language first, then the maths if useful. No headings.
"""


@dataclass
class AskResult:
    answer: str
    input_tokens: int
    output_tokens: int
    model: str


def _summarise(spec: ModelSpec, params: dict, initial: dict, t_end: Optional[float]) -> dict[str, Any]:
    """Compact numbers about the current run. Never raises: failures are reported as text."""
    if not spec.extractable:
        return {"note": "this paper has no model the app can simulate", "reason": spec.not_extractable_reason}
    try:
        r = simulate(spec, params=params, initial=initial, t_end=t_end, n_points=1500)
    except SimulationError as exc:
        return {"simulation_error": str(exc)}

    if spec.kind == "eigen":
        from .eigen import eigen_sanity

        e = spec.eigen
        return {
            "model_kind": f"linear eigenproblem in {e.space_var} on [{e.x_min}, {e.x_max}], eigenvalue {e.eigenvalue_name}",
            "parameter_values": r.params_used,
            "lowest_eigenvalues": [float(v) for v in r.values],
            "mode_shapes": "mode n is the eigenfunction of the n-th lowest eigenvalue, normalised to unit integral of y^2",
            "checks_against_paper": [
                {"quantity": v.quantity, "expected": v.expected, "computed": v.computed, "passed": v.passed, "counted": v.counted}
                for v in validate(spec, r)
            ],
            "sanity": [{"check": x.label, "passed": x.passed, "note": x.note} for x in eigen_sanity(spec, r)],
        }

    if spec.kind == "pde1d":
        mid = len(r.x) // 2
        fields = {}
        for name, a in r.fields.items():
            fields[name] = {
                "overall_min": float(a.min()),
                "overall_max": float(a.max()),
                "initial_profile_range": [float(a[0].min()), float(a[0].max())],
                "final_profile_range": [float(a[-1].min()), float(a[-1].max())],
                f"at_{spec.pde.space_var}={float(r.x[mid]):.4g}": {"initial": float(a[0, mid]), "final": float(a[-1, mid])},
            }
        out = {
            "time_span": [float(r.t[0]), float(r.t[-1])],
            "space_domain": [float(r.x[0]), float(r.x[-1])],
            "grid_points": len(r.x),
            "parameter_values": r.params_used,
            "fields": fields,
        }
        out["checks_against_paper"] = [
            {"quantity": v.quantity, "paper": v.expected, "simulation": v.computed, "passed": v.passed, "counted": v.counted, "source_of_paper_value": v.level, "note": v.note}
            for v in validate(spec, r)
        ]
        out["paper_curves"] = [
            {"label": c.label, "verdict": c.verdict, "curve_error": c.nrmse} for c in compare_curves(spec, r)
        ]
        return out

    states = {}
    for name, y in r.states.items():
        i_max, i_min = int(np.argmax(y)), int(np.argmin(y))
        states[name] = {
            "initial": float(y[0]),
            "final": float(y[-1]),
            "max": float(y[i_max]),
            "t_of_max": float(r.t[i_max]),
            "min": float(y[i_min]),
            "t_of_min": float(r.t[i_min]),
        }
    out: dict[str, Any] = {
        "model_kind": "discrete map: t below is the iteration number n, and each equation gives the next value"
        if spec.kind == "map"
        else f"Hamiltonian system, H = {spec.hamiltonian.H}; the equations below were derived from H by the app"
        if spec.kind == "hamiltonian"
        else f"network of {spec.network.size} coupled units; the states below are the observables, not single nodes"
        if spec.kind == "network"
        else "ODE system",
        "time_span": [float(r.t[0]), float(r.t[-1])],
        "parameter_values": r.params_used,
        "initial_values": r.initial_used,
        "states": states,
    }
    try:
        a = analyze(spec, r.params_used, r)
        if a is not None:
            out["fixed_points"] = (
                {"note": a.note}
                if not a.autonomous
                else [
                    {"at": fp.coords, "type": fp.classification, "eigenvalues": fp.eigenvalues}
                    for fp in a.fixed_points
                ]
            )
    except Exception as exc:  # analysis is a nice-to-have here
        out["fixed_points"] = f"unavailable ({exc})"
        a = None
    ens = getattr(r, "ensemble", None) or {}
    if ens:
        out["model_kind"] = (
            f"stochastic (SDE), {next(iter(ens.values())).shape[0]} paths; states below are the ensemble MEAN"
        )
        out["noise"] = {z.state: z.rhs for z in spec.noise}
        out["ensemble_std_at_end"] = {k: float(v[:, -1].std(ddof=1)) for k, v in ens.items()}
        out["ensemble_std_time_average_second_half"] = {
            k: float(v[:, v.shape[1] // 2 :].std(axis=0, ddof=1).mean()) for k, v in ens.items()
        }
    if spec.kind == "network":
        g = spec.network
        out["equations_per_node"] = {f"{e.state}[{g.index}]": e.rhs for e in g.equations}
        out["couplings"] = [{k: v for k, v in c.model_dump(exclude={"matrix", "edges", "citation"}).items() if v is not None}
                            for c in g.couplings]
        out["observables"] = {o.name: o.expression for o in g.observables}
        out["node_values_at_end"] = {
            k: {"min": float(v[-1].min()), "mean": float(v[-1].mean()), "max": float(v[-1].max())} for k, v in r.nodes.items()
        }
        out["node_parameters"] = {
            k: {"min": float(v.min()), "mean": float(v.mean()), "max": float(v.max())} for k, v in r.node_parameters.items()
        }
    if spec.kind == "dde":
        out["model_kind"] = "delay differential equations (lag(x, tau) is x at time t - tau)"
        out["history"] = {h.state: h.rhs for h in spec.history} or "each state held at its initial value before t_start"
    if spec.events:
        ev = getattr(r, "events", {})
        out["events"] = {
            e.name: {
                "condition": e.condition,
                "reset": {x.state: x.value for x in e.reset},
                "count": len(ev.get(e.name, [])),
                "first_times": [float(t) for t in ev.get(e.name, [])[:5]],
                "mean_interval": float(np.mean(np.diff(ev[e.name]))) if len(ev.get(e.name, [])) > 1 else None,
            }
            for e in spec.events
        }
        out["solver_message"] = r.message
    if spec.kind == "hamiltonian":
        out["energy_error_relative"] = float(getattr(r, "energy_error", 0.0))
        out["equations_of_motion"] = {e.state: e.rhs for e in spec.equations}
        pc = getattr(r, "poincare", None)
        if pc:
            out["poincare_section"] = {"section": pc["section"], "axes": pc["axes"], "crossings": len(pc["x"])}
    if spec.kind == "map":
        from . import metrics

        try:
            first = r.states[spec.state_variables[0].name]
            out["orbit_period_at_end"] = metrics.orbit_period(first)
        except ValueError as exc:
            out["orbit_period_at_end"] = str(exc)
        out["last_iterates"] = {n: [float(v) for v in y[-8:]] for n, y in r.states.items()}
    out["checks_against_paper"] = [
        {
            "quantity": v.quantity,
            "paper": v.expected,
            "simulation": v.computed,
            "passed": v.passed,
            "counted": v.counted,
            "source_of_paper_value": v.level,
            "note": v.note,
        }
        for v in validate(spec, r, a)
    ]
    out["paper_curves"] = [
        {"label": c.label, "verdict": c.verdict, "curve_error": c.nrmse} for c in compare_curves(spec, r)
    ]
    return out


def ask(
    spec: ModelSpec,
    question: str,
    params: dict[str, float],
    initial: dict[str, float],
    t_end: Optional[float],
    history: list[AskMessage],
    client: Optional[anthropic.Anthropic] = None,
    model: Optional[str] = None,
) -> AskResult:
    model = model or os.getenv("CLAUDE_MODEL")
    if not model:
        raise ClaudeAPIError("CLAUDE_MODEL is not set in backend/.env")
    if client is None:
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise ClaudeAPIError("ANTHROPIC_API_KEY is not set in backend/.env")
        client = anthropic.Anthropic(timeout=120.0, max_retries=2)

    context = {
        "model_spec": spec.model_dump(exclude={"solver_hints"}),
        "current_run": _summarise(spec, params, initial, t_end),
    }
    system = SYSTEM + "\nCONTEXT (JSON):\n" + json.dumps(context, default=float)[:60_000]

    messages = [{"role": m.role, "content": m.content} for m in history[-10:]]
    messages.append({"role": "user", "content": question})

    try:
        resp = client.messages.create(model=model, max_tokens=MAX_TOKENS, system=system, messages=messages)
    except anthropic.APIStatusError as exc:
        raise ClaudeAPIError(f"Claude API error {exc.status_code}: {_api_error_detail(exc)}") from None
    except anthropic.APIConnectionError as exc:
        raise ClaudeAPIError(f"could not reach Claude API: {exc}") from None

    # Thinking-by-default models also return thinking blocks; only text is the answer.
    text = "\n\n".join(b.text for b in resp.content if getattr(b, "type", None) == "text").strip()
    return AskResult(
        answer=text or "(no answer returned)",
        input_tokens=resp.usage.input_tokens,
        output_tokens=resp.usage.output_tokens,
        model=model,
    )
