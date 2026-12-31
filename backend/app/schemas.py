"""Pydantic models for the model spec and the /simulate API.

The ModelSpec is the contract between Claude (Phase 2) and the solver.
Anything that passes validation here is safe to hand to the parser.
"""

from __future__ import annotations

import keyword
import math
import re
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_POINTS = 5000
MAX_MAP_ITER = 20000  # iterations of a discrete map; every iterate is returned
LOOSE_TOLERANCE = 0.05  # above this a validation target needs a written reason
MAX_TARGETS = 3
MAX_CURVES = 4
MAX_CURVE_POINTS = 300
MAX_GRID = 401
IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

# Names that would clash with whitelisted functions, plus pi.
# "I", "E", "S", "N" are deliberately allowed: SIR/SEIR models use them, and
# our parser builds its own symbols, so they never collide with SymPy's
# imaginary unit or Euler's number. A state named E simply shadows the
# constant E inside that model (use exp(1) if needed).
RESERVED_NAMES = {
    "pi",
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
    "sinh", "cosh", "tanh", "exp", "log", "sqrt", "Abs", "abs",
    "sign", "Min", "Max", "min", "max", "Heaviside",
}


def _check_identifier(name: str) -> str:
    if not IDENT_RE.match(name):
        raise ValueError(
            f"'{name}' is not a valid name (letters, digits, underscore; must start with a letter)"
        )
    if keyword.iskeyword(name):
        raise ValueError(f"'{name}' is a Python keyword and can't be used as a name")
    if name in RESERVED_NAMES:
        raise ValueError(f"'{name}' is reserved (it's a constant or function name)")
    return name


# ---- source citations (v3.6) ---------------------------------------------------------

MAX_QUOTE = 300
APP_ONLY = {"x-app-only": True}  # fields the app fills in; stripped from Claude's tool schema


class CitationCheck(BaseModel):
    """Result of looking the quote up in the PDF's own text. Set by the app, never by Claude."""

    status: Literal["verified", "page_corrected", "not_found", "no_text_layer"]
    found_page: Optional[int] = Field(default=None, description="PDF page (1-based) where the quote was found")
    score: float = Field(default=0.0, ge=0, le=100, description="Match score, 100 = exact after normalising")
    value_in_quote: Optional[bool] = Field(
        default=None,
        description="Does the quote contain the number it is cited for? None if there is no number to look for",
    )
    value_on_page: Optional[bool] = Field(
        default=None, description="Only if the quote was not found: is the number itself printed on the cited page?"
    )


class Citation(BaseModel):
    page_number: int = Field(
        ge=1,
        le=2000,
        description="Page of the PDF FILE, counting the first page of the file as 1. NOT the page number "
        "printed by the journal (a paper printed as pp. 347-360 starts at page_number 1).",
    )
    location_label: Optional[str] = Field(
        default=None,
        max_length=60,
        description="Where on that page, as the paper labels it: 'Eq. (4)', 'Table 2', 'Fig. 1b', "
        "'Sec. 3.1'. Null if there is no label.",
    )
    quote_snippet: str = Field(
        min_length=1,
        max_length=MAX_QUOTE,
        description="Exact words copied from the paper's running text on that page, 5 to 30 words, so the "
        "app can find and highlight them. Copy the sentence that states or introduces the item, not the "
        "symbols of an equation (math does not survive PDF text extraction). Never paraphrase.",
    )
    check: Optional[CitationCheck] = Field(default=None, json_schema_extra=APP_ONLY)

    @field_validator("quote_snippet")
    @classmethod
    def _quote(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("quote_snippet is empty")
        return v

    @field_validator("location_label")
    @classmethod
    def _label(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip()
        return v or None


# ---- summary of the whole paper (v3.9c) ----------------------------------------------
MAX_POINT = 700


class PaperPoint(BaseModel):
    """One statement about the paper, in Claude's own words, with the passage it rests on."""

    text: str = Field(min_length=1, max_length=MAX_POINT, description="1 to 3 plain sentences in your own words")
    citation: Optional[Citation] = Field(default=None, description="The passage this rests on. Null if there is none")


class PaperFigure(BaseModel):
    label: str = Field(min_length=1, max_length=40, description="As the paper labels it: 'Fig. 2', 'Table 1'")
    text: str = Field(min_length=1, max_length=400, description="What it shows, in one sentence")
    citation: Optional[Citation] = Field(default=None, description="Usually its caption")


class PaperSummary(BaseModel):
    """What the paper is about. Explanation only: nothing here is simulated or checked against a run."""

    title: Optional[str] = Field(default=None, max_length=400)
    authors: list[str] = Field(default_factory=list, max_length=30)
    year: Optional[int] = Field(default=None, ge=1500, le=2100)
    venue: Optional[str] = Field(default=None, max_length=200, description="Journal, conference, thesis or preprint server")
    question: Optional[PaperPoint] = Field(default=None, description="What the paper sets out to find or show")
    background: list[PaperPoint] = Field(
        default_factory=list, max_length=4, description="The physics a second-year student needs to follow it"
    )
    method: list[PaperPoint] = Field(
        default_factory=list, max_length=5, description="How it was done: theory, simulation, experiment, data, tools"
    )
    results: list[PaperPoint] = Field(
        default_factory=list, max_length=8, description="Each main finding, with its number if the paper prints one"
    )
    figures: list[PaperFigure] = Field(default_factory=list, max_length=15, description="Figures and tables, in order")
    limitations: list[PaperPoint] = Field(
        default_factory=list, max_length=5, description="Only limits the authors state themselves. Empty if they state none"
    )
    conclusion: Optional[PaperPoint] = None
    covered: list[str] = Field(
        default_factory=list, max_length=8, description="Parts of the paper this spec simulates or checks"
    )
    not_covered: list[str] = Field(
        default_factory=list, max_length=8, description="Parts of the paper this spec leaves out"
    )


def clean_paper(raw: Any) -> tuple[Optional[PaperSummary], int]:
    """Keep every usable part of a summary and count what had to be dropped.

    The summary is an extra: a missing citation field or one list entry too many must never cost a
    repair attempt or stop a model from loading.
    """
    if raw is None or isinstance(raw, PaperSummary):
        return raw, 0
    if not isinstance(raw, dict):
        return None, 1
    dropped = 0
    out: dict[str, Any] = {}

    def entry(cls: type[BaseModel], v: Any) -> Any:
        nonlocal dropped
        if isinstance(v, str):
            v = {"text": v}
        if isinstance(v, dict):
            for candidate in (v, {**v, "citation": None}):  # a bad citation costs the citation, not the text
                try:
                    kept = cls.model_validate(candidate)
                except ValueError:
                    continue
                dropped += candidate is not v
                return kept
        dropped += 1
        return None

    for name, info in PaperSummary.model_fields.items():
        v = raw.get(name)
        if v is None:
            continue
        if name in ("question", "conclusion"):
            out[name] = entry(PaperPoint, v)
        elif name in ("background", "method", "results", "limitations", "figures"):
            items = v if isinstance(v, list) else [v]
            limit = next(m.max_length for m in info.metadata if hasattr(m, "max_length"))
            dropped += max(0, len(items) - limit)
            cls = PaperFigure if name == "figures" else PaperPoint
            out[name] = [e for e in (entry(cls, x) for x in items[:limit]) if e is not None]
        else:
            try:
                PaperSummary.model_validate({name: v})
                out[name] = v
            except ValueError:
                dropped += 1
    summary = PaperSummary.model_validate(out)
    return (summary if summary != PaperSummary() else None), dropped


CITATION_DESC = (
    "Where in the paper this comes from. Null if the paper does not state it (then it must be "
    "listed in assumptions)."
)


class CitationReport(BaseModel):
    """Summary of how many citations were found in the PDF text."""

    pages: int
    text_layer: bool = Field(description="False if the PDF has (almost) no extractable text, e.g. a scan")
    total: int
    verified: int
    page_corrected: int
    not_found: int
    value_missing: int = Field(default=0, description="Quotes that were found but do not contain the cited value")


class StateVariable(BaseModel):
    name: str
    description: str = ""
    units: str = ""
    initial_value: float
    printed_value: Optional[str] = Field(
        default=None,
        description="The initial value exactly as printed in the paper, digits unchanged, in this spec's units (e.g. '0.7', "
        "'9.80', '6.674e-11'). Null if the paper does not print it or you converted its units.",
    )
    exact: Optional[bool] = Field(
        default=None,
        description="true if the start was chosen for the run (x(0) = 1), false if it was measured, fitted or rounded.",
    )
    citation: Optional[Citation] = Field(
        default=None, description="Where the paper states the initial value. " + CITATION_DESC
    )

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _check_identifier(v)


class Parameter(BaseModel):
    name: str
    description: str = ""
    units: str = ""
    default: float
    min: float
    max: float
    printed_value: Optional[str] = Field(
        default=None,
        description="The default exactly as printed in the paper, digits unchanged, in this spec's units (e.g. '0.7', "
        "'9.80', '6.674e-11'). Null if the paper does not print it or you converted its units.",
    )
    exact: Optional[bool] = Field(
        default=None,
        description="true only for a pure number set by definition or picked to run the model: sigma = 10 in the Lorenz "
        "system, a power law's exponent. false for every property of a real thing or material (mass, area, drag "
        "coefficient, density, rate, a constant of nature), also when the paper says 'taken to be 0.7'.",
    )
    citation: Optional[Citation] = Field(
        default=None, description="Where the paper gives the default value. " + CITATION_DESC
    )

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _check_identifier(v)

    @model_validator(mode="after")
    def _range(self) -> "Parameter":
        if not (self.min <= self.default <= self.max):
            raise ValueError(
                f"parameter '{self.name}': need min <= default <= max, "
                f"got {self.min} <= {self.default} <= {self.max}"
            )
        return self


class Equation(BaseModel):
    state: str = Field(description="Name of the state variable this is the time derivative of")
    rhs: str = Field(description="Right-hand side as a math expression, e.g. '-k*x'")

    @field_validator("rhs")
    @classmethod
    def _rhs_len(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("equation rhs is empty")
        if len(v) > 2000:
            raise ValueError("equation rhs is too long (max 2000 chars)")
        return v


# ---- networks: many identical units, coupled (v3.9) ----------------------------------

MAX_NODES = 1000
MAX_NET_STATES = 2000  # nodes x fields
MAX_MATRIX_NODES = 64  # a matrix written out in the spec
MAX_EDGES = 5000


class Distribution(BaseModel):
    """Values drawn from a distribution the paper names."""

    model_config = {"extra": "forbid"}
    type: Literal["normal", "lorentzian", "uniform"]
    a: str = Field(description="Mean (normal), centre (lorentzian) or lower end (uniform); parameters allowed")
    b: str = Field(description="Standard deviation, half-width gamma, or upper end; parameters allowed")
    sampling: Literal["quantile", "random"] = Field(
        default="quantile",
        description="'quantile' takes N evenly spaced quantiles in shuffled order (least finite-N scatter); 'random' "
        "draws independent values",
    )
    seed: int = Field(default=0, ge=0, description="Fixes the draw or the shuffle, so runs repeat exactly")


class NodeValues(BaseModel):
    """One number per node, given in exactly one of three ways."""

    model_config = {"extra": "forbid"}
    values: Optional[list[float]] = Field(default=None, max_length=MAX_NODES, description="Exactly N numbers")
    expr: Optional[str] = Field(
        default=None, max_length=500, description="Formula in the node index (1..N), N and parameters, e.g. '2*pi*i/N'"
    )
    dist: Optional[Distribution] = None

    @model_validator(mode="after")
    def _one_source(self) -> "NodeValues":
        if sum(v is not None for v in (self.values, self.expr, self.dist)) != 1:
            raise ValueError("give exactly one of values, expr or dist")
        return self


class NodeField(BaseModel):
    """A quantity every node has and the equations evolve, e.g. the phase theta."""

    name: str
    description: str = ""
    units: str = ""
    initial: NodeValues
    citation: Optional[Citation] = None
    _name = field_validator("name")(classmethod(lambda cls, v: _check_identifier(v)))


class NodeParameter(BaseModel):
    """A constant that differs between nodes, e.g. the natural frequency omega."""

    name: str
    description: str = ""
    units: str = ""
    value: NodeValues
    citation: Optional[Citation] = None
    _name = field_validator("name")(classmethod(lambda cls, v: _check_identifier(v)))


class CouplingSpec(BaseModel):
    """The matrix A in sum(j, A[i,j]*...). A[i,j] is the effect of node j on node i."""

    model_config = {"extra": "forbid"}
    name: str = "A"
    topology: Literal["all_to_all", "ring", "chain", "lattice2d", "matrix", "edges"] = Field(
        description="all_to_all: every pair i != j. ring / chain: the nearest `neighbors` on each side, with / without "
        "wrap-around. lattice2d: 4 nearest neighbours on rows x cols, node = (row-1)*cols + col. matrix: written out "
        "row by row. edges: a list of links."
    )
    neighbors: int = Field(default=1, ge=1, description="ring, chain: neighbours on each side")
    rows: Optional[int] = Field(default=None, ge=1)
    cols: Optional[int] = Field(default=None, ge=1)
    periodic: bool = Field(default=False, description="lattice2d: wrap both directions")
    matrix: Optional[list[list[float]]] = Field(default=None, max_length=MAX_MATRIX_NODES)
    edges: Optional[list[list[float]]] = Field(
        default=None, max_length=MAX_EDGES, description="Each [i, j, weight], nodes from 1: j acts on i"
    )
    directed: bool = Field(default=False, description="edges: false also adds j <- i with the same weight")
    normalize: Literal["none", "size", "degree"] = Field(
        default="none",
        description="size: divide by N. degree: divide row i by its summed |weight|. Leave 'none' if the equation "
        "already has the 1/N.",
    )
    units: str = Field(default="dimensionless", description="Units of the weights A[i,j]")
    citation: Optional[Citation] = None
    _name = field_validator("name")(classmethod(lambda cls, v: _check_identifier(v)))

    def check(self, size: int) -> None:
        t, me = self.topology, f"coupling '{self.name}'"
        for key, owner in (("matrix", "matrix"), ("edges", "edges"), ("rows", "lattice2d"), ("cols", "lattice2d")):
            if (getattr(self, key) is not None) != (t == owner):
                raise ValueError(f"{me}: {key} is {'required' if t == owner else 'not used'} for topology '{t}'")
        if t in ("ring", "chain"):
            top = (size - 1) // 2 if t == "ring" else size - 1
            if self.neighbors > top:
                raise ValueError(f"{me}: a {t} of {size} nodes allows at most {top} neighbours per side")
        if t == "lattice2d":
            if self.rows * self.cols != size:
                raise ValueError(f"{me}: rows x cols = {self.rows * self.cols}, but size is {size}")
            if self.periodic and min(self.rows, self.cols) < 3:
                raise ValueError(f"{me}: a periodic lattice needs at least 3 rows and 3 columns")
        if t == "matrix":
            if len(self.matrix) != size or any(len(r) != size for r in self.matrix):
                raise ValueError(f"{me}: matrix must be {size} x {size}")
            if not all(math.isfinite(v) for r in self.matrix for v in r):
                raise ValueError(f"{me}: matrix entries must be finite")
        if t == "edges":
            seen = set()
            for e in self.edges:
                if len(e) != 3 or e[0] != int(e[0]) or e[1] != int(e[1]):
                    raise ValueError(f"{me}: each edge is [i, j, weight] with whole numbers i and j, got {e}")
                i, j, w = int(e[0]), int(e[1]), e[2]
                if not (1 <= i <= size and 1 <= j <= size):
                    raise ValueError(f"{me}: edge [{i}, {j}] is outside nodes 1..{size}")
                if not math.isfinite(w):
                    raise ValueError(f"{me}: edge [{i}, {j}] has a weight that is not finite")
                key = (i, j) if self.directed else (min(i, j), max(i, j))
                if key in seen:
                    raise ValueError(f"{me}: edge [{i}, {j}] is listed twice")
                seen.add(key)


class Observable(BaseModel):
    """One number computed from all nodes, e.g. the order parameter r. Checks and plots use these."""

    name: str
    description: str = ""
    units: str = ""
    expression: str = Field(
        max_length=2000, description="No free index: use sum(i, ...), mean(i, ...) or one node such as x[1]"
    )
    _name = field_validator("name")(classmethod(lambda cls, v: _check_identifier(v)))


class NetworkSpec(BaseModel):
    """N copies of the same equations, coupled. One equation per field, written for node `index`."""

    size: int = Field(ge=2, le=MAX_NODES, description="Number of nodes N")
    size_name: str = Field(default="N", description="Name of the node count in expressions")
    index: str = Field(default="i", description="The node index in the equations, counted from 1")
    boundary: Literal["periodic", "fixed", "free"] = Field(
        default="periodic",
        description="What x[i+1] or x[i-1] means past the ends: periodic wraps, fixed reads 0 (a wall), free repeats "
        "the end node. Does not affect couplings A[i,j].",
    )
    fields: list[NodeField] = Field(min_length=1, max_length=4)
    node_parameters: list[NodeParameter] = Field(default_factory=list, max_length=8)
    couplings: list[CouplingSpec] = Field(default_factory=list, max_length=3)
    equations: list[Equation] = Field(description="One per field: d(field[i])/dt, e.g. state 'theta'")
    observables: list[Observable] = Field(min_length=1, max_length=6)


class TimeSpan(BaseModel):
    t_start: float = 0.0
    t_end: float
    n_points: int = Field(default=1000, ge=2, le=MAX_POINTS)

    @model_validator(mode="after")
    def _order(self) -> "TimeSpan":
        if self.t_end <= self.t_start:
            raise ValueError(f"t_end ({self.t_end}) must be greater than t_start ({self.t_start})")
        return self


class SolverHints(BaseModel):
    stiff: bool = False
    method: Optional[str] = Field(
        default=None, description="Optional solve_ivp method: RK45, RK23, DOP853, Radau, BDF, LSODA"
    )

    @field_validator("method")
    @classmethod
    def _method(cls, v: Optional[str]) -> Optional[str]:
        allowed = {"RK45", "RK23", "DOP853", "Radau", "BDF", "LSODA"}
        if v is not None and v not in allowed:
            raise ValueError(f"method must be one of {sorted(allowed)}")
        return v


class PaperMethod(BaseModel):
    """How the paper itself solved the model. Used only to find out why a check fails."""

    scheme: Literal["euler", "symplectic_euler", "leapfrog", "midpoint", "heun", "rk4"] = Field(
        description="euler (forward), symplectic_euler (semi-implicit, Euler-Cromer), leapfrog (also Verlet, Stormer, or "
        "the central difference x[n+1] - 2x[n] + x[n-1]), midpoint (RK2), heun (improved Euler), rk4"
    )
    step: float = Field(gt=0, allow_inf_nan=False, description="The fixed time step, in the spec's time units")
    note: str = Field(default="", max_length=300, description="Anything not stated outright, e.g. a scheme inferred from an equation")
    citation: Optional[Citation] = Field(default=None, description="Where the paper states the step. " + CITATION_DESC)


class Assumption(BaseModel):
    target: str = Field(description="What this applies to, e.g. 'initial value of theta'")
    value: str = Field(description="The assumed value or choice")
    reason: str
    reviewed: bool = Field(
        default=False, description="Set by the user in the app after checking it. Always false when extracting."
    )
    citation: Optional[Citation] = Field(
        default=None,
        description="The passage the assumption fills in or is based on (e.g. where the paper says 'initially "
        "almost everyone is susceptible' without a number). Null if no passage in the paper bears on it.",
    )


class ValidationMetric(str, Enum):
    max = "max"
    min = "min"
    time_of_max = "time_of_max"
    time_of_min = "time_of_min"
    first_local_max = "first_local_max"
    time_of_first_local_max = "time_of_first_local_max"
    final_value = "final_value"
    value_at = "value_at"
    equilibrium_value = "equilibrium_value"
    period = "period"
    frequency = "frequency"
    angular_frequency = "angular_frequency"
    spectral_peak = "spectral_peak"
    amplitude = "amplitude"
    growth_rate = "growth_rate"
    decay_rate = "decay_rate"
    time_average = "time_average"
    rms = "rms"
    oscillation_count = "oscillation_count"
    front_speed = "front_speed"
    lyapunov = "lyapunov"
    orbit_period = "orbit_period"
    eigenvalue = "eigenvalue"
    event_count = "event_count"
    event_rate = "event_rate"
    mean_event_interval = "mean_event_interval"
    first_event_time = "first_event_time"
    last_event_time = "last_event_time"


EVENT_METRICS = {"event_count", "event_rate", "mean_event_interval", "first_event_time", "last_event_time"}


# Metrics that describe sustained behaviour: by default they skip the first
# 25% of the run as transient, unless t_window says otherwise.
STEADY_METRICS = {"period", "frequency", "angular_frequency", "spectral_peak", "amplitude", "oscillation_count"}


class ValidationTarget(BaseModel):
    quantity: str = Field(description="What is being compared, in words, e.g. 'peak number of infected'")
    expected_value: Optional[float] = None
    units: str = ""
    tolerance: Optional[float] = Field(
        default=None,
        description="Relative tolerance matching the paper's printed precision, e.g. 0.01. Absolute if "
        "expected_value is 0. Above 0.05 requires tolerance_reason.",
    )
    tolerance_reason: Optional[str] = Field(
        default=None,
        description="Required if tolerance > 0.05: why the paper's own number is that imprecise "
        "(e.g. read off a coarse plot). Never use it to cover a known model mismatch.",
    )
    location_in_paper: str = ""
    expression: Optional[str] = Field(
        default=None,
        description="What to measure on the simulated trajectory: a state name ('I') or an expression of "
        "states, parameters and t ('l*y', 'X**2 + Y**2'). Same rules as equation rhs.",
    )
    metric: Optional[ValidationMetric] = Field(
        default=None,
        description="How to reduce the expression over time: max, min, time_of_max, time_of_min, "
        "first_local_max, time_of_first_local_max, final_value, value_at (needs at_time), or "
        "equilibrium_value (the expression evaluated at the model's fixed point closest to expected_value)",
    )
    at_time: Optional[float] = Field(default=None, description="Only for metric value_at")
    at_x: Optional[float] = Field(
        default=None, description="PDE models only: the position where the expression is measured over time"
    )
    t_window: Optional[list[float]] = Field(
        default=None,
        description="[start, end] of the time window to measure in. Default: the whole run, except period, "
        "frequency, amplitude and oscillation_count skip the first 25% as transient.",
    )
    level: Optional[float] = Field(
        default=None,
        description="period/frequency: the crossing level (default: the mean). front_speed: the value whose "
        "position is tracked (required), e.g. 0.5 for a front from 1 to 0.",
    )
    printed_value: Optional[str] = Field(
        default=None,
        description="The number exactly as printed in the paper (e.g. '48.3' or '6.66'), in the spec's units. "
        "Its last digit sets a minimum tolerance.",
    )
    event: Optional[str] = Field(
        default=None, description="Event metrics (event_count, event_rate, ...): the name of the event to measure"
    )
    mode: Optional[int] = Field(
        default=None, ge=1, le=30,
        description="Eigenvalue checks: which mode, 1 = lowest eigenvalue. expression may use lam (that mode's "
        "eigenvalue) and parameters, e.g. 'sqrt(lam)' for an angular frequency; default 'lam'",
    )
    statistic: Optional[Literal["mean", "variance", "std"]] = Field(
        default=None,
        description="Stochastic models only: the ensemble statistic of the expression (across paths, at each time) "
        "that the metric is applied to. Default mean.",
    )

    source: Optional[Literal["text", "table", "figure"]] = Field(
        default=None,
        description="Where expected_value was read: 'text' (a sentence or caption), 'table', or 'figure' if you read it "
        "off a plot. A figure value is compared with a range and never counts as a pass.",
    )
    axis_range: Optional[list[float]] = Field(
        default=None, description="source 'figure' only: [low, high] of the plot axis the value was read on"
    )
    citation: Optional[Citation] = Field(
        default=None, description="Where the paper prints the expected value. Required when the value is from the paper."
    )

    @field_validator("axis_range")
    @classmethod
    def _axis_range(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        # Only used for the width of a range, so a bad one is dropped rather than sent back for repair.
        return v if v and len(v) == 2 and all(map(math.isfinite, v)) and v[0] != v[1] else None

    @model_validator(mode="after")
    def _at_time(self) -> "ValidationTarget":
        if self.metric is not None and self.metric.value in EVENT_METRICS and not self.event:
            raise ValueError(f"validation metric {self.metric.value} needs event: the name of the event to measure")
        if self.metric == ValidationMetric.value_at and self.at_time is None:
            raise ValueError("validation metric value_at needs at_time")
        if self.metric == ValidationMetric.front_speed and self.level is None:
            raise ValueError("validation metric front_speed needs level (the value whose position is tracked)")
        if self.t_window is not None and (len(self.t_window) != 2 or self.t_window[1] <= self.t_window[0]):
            raise ValueError("t_window must be [start, end] with end > start")
        if self.tolerance is not None and self.tolerance < 0:
            raise ValueError("validation tolerance must be >= 0")
        if self.tolerance is not None and self.tolerance > LOOSE_TOLERANCE and not (self.tolerance_reason or "").strip():
            raise ValueError(
                f"validation tolerance {self.tolerance} is above {LOOSE_TOLERANCE}; give tolerance_reason "
                "explaining why the paper's number is that imprecise, or use a tighter tolerance. If the "
                "simulation is expected to differ from the paper, say so in the confidence note instead."
            )
        return self


class SweepMeasure(BaseModel):
    """What to measure on each run of a sweep (same meaning as in a validation target)."""

    metric: ValidationMetric
    expression: Optional[str] = None
    event: Optional[str] = None
    at_time: Optional[float] = None
    at_x: Optional[float] = None
    t_window: Optional[list[float]] = None
    level: Optional[float] = None
    statistic: Optional[Literal["mean", "variance", "std"]] = None
    mode: Optional[int] = Field(default=None, ge=1, le=30)

    @model_validator(mode="after")
    def _ok(self) -> "SweepMeasure":
        if self.metric == ValidationMetric.equilibrium_value:
            raise ValueError("equilibrium_value cannot be swept; measure final_value instead")
        self.as_target("sweep")  # same rules as a validation target
        return self

    def as_target(self, quantity: str, expected: float = 1.0) -> "ValidationTarget":
        return ValidationTarget(
            quantity=quantity,
            expected_value=expected,
            location_in_paper="sweep",
            tolerance=0.0,
            **self.model_dump(),
        )


MAX_THRESHOLDS = 3


class ThresholdCheck(BaseModel):
    """A critical parameter value printed in the paper: where a measured quantity crosses a level.

    E.g. firing starts (event_count crosses 0.5) at RI = 15 mV, oscillations appear (amplitude crosses
    1e-3) at a Hopf point, chaos starts (lyapunov crosses 0) at r = 3.5699.
    """

    quantity: str = Field(description="What the threshold is, e.g. 'onset of firing (rheobase)'")
    parameter: str = Field(description="Name of the parameter being varied")
    search_range: list[float] = Field(description="[low, high] values of the parameter to search")
    measure: SweepMeasure = Field(description="What changes at the threshold, measured on each run")
    crosses: float = Field(description="The level the measure crosses at the threshold")
    direction: Literal["rising", "falling", "either"] = Field(
        default="either", description="rising: the measure goes from below to above crosses as the parameter increases"
    )
    t_end: Optional[float] = Field(
        default=None, description="Optional longer run for each point (slow transients near a threshold)"
    )
    initial: dict[str, float] = Field(
        default_factory=dict,
        description="Optional initial values for the search runs, e.g. just off the equilibrium so that growth_rate "
        "measures the linear growth or decay (its sign flips exactly at a Hopf point)",
    )
    samples: int = Field(
        default=24, ge=8, le=200,
        description="Points in the first pass over search_range. Raise it (and narrow the range) when the measure "
        "has narrow windows, e.g. periodic windows inside chaos",
    )
    expected_value: float = Field(description="The threshold value of the parameter printed in the paper")
    printed_value: Optional[str] = None
    units: str = ""
    tolerance: Optional[float] = Field(default=None, ge=0, description="Relative tolerance on the threshold")
    tolerance_reason: Optional[str] = None
    location_in_paper: str = ""
    citation: Optional[Citation] = Field(default=None, description="Where the paper prints the threshold value")

    @model_validator(mode="after")
    def _ok(self) -> "ThresholdCheck":
        r = self.search_range
        if len(r) != 2 or not r[1] > r[0]:
            raise ValueError("search_range must be [low, high] with high > low")
        if not (r[0] <= self.expected_value <= r[1]):
            raise ValueError(f"the expected threshold {self.expected_value} is outside search_range {r}")
        if self.tolerance is not None and self.tolerance > LOOSE_TOLERANCE and not (self.tolerance_reason or "").strip():
            raise ValueError(f"threshold tolerance {self.tolerance} is above {LOOSE_TOLERANCE}; give tolerance_reason")
        return self


class ReferenceCurve(BaseModel):
    label: str = Field(description="What the curve shows, e.g. 'weekly plague deaths, fitted curve'")
    expression: str = Field(
        description="The quantity on the curve's y axis as an expression of states, parameters and t "
        "(same rules as equation rhs), e.g. 'I' or 'l*y'"
    )
    points: list[list[float]] = Field(
        description="[t, value] pairs in the SIMULATION's time units and the spec's variable units, "
        "10 to 40 points spread over the curve"
    )
    at_x: Optional[float] = Field(
        default=None, description="PDE models only: the curve is a time series of the expression at this position"
    )
    at_time: Optional[float] = Field(
        default=None,
        description="PDE models only: the curve is a profile (points are [x, value]) at this time",
    )
    kind: Literal["digitized", "formula", "table"] = Field(
        description="'digitized' if read off a figure (approximate), 'formula' if computed from a closed-form "
        "expression printed in the paper (e.g. a fitted curve), 'table' if the points are rows of a table "
        "printed in the paper. Tables are pass/fail checks; the others are shown with a match score."
    )
    tolerance: Optional[float] = Field(
        default=None,
        description="Tables only: allowed RMS difference as a fraction of the table's value range (default 0.02)",
    )
    source: str = Field(description="Where in the paper, e.g. 'Fig. 3' or 'eq. 31'")
    citation: Optional[Citation] = Field(
        default=None, description="The figure caption, table caption or sentence the curve comes from"
    )

    @field_validator("points")
    @classmethod
    def _points(cls, v: list[list[float]]) -> list[list[float]]:
        if not (2 <= len(v) <= MAX_CURVE_POINTS):
            raise ValueError(f"a reference curve needs 2 to {MAX_CURVE_POINTS} points, got {len(v)}")
        for p in v:
            if len(p) != 2 or not all(isinstance(x, (int, float)) for x in p):
                raise ValueError("each reference point must be [t, value]")
        return sorted(v, key=lambda p: p[0])


class ConservedQuantity(BaseModel):
    label: str = Field(description="e.g. 'total population' or 'energy'")
    expression: str = Field(
        description="ODE: an expression of states and parameters that should stay constant (e.g. 'S + I + R'). "
        "PDE: an expression whose integral over the domain should stay constant (e.g. 'u' for total heat with "
        "insulated ends)."
    )
    tolerance: float = Field(default=1e-4, ge=0, description="Allowed relative drift")


class OperatorTerm(BaseModel):
    order: int = Field(ge=0, le=4, description="Derivative order k of y")
    coef: str = Field(description="Coefficient of d^k y / dx^k: an expression of the space variable and parameters")


class EigenBC(BaseModel):
    type: Literal["dirichlet", "neumann", "periodic", "pinned", "clamped", "free"] = Field(
        description="2nd order: dirichlet (y = 0), neumann (dy/dx = 0), periodic. 4th order (beams): pinned "
        "(y and its 2nd derivative zero), clamped (y and its slope zero), free (2nd and 3rd derivatives zero)."
    )


class EigenSpec(BaseModel):
    """Linear eigenproblem sum_k A_k(x) y^(k) = lam * sum_k B_k(x) y^(k) on [x_min, x_max]."""

    space_var: str = "x"
    space_units: Optional[str] = Field(
        default=None, max_length=60, description="Units of the space variable, e.g. 'm', or 'dimensionless' in natural units"
    )
    function: str = Field(default="y", description="Name of the eigenfunction, e.g. psi or y")
    eigenvalue_name: str = Field(default="lam", description="Name of the eigenvalue in the paper, e.g. E, omega2 or P")
    x_min: float
    x_max: float
    A: list[OperatorTerm] = Field(
        min_length=1, description="Left operator terms, e.g. [{order 2, coef '-1/2'}, {order 0, coef 'V(x)'}]"
    )
    B: list[OperatorTerm] = Field(
        default_factory=lambda: [OperatorTerm(order=0, coef="1")],
        description="Right operator terms (the weight); default y itself",
    )
    left: EigenBC
    right: EigenBC
    n_grid: Optional[int] = Field(
        default=None, ge=16, le=400,
        description="Chebyshev points. Default 160 for 2nd-order problems, 32 for 4th-order ones (at most 64: the "
        "4th-derivative matrix grows like N^8, so more points add rounding error instead of accuracy)",
    )
    n_modes: int = Field(default=6, ge=1, le=30, description="How many of the lowest eigenvalues to report")

    def order(self) -> int:
        return max(t.order for t in [*self.A, *self.B])

    def points(self) -> int:
        return self.n_grid or (32 if self.order() == 4 else 160)


class StateExpr(BaseModel):
    state: str
    rhs: str


class Ensemble(BaseModel):
    paths: int = Field(default=500, ge=10, le=2000, description="Number of independent sample paths")
    seed: int = Field(default=1, ge=0, description="Random seed: the same seed gives the same paths")
    substeps: int = Field(default=10, ge=1, le=200, description="Solver steps per saved time point")


MAX_SDE_WORK = 30_000_000  # paths x steps x states


class Reset(BaseModel):
    state: str = Field(description="State variable that jumps")
    value: str = Field(description="Its new value, an expression of the states just before the event, e.g. '-e*v'")


class Event(BaseModel):
    name: str = Field(description="Short identifier, e.g. 'bounce' or 'spike'")
    condition: str = Field(description="The event happens when this expression crosses zero, e.g. 'y' or 'V - V_th'")
    direction: Literal["rising", "falling", "both"] = Field(
        default="both", description="rising: crossing from negative to positive; falling: positive to negative"
    )
    reset: list[Reset] = Field(
        default_factory=list, description="New values applied at the event (all computed from the old state). "
        "Empty: the event is only recorded."
    )
    terminal: bool = Field(default=False, description="Stop the simulation at the first occurrence")

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not IDENT_RE.match(v):
            raise ValueError(f"event name '{v}' must be a plain identifier")
        return v


class CanonicalPair(BaseModel):
    q: str = Field(description="Name of a generalized coordinate (must be one of state_variables)")
    p: str = Field(description="Name of its conjugate momentum (must be one of state_variables)")


class PoincareSection(BaseModel):
    variable: str = Field(description="Coordinate whose crossings define the section, e.g. 'x'")
    value: float = Field(default=0.0, description="Section at variable = value, crossed in the increasing direction")


class HamiltonianSpec(BaseModel):
    H: str = Field(
        description="The Hamiltonian H(q, p) as an expression of the coordinates, momenta and parameters, e.g. "
        "'p**2/(2*m) + k*q**2/2'. Must not depend on time. The equations of motion are derived from it."
    )
    pairs: list[CanonicalPair] = Field(min_length=1, max_length=6, description="One (q, p) pair per degree of freedom")
    section: Optional[PoincareSection] = Field(
        default=None, description="Poincare section for systems with 2+ degrees of freedom (default: first q = 0)"
    )


class ConfidenceLevel(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class Confidence(BaseModel):
    level: ConfidenceLevel
    note: str = ""


class BoundaryCondition(BaseModel):
    type: Literal["dirichlet", "neumann", "periodic"] = Field(
        description="dirichlet: field value fixed; neumann: slope d/dx fixed; periodic: wraps to the other end"
    )
    value: str = Field(
        default="0",
        description="For dirichlet the value, for neumann the slope, as an expression in t and parameters. "
        "Ignored for periodic.",
    )


class PDEField(BaseModel):
    name: str
    description: str = ""
    units: str = ""
    initial: str = Field(description="Initial profile as an expression in the space variable and parameters")
    citation: Optional[Citation] = Field(
        default=None, description="Where the paper states the initial profile. " + CITATION_DESC
    )
    left: BoundaryCondition
    right: BoundaryCondition

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _check_identifier(v)

    @model_validator(mode="after")
    def _periodic_both(self) -> "PDEField":
        if (self.left.type == "periodic") != (self.right.type == "periodic"):
            raise ValueError(f"field '{self.name}': periodic boundaries must be periodic on both sides")
        return self


class PDEEquation(BaseModel):
    field: str = Field(description="Name of the field this is the time derivative of")
    rhs: str = Field(
        description="d(field)/dt as an expression of the fields, their derivatives <name>_x and <name>_xx, "
        "the space variable, t and parameters, e.g. 'D*u_xx + r*u*(1 - u)'"
    )

    @field_validator("rhs")
    @classmethod
    def _rhs_len(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("equation rhs is empty")
        if len(v) > 2000:
            raise ValueError("equation rhs is too long (max 2000 chars)")
        return v


class PDESpec(BaseModel):
    space_var: str = "x"
    space_units: Optional[str] = Field(
        default=None, max_length=60, description="Units of the space variable, e.g. 'm', 'cm', or 'dimensionless'"
    )
    x_min: float
    x_max: float
    n_grid: int = Field(default=101, ge=11, le=MAX_GRID, description="Grid points in space (101 is usually plenty)")
    fields: list[PDEField] = Field(min_length=1, max_length=4)
    equations: list[PDEEquation]

    @model_validator(mode="after")
    def _check(self) -> "PDESpec":
        if not IDENT_RE.match(self.space_var):
            raise ValueError(f"'{self.space_var}' is not a valid space variable name")
        if self.x_max <= self.x_min:
            raise ValueError(f"x_max ({self.x_max}) must be greater than x_min ({self.x_min})")
        names = [f.name for f in self.fields]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate field names: {names}")
        eq = [e.field for e in self.equations]
        if sorted(eq) != sorted(names):
            raise ValueError(f"need exactly one equation per field: fields {names}, equations for {eq}")
        return self

    def derivative_names(self) -> list[str]:
        return [f"{f.name}{suffix}" for f in self.fields for suffix in ("_x", "_xx")]


class ModelSpec(BaseModel):
    title: str
    extractable: bool = True
    not_extractable_reason: Optional[str] = None
    kind: Literal["ode", "pde1d", "map", "hamiltonian", "dde", "sde", "eigen", "network"] = Field(
        default="ode",
        description="'ode' for a system of ODEs (use state_variables + equations), 'pde1d' for PDEs in one space "
        "dimension plus time (use pde; leave state_variables and equations empty), 'map' for a discrete map "
        "x[n+1] = f(x[n]) (use state_variables + equations, where each rhs is the NEXT value of that state; "
        "time_span.t_end is the number of iterations), 'hamiltonian' for a conservative system given by its "
        "Hamiltonian (fill hamiltonian and state_variables with every q and p; leave equations empty, they are "
        "derived from H), 'dde' for delay differential equations (equations may use lag(state, delay); give "
        "history), 'sde' for stochastic differential equations (equations are the drift; give noise and ensemble), "
        "'eigen' for a linear eigenvalue problem in x (fill eigen), 'network' for N identical coupled units written "
        "with an index and sums (fill network; leave state_variables and equations empty)",
    )
    history: list[StateExpr] = Field(
        default_factory=list,
        description="kind 'dde': the state before t_start as an expression of t, per state. A state not listed is "
        "held at its initial value.",
    )
    noise: list[StateExpr] = Field(
        default_factory=list,
        description="kind 'sde': the noise coefficient g in dX = f dt + g dW for each noisy state (Ito, an "
        "independent Wiener process per state). States not listed have no noise.",
    )
    ensemble: Optional[Ensemble] = Field(default=None, description="kind 'sde': number of paths, seed, substeps")
    hamiltonian: Optional[HamiltonianSpec] = None
    events: list[Event] = Field(
        default_factory=list,
        max_length=4,
        description="kind 'ode' only: discontinuous jumps (impacts, spikes and resets, switches). Each event fires "
        "when its condition crosses zero and can reset states.",
    )
    pde: Optional[PDESpec] = None
    eigen: Optional[EigenSpec] = Field(
        default=None,
        description="kind 'eigen': a linear eigenproblem (energy levels, vibration modes, buckling loads). Leave "
        "state_variables and equations empty.",
    )
    network: Optional[NetworkSpec] = Field(
        default=None,
        description="kind 'network': oscillator networks, spring chains and lattice ODEs, with one indexed equation "
        "per field and sums over nodes.",
    )
    independent_var: str = "t"
    time_units: Optional[str] = Field(
        default=None,
        max_length=60,
        description="Units of the independent variable, e.g. 's', 'day', 'ms', or 'dimensionless' for a "
        "nondimensionalised model. Leave null for maps (time is the iteration count) and eigenvalue problems.",
    )
    state_variables: list[StateVariable] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    equations: list[Equation] = Field(default_factory=list)
    time_span: Optional[TimeSpan] = None
    solver_hints: SolverHints = Field(default_factory=SolverHints)
    paper_method: Optional[PaperMethod] = Field(
        default=None,
        description="kind 'ode', 'hamiltonian' or 'network': the paper's own fixed-step scheme and its time step. Only if the paper "
        "gives both; otherwise null. The app still solves accurately and uses this only to explain a failed check.",
    )
    assumptions: list[Assumption] = Field(default_factory=list)
    validation_targets: list[ValidationTarget] = Field(
        default_factory=list,
        max_length=MAX_TARGETS,
        description=f"1 to {MAX_TARGETS} independent numbers printed in the paper that the simulation "
        "should reproduce, e.g. a peak's time and its height. Empty if the paper reports none.",
    )
    threshold_checks: list[ThresholdCheck] = Field(
        default_factory=list,
        max_length=MAX_THRESHOLDS,
        description="Critical parameter values printed in the paper (a threshold, an onset, a bifurcation point), "
        "checked by sweeping the parameter. Run on request because each needs many simulations.",
    )
    reference_curves: list[ReferenceCurve] = Field(
        default_factory=list,
        max_length=MAX_CURVES,
        description="Optional curves from the paper to overlay on the simulation: a time-series figure read off "
        "carefully, or a fitted formula the paper prints. Never computed from your own solution of the model.",
    )
    conserved: list[ConservedQuantity] = Field(
        default_factory=list,
        max_length=4,
        description="Quantities the model itself conserves (by its own equations, not because the paper reports "
        "a number). Used as automatic sanity checks.",
    )
    nonnegative: list[str] = Field(
        default_factory=list,
        description="States or fields that must never go negative (populations, concentrations, densities).",
    )
    confidence: Confidence
    paper: Optional[PaperSummary] = Field(
        default=None, description="Summary of the whole paper for the reader. Fill it even when extractable is false."
    )

    @field_validator("paper", mode="before")
    @classmethod
    def _paper(cls, v: Any) -> Any:
        return clean_paper(v)[0]

    @model_validator(mode="before")
    @classmethod
    def _upgrade_single_target(cls, data: Any) -> Any:
        """Specs saved before v2 have one `validation_target`; turn it into a list."""
        if isinstance(data, dict) and "validation_target" in data:
            data = dict(data)
            single = data.pop("validation_target")
            if "validation_targets" not in data:
                data["validation_targets"] = [single] if single else []
        return data

    @field_validator("independent_var")
    @classmethod
    def _indep(cls, v: str) -> str:
        if not IDENT_RE.match(v) or keyword.iskeyword(v):
            raise ValueError(f"'{v}' is not a valid independent variable name")
        return v

    @model_validator(mode="after")
    def _consistency(self) -> "ModelSpec":
        if not self.extractable:
            # A "no clean ODE model" spec only needs a reason.
            if not self.not_extractable_reason:
                raise ValueError("extractable is false but not_extractable_reason is missing")
            return self
        self._check_thresholds()

        if self.kind == "eigen":
            return self._check_eigen()  # no time: an eigenproblem in x
        if self.time_span is None:
            raise ValueError("model has no time_span")
        if self.kind == "network":
            return self._check_network()
        if self.network is not None:
            raise ValueError("network is only for kind 'network'")
        known = {s_.name for s_ in self.state_variables} | ({f.name for f in self.pde.fields} if self.pde else set())
        unknown_nn = set(self.nonnegative) - known
        if unknown_nn:
            raise ValueError(f"nonnegative lists unknown variables: {sorted(unknown_nn)}")
        if self.kind == "eigen":
            return self._check_eigen()
        if self.eigen is not None:
            raise ValueError("eigen is only for kind 'eigen'")
        for vt in self._all_targets():
            if vt.metric == ValidationMetric.eigenvalue:
                raise ValueError("the eigenvalue metric is for kind 'eigen'")
        if self.kind == "pde1d":
            return self._check_pde()
        if self.pde is not None:
            raise ValueError("pde is only for kind 'pde1d'")
        if self.kind == "hamiltonian":
            self._derive_hamiltonian_equations()
        elif self.hamiltonian is not None:
            raise ValueError("hamiltonian is only for kind 'hamiltonian'")
        if not self.state_variables:
            raise ValueError("model has no state variables")

        state_names = [s.name for s in self.state_variables]
        param_names = [p.name for p in self.parameters]
        all_names = state_names + param_names

        dupes = {n for n in all_names if all_names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate names: {sorted(dupes)}")
        if self.independent_var in all_names:
            raise ValueError(
                f"'{self.independent_var}' is the independent variable and can't also be a state or parameter"
            )

        eq_states = [e.state for e in self.equations]
        unknown = set(eq_states) - set(state_names)
        if unknown:
            raise ValueError(f"equations given for undeclared states: {sorted(unknown)}")
        repeated = {s for s in eq_states if eq_states.count(s) > 1}
        if repeated:
            raise ValueError(f"more than one equation for: {sorted(repeated)}")
        missing = set(state_names) - set(eq_states)
        if missing:
            raise ValueError(f"no equation for states: {sorted(missing)}")

        if self.events:
            if self.kind != "ode":
                raise ValueError("events are only for kind 'ode'")
            names_ev = [e.name for e in self.events]
            if len(set(names_ev)) != len(names_ev):
                raise ValueError("event names must be unique")
            states = {s_.name for s_ in self.state_variables}
            for ev in self.events:
                bad = [r.state for r in ev.reset if r.state not in states]
                if bad:
                    raise ValueError(f"event '{ev.name}' resets unknown states: {bad}")
        ev_names = {e.name for e in self.events}
        for vt in self._all_targets():
            if vt.metric is not None and vt.metric.value in EVENT_METRICS and vt.event not in ev_names:
                raise ValueError(f"check '{vt.quantity}' measures event '{vt.event}', which is not in events")
            if vt.metric == ValidationMetric.lyapunov and self.events:
                raise ValueError(
                    "lyapunov checks are not available for models with events: the tangent method ignores the jumps"
                )
        self._check_dde_sde()
        if self.kind == "map":
            ts = self.time_span
            if ts.t_start != int(ts.t_start) or ts.t_end != int(ts.t_end):
                raise ValueError("for a map, time_span.t_start and t_end are iteration numbers and must be whole numbers")
            if ts.t_end - ts.t_start > MAX_MAP_ITER:
                raise ValueError(f"a map can run at most {MAX_MAP_ITER} iterations (got {ts.t_end - ts.t_start:g})")
            if self.solver_hints.stiff or self.solver_hints.method:
                raise ValueError("solver_hints do not apply to maps; leave stiff false and method null")
        for vt in self._all_targets():
            if vt.at_x is not None:
                raise ValueError("at_x in a validation target is only for PDE models")
            if vt.metric == ValidationMetric.front_speed:
                raise ValueError("the front_speed metric is for PDE models")
            if vt.metric == ValidationMetric.orbit_period and self.kind != "map":
                raise ValueError("the orbit_period metric is for maps; use period for ODEs")
        for c in self.reference_curves:
            if c.at_x is not None or c.at_time is not None:
                raise ValueError("at_x / at_time on a reference curve are only for PDE models")
        return self

    def _check_dde_sde(self) -> None:
        states = {s_.name for s_ in self.state_variables}
        if self.history and self.kind != "dde":
            raise ValueError("history is only for kind 'dde'")
        if (self.noise or self.ensemble) and self.kind != "sde":
            raise ValueError("noise and ensemble are only for kind 'sde'")
        for item, what in [(h, "history") for h in self.history] + [(n, "noise") for n in self.noise]:
            if item.state not in states:
                raise ValueError(f"{what} for unknown state '{item.state}'")
        if self.kind == "dde":
            from .parser import ParseError, make_symbols, parse_equation

            params = [p.name for p in self.parameters]
            syms = make_symbols([self.independent_var, *states, *params])
            lags: dict = {}
            for e in self.equations:
                try:
                    parse_equation(e.rhs, syms, context=f"equation for d{e.state}/dt", lag_states=states, lags=lags)
                except ParseError as exc:
                    raise ValueError(str(exc)) from None
            if not lags:
                raise ValueError("kind 'dde' but no equation uses lag(state, delay); use kind 'ode'")
            tsym = make_symbols([self.independent_var, *params])
            for h in self.history:
                try:
                    parse_equation(h.rhs, tsym, context=f"history of {h.state}")
                except ParseError as exc:
                    raise ValueError(f"{exc} (a history may use t and parameters only)") from None
            if self.events:
                raise ValueError("events are not supported together with delays")
        if self.kind == "sde":
            if not self.noise:
                raise ValueError("kind 'sde' needs at least one noise term")
            if self.events:
                raise ValueError("events are not supported for stochastic models")
            ens = self.ensemble or Ensemble()
            steps = (self.time_span.n_points - 1) * ens.substeps
            work = ens.paths * steps * len(states)
            if work > MAX_SDE_WORK:
                raise ValueError(
                    f"paths x steps x states = {work:.2e} is above {MAX_SDE_WORK:.0e}; use fewer paths, n_points or substeps"
                )
        for vt in self._all_targets():
            if vt.statistic is not None and self.kind != "sde":
                raise ValueError("statistic in a check is only for stochastic models (kind 'sde')")
            if vt.metric == ValidationMetric.lyapunov and self.kind in ("dde", "sde"):
                raise ValueError(f"lyapunov checks are not available for kind '{self.kind}'")

    def _all_targets(self) -> list[ValidationTarget]:
        """Validation targets plus the measures of threshold checks: both obey the same rules."""
        return list(self.validation_targets) + [tc.measure.as_target(tc.quantity) for tc in self.threshold_checks]

    def _check_thresholds(self) -> None:
        names = {p.name for p in self.parameters}
        for tc in self.threshold_checks:
            if tc.parameter not in names:
                raise ValueError(f"threshold check '{tc.quantity}' varies '{tc.parameter}', which is not a parameter")

    def _derive_hamiltonian_equations(self) -> None:
        """Hamilton's equations from H: dq/dt = dH/dp, dp/dt = -dH/dq.

        Claude only writes H, so the equations of motion cannot have a sign error
        or an inconsistent term. Any equations sent in are replaced.
        """
        import sympy as sp

        from .parser import ParseError, make_symbols, parse_equation

        h = self.hamiltonian
        if h is None:
            raise ValueError("kind is 'hamiltonian' but hamiltonian (H and its (q, p) pairs) is missing")
        names = [s_.name for s_ in self.state_variables]
        paired = [n for pr in h.pairs for n in (pr.q, pr.p)]
        unknown = set(paired) - set(names)
        if unknown:
            raise ValueError(f"hamiltonian pairs name undeclared state variables: {sorted(unknown)}")
        if len(set(paired)) != len(paired):
            raise ValueError("each coordinate and momentum may appear in only one (q, p) pair")
        unpaired = set(names) - set(paired)
        if unpaired:
            raise ValueError(f"every state variable must be a q or a p of some pair; not paired: {sorted(unpaired)}")
        params = [q.name for q in self.parameters]
        syms = make_symbols([self.independent_var, *names, *params])
        try:
            H = parse_equation(h.H, syms, context="Hamiltonian H")
        except ParseError as exc:
            raise ValueError(str(exc)) from None
        # The parser reads numbers as floats; turn whole numbers back into integers so the derived
        # equations read "px" and "-x**2 - y + y**2", not "1.0*px**1.0".
        # Only modest numbers are converted, so the parser's protection against huge exact powers stays.
        H = H.xreplace({f: sp.nsimplify(f, rational=True) for f in H.atoms(sp.Float) if abs(f) < 1e6})
        if syms[self.independent_var] in H.free_symbols:
            raise ValueError(
                f"H depends on {self.independent_var}: energy is then not conserved. Use kind 'ode' with the "
                "equations of motion for a driven or time-dependent system"
            )
        if h.section is not None and h.section.variable not in names:
            raise ValueError(f"Poincare section variable '{h.section.variable}' is not a state variable")
        rhs: dict[str, str] = {}
        for pr in h.pairs:
            for state, expr in ((pr.q, sp.diff(H, syms[pr.p])), (pr.p, -sp.diff(H, syms[pr.q]))):
                # Prefer the simplified form, but simplify can introduce Piecewise etc.; then use the raw one.
                candidates = ([str(sp.simplify(expr))] if sp.count_ops(expr) < 60 else []) + [str(expr)]
                for text in candidates:
                    try:
                        parse_equation(text, syms, context=f"derived equation for d{state}/dt")
                        rhs[state] = text
                        break
                    except ParseError:
                        continue
                else:
                    raise ValueError(
                        f"the derivative of H for d{state}/dt ({candidates[-1]}) uses a function the app cannot "
                        "evaluate; write H with smooth functions only"
                    )
        self.equations = [Equation(state=n, rhs=rhs[n]) for n in names]

    def _check_network(self) -> "ModelSpec":
        from .network_solver import check_network  # parses every expression and builds the arrays once
        from .parser import ParseError

        g = self.network
        if g is None:
            raise ValueError("kind is 'network' but network is missing")
        extra = [k for k in ("state_variables", "equations", "events", "history", "noise", "ensemble", "pde", "eigen",
                             "hamiltonian", "nonnegative", "reference_curves") if getattr(self, k)]
        if extra:
            raise ValueError(f"a network model does not use {extra}; put the model in network")
        names = [self.independent_var, g.index, g.size_name, *(p.name for p in self.parameters)]
        for group in (g.fields, g.node_parameters, g.couplings, g.observables):
            names += [x.name for x in group]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"names used twice in the network: {dupes}")
        for n in (g.index, g.size_name):
            _check_identifier(n)
        clash = sorted(set(names) & {"sum", "mean", "lag"})
        if clash:
            raise ValueError(f"reserved in network models: {clash}")
        if g.size * len(g.fields) > MAX_NET_STATES:
            raise ValueError(f"nodes x fields = {g.size * len(g.fields)}, the limit is {MAX_NET_STATES}")
        eqs, want = [e.state for e in g.equations], [f.name for f in g.fields]
        if sorted(eqs) != sorted(want):
            raise ValueError(f"need exactly one equation per field: fields {want}, equations for {eqs}")
        for c in g.couplings:
            c.check(g.size)
        for item, v in [(f.name, f.initial) for f in g.fields] + [(p.name, p.value) for p in g.node_parameters]:
            if v.values is not None and len(v.values) != g.size:
                raise ValueError(f"'{item}' has {len(v.values)} values, but size is {g.size}")
        for vt in self._all_targets():
            if vt.metric in (ValidationMetric.equilibrium_value, ValidationMetric.lyapunov,
                             ValidationMetric.orbit_period, ValidationMetric.front_speed) or vt.at_x is not None:
                raise ValueError(f"check '{vt.quantity}': this metric is not available for network models")
        try:
            check_network(self)
        except ParseError as exc:
            raise ValueError(str(exc)) from None
        return self

    def _check_eigen(self) -> "ModelSpec":
        from .parser import ParseError, make_symbols, parse_equation

        e = self.eigen
        if e is None:
            raise ValueError("kind is 'eigen' but eigen is missing")
        if self.state_variables or self.equations or self.pde or self.events or self.hamiltonian or self.noise:
            raise ValueError("an eigen model uses eigen only; leave state_variables, equations, pde and events empty")
        if not e.x_max > e.x_min:
            raise ValueError("eigen.x_max must be greater than eigen.x_min")
        order = e.order()
        if order not in (2, 4):
            raise ValueError(f"the highest derivative must be of order 2 or 4 (got {order})")
        if order == 4 and e.n_grid is not None and e.n_grid > 64:
            raise ValueError(
                "4th-order eigen problems use at most 64 points: the 4th-derivative matrix grows like N^8 and rounding "
                "error then dominates (32 points already give about 1e-9)"
            )
        ok = {2: {"dirichlet", "neumann", "periodic"}, 4: {"pinned", "clamped", "free"}}[order]
        for side, bc in (("left", e.left), ("right", e.right)):
            if bc.type not in ok:
                raise ValueError(
                    f"{side} boundary '{bc.type}' does not fit an order-{order} problem; use one of {sorted(ok)}"
                )
        if (e.left.type == "periodic") != (e.right.type == "periodic"):
            raise ValueError("periodic must be set on both ends")
        params = [p.name for p in self.parameters]
        taken = {e.space_var, e.function, e.eigenvalue_name, "lam"}
        if set(params) & taken:
            raise ValueError(f"parameter names clash with {sorted(set(params) & taken)}")
        syms = make_symbols([e.space_var, *params])
        for side, terms in (("A", e.A), ("B", e.B)):
            for t in terms:
                try:
                    parse_equation(t.coef, syms, context=f"coefficient of order {t.order} in {side}")
                except ParseError as exc:
                    raise ValueError(f"{exc} (coefficients may use {e.space_var} and parameters)") from None
        lam_syms = make_symbols(sorted({"lam", e.eigenvalue_name}) + params)
        for vt in self._all_targets():
            if vt.metric != ValidationMetric.eigenvalue:
                raise ValueError(f"check '{vt.quantity}': eigen models support only the eigenvalue metric")
            if vt.mode is None:
                raise ValueError(f"check '{vt.quantity}' needs mode (1 = lowest eigenvalue)")
            if vt.mode > e.n_modes:
                raise ValueError(f"check '{vt.quantity}' asks for mode {vt.mode} but n_modes is {e.n_modes}")
            if vt.expression:
                try:
                    parse_equation(vt.expression, lam_syms, context="eigenvalue check expression")
                except ParseError as exc:
                    raise ValueError(f"{exc} (use lam or {e.eigenvalue_name} for the eigenvalue)") from None
        if self.reference_curves or self.conserved or self.nonnegative:
            raise ValueError("reference curves, conserved and nonnegative are not used for eigen models")
        self._check_thresholds()
        return self


    def _check_pde(self) -> "ModelSpec":
        if self.events:
            raise ValueError("events are only for kind 'ode'")
        if self.pde is None:
            raise ValueError("kind is 'pde1d' but pde is missing")
        if self.state_variables or self.equations:
            raise ValueError("a pde1d model uses pde.fields and pde.equations; leave state_variables and equations empty")
        p = self.pde
        field_names = [f.name for f in p.fields]
        param_names = [q.name for q in self.parameters]
        taken = field_names + p.derivative_names() + [p.space_var, self.independent_var]
        clash = set(param_names) & set(taken)
        if clash:
            raise ValueError(f"parameter names clash with fields, derivatives or variables: {sorted(clash)}")
        if len(set(param_names)) != len(param_names):
            raise ValueError("duplicate parameter names")
        if p.space_var == self.independent_var:
            raise ValueError("space and time variables must have different names")
        for vt in self._all_targets():
            if vt.metric == ValidationMetric.lyapunov:
                raise ValueError("the lyapunov metric is for ODE models and maps")
            if vt.metric == ValidationMetric.orbit_period:
                raise ValueError("the orbit_period metric is for maps")
            needs_x = vt.metric not in (ValidationMetric.equilibrium_value, ValidationMetric.front_speed)
            if needs_x and vt.at_x is None:
                raise ValueError(f"PDE check '{vt.quantity}' needs at_x: the position where it is measured")
            if vt.at_x is not None and not (p.x_min <= vt.at_x <= p.x_max):
                raise ValueError(f"at_x {vt.at_x} is outside the domain [{p.x_min}, {p.x_max}]")
        for c in self.reference_curves:
            if (c.at_x is None) == (c.at_time is None):
                raise ValueError(f"PDE curve '{c.label}' needs exactly one of at_x (time series) or at_time (profile)")
        return self


# ---------- API request / response ----------


class SimulateRequest(BaseModel):
    spec: Optional[ModelSpec] = Field(default=None, description="If omitted, the pendulum example is used")
    params: dict[str, float] = Field(default_factory=dict, description="Parameter overrides")
    initial: dict[str, float] = Field(default_factory=dict, description="Initial condition overrides")
    t_end: Optional[float] = None
    n_points: Optional[int] = Field(default=None, ge=2, le=MAX_POINTS)
    refine_check: bool = Field(
        default=False, description="PDE only: also re-solve on a finer grid and report how much the answer changes"
    )
    chaos_check: bool = Field(default=False, description="Also test for chaos (a second run and a Lyapunov exponent)")
    node_window: Optional[tuple[float, float]] = Field(
        default=None, description="Networks only: send per-node values for this time range only, in full detail"
    )


class ValidationResult(BaseModel):
    checkable: bool
    quantity: str = ""
    units: str = ""
    location_in_paper: str = ""
    at_time: Optional[float] = None
    note: str = ""
    metric: Optional[str] = None
    expression: Optional[str] = None
    expected: Optional[float] = None
    computed: Optional[float] = None
    error: Optional[float] = Field(default=None, description="Relative error, or absolute if expected is 0")
    error_kind: Optional[str] = Field(default=None, description="'relative' or 'absolute'")
    tolerance: Optional[float] = None
    loose_tolerance: bool = False
    tolerance_reason: Optional[str] = None
    tolerance_source: Optional[str] = Field(default=None, description="spec, printed digits, or default")
    event: Optional[str] = None
    mode: Optional[int] = None
    passed: Optional[bool] = None
    level: Optional[Literal["text", "quote", "scan", "figure", "none", "unchecked"]] = Field(
        default=None, description="Where the paper's number came from (see provenance.py). None: a model without sources"
    )
    level_text: str = ""
    counted: bool = Field(default=True, description="Does this check count in the score?")
    band: Optional[list[float]] = Field(default=None, description="Figure values: the range compared with")
    in_band: Optional[bool] = None
    comparable: bool = Field(default=True, description="False: a late value of a chaotic run, which nothing can reproduce")


class ChaosMeasure(BaseModel):
    label: str
    metric: str
    expression: Optional[str] = None
    value: float
    halves: list[float] = Field(description="The same measure on the first and the second half of the settled run")


class ChaosInfo(BaseModel):
    """Only present if the motion was found to be chaotic at the current values."""

    exponent: float
    halves: list[float]
    fair_until: Optional[float] = Field(default=None, description="Time after which runs differ by 1% of the range")
    start_gap: float = Field(description="Relative difference in the starts of the test run")
    text: str
    measures: list[ChaosMeasure] = Field(default_factory=list, description="What does not depend on the exact start")


class FixedPoint(BaseModel):
    coords: dict[str, float]
    eigenvalues: list[list[float]] = Field(description="[real, imag] pairs of the Jacobian's eigenvalues")
    classification: str
    stability: str = Field(description="stable, unstable, marginal, or unknown (delay equations)")
    hyperbolic: bool


class AnalysisResult(BaseModel):
    autonomous: bool
    state_order: list[str]
    jacobian: list[list[str]] = Field(default_factory=list, description="Symbolic Jacobian, rows = equations")
    fixed_points: list[FixedPoint] = Field(default_factory=list)
    continuum: bool = False
    discrete: bool = Field(default=False, description="True for maps: stable means every |eigenvalue| < 1")
    note: str = ""


class CurveComparison(BaseModel):
    label: str
    expression: str
    kind: str
    source: str
    checkable: bool
    note: str = ""
    nrmse: Optional[float] = Field(default=None, description="RMS difference / range of the paper curve")
    verdict: Optional[str] = Field(default=None, description="close (<=5%), fair (<=15%) or poor")
    points_used: int = 0
    paper_t: list[float] = Field(default_factory=list)
    paper_y: list[float] = Field(default_factory=list)
    sim_y: list[float] = Field(default_factory=list, description="The simulated expression along sim_axis")
    axis: Literal["t", "x"] = "t"
    sim_axis: list[float] = Field(default_factory=list)
    is_check: bool = Field(default=False, description="True for tables: counted as a pass/fail check")
    passed: Optional[bool] = None
    tolerance: Optional[float] = None
    max_error: Optional[float] = Field(default=None, description="Largest single-row difference / value range")


class SanityResult(BaseModel):
    kind: Literal["conservation", "nonnegative", "grid_refinement", "nodes"]
    label: str
    passed: Optional[bool] = None
    value: Optional[float] = Field(default=None, description="drift, minimum value, or relative change")
    tolerance: Optional[float] = None
    note: str = ""


class SweepRequest(BaseModel):
    spec: ModelSpec
    parameter: str
    low: float
    high: float
    n: int = Field(default=100, ge=2, le=200)
    mode: Literal["bifurcation", "measure"] = "bifurcation"
    variable: Optional[str] = Field(default=None, description="bifurcation mode: the state to plot")
    measure: Optional[SweepMeasure] = Field(default=None, description="measure mode: what to measure per run")
    params: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)
    t_end: Optional[float] = None


class ThresholdRequest(BaseModel):
    spec: ModelSpec
    params: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)


class ThresholdResult(BaseModel):
    quantity: str
    parameter: str
    expected: float
    found: bool
    value: Optional[float] = None
    uncertainty: Optional[float] = None
    error: Optional[float] = None
    tolerance: Optional[float] = None
    passed: Optional[bool] = None
    note: str = ""
    level: Optional[str] = None
    level_text: str = ""
    counted: bool = True
    coarse: list[list[Optional[float]]] = Field(default_factory=list, description="[parameter, measure] of the first pass")


class DiagnoseRequest(BaseModel):
    spec: ModelSpec
    check: int = Field(ge=0, description="Index of the failed check in validation_targets")
    params: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)
    t_end: Optional[float] = None


class DiagnosisTest(BaseModel):
    id: Literal["sliders", "solver", "rounding", "start", "method"]
    title: str
    status: Literal["can_explain", "partly", "not_enough", "not_tested"]
    text: str
    low: Optional[float] = Field(default=None, description="Smallest value of the check seen in this test")
    high: Optional[float] = None
    witness: dict[str, float] = Field(default_factory=dict, description="Values at which the check passes")
    runs: int = 0


class Diagnosis(BaseModel):
    """Possible reasons for one failed check. It never changes the check's result."""

    check: int
    quantity: str
    expected: Optional[float] = None
    computed: Optional[float] = None
    failed: bool = True
    summary: str
    tests: list[DiagnosisTest] = Field(default_factory=list)
    runs: int = 0
    seconds: float = 0.0


class EigenOutput(BaseModel):
    x: list[float]
    values: list[float]
    modes: list[list[float]]
    potential: Optional[list[Optional[float]]] = None
    dropped: int = 0


class Poincare(BaseModel):
    section: str
    axes: list[str]
    x: list[float]
    y: list[float]
    t: list[float]


class Cobweb(BaseModel):
    x: list[float]
    fx: list[float]


# ---- unit consistency (v3.7) ------------------------------------------------------------


class UnitIssue(BaseModel):
    severity: Literal["mismatch", "conversion", "unnamed", "note", "info"] = Field(
        description="mismatch: dimensions disagree; conversion: same dimension, different scale (a missing "
        "factor); unnamed: cannot be checked because numbers in the equation seem to carry units; note: worth a look; info: what the checker assumed"
    )
    where: str
    message: str
    suggestion: Optional[str] = None


class UnitReport(BaseModel):
    """Result of the dimensional check. Warnings only: it never blocks a simulation."""

    status: Literal["ok", "warnings", "unchecked"]
    time_units: Optional[str] = Field(default=None, description="Units used for the independent variable")
    time_units_inferred: bool = False
    space_units: Optional[str] = None
    space_units_inferred: bool = False
    all_dimensionless: bool = False
    checked: int = Field(default=0, description="Comparisons the checker could make")
    unchecked: int = Field(default=0, description="Comparisons skipped because some units are unknown")
    issues: list[UnitIssue] = Field(default_factory=list)


class DimensionlessGroup(BaseModel):
    expression: str
    value: Optional[float] = None
    exponents: dict[str, int]
    note: str = ""


class Scale(BaseModel):
    expression: str
    value: float
    units: str


class RescaledRate(BaseModel):
    parameter: str
    expression: str
    value: float


class RescaleRequest(BaseModel):
    spec: ModelSpec
    params: dict[str, float] = Field(default_factory=dict)


class RescaleResponse(BaseModel):
    message: str
    groups: list[DimensionlessGroup] = Field(default_factory=list)
    time_scales: list[Scale] = Field(default_factory=list)
    length_scales: list[Scale] = Field(default_factory=list)
    spread: Optional[float] = Field(default=None, description="Largest time scale / smallest")
    reference: Optional[Scale] = None
    rescaled_rates: list[RescaledRate] = Field(default_factory=list)
    hints: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list, description="Parameters left out (units unknown)")


class NetworkOutput(BaseModel):
    """Per-node results of a network model. `t` is a thinned copy of the run's times."""

    size: int
    t: list[float]
    fields: dict[str, list[list[float]]] = Field(description="Field -> one row per time, one column per node")
    node_parameters: dict[str, list[float]] = Field(default_factory=dict, description="Name -> value per node")
    frames_per_cycle: Optional[float] = Field(
        default=None, description="Frames per oscillation of a fast node. Below about 5 the motion on screen can mislead"
    )


class SimulateResponse(BaseModel):
    success: bool
    message: str
    t: list[float]
    states: dict[str, list[float]]
    params_used: dict[str, float]
    initial_used: dict[str, float]
    validations: list[ValidationResult] = Field(default_factory=list)
    analysis: Optional[AnalysisResult] = None
    curves: list[CurveComparison] = Field(default_factory=list)
    x: list[float] = Field(default_factory=list, description="PDE models: the space grid")
    fields: dict[str, list[list[float]]] = Field(
        default_factory=dict, description="PDE models: field values, one row per saved time, one column per x"
    )
    sanity: list[SanityResult] = Field(default_factory=list)
    chaos: Optional[ChaosInfo] = Field(default=None, description="Set only if the motion is chaotic")
    chaos_possible: bool = Field(default=False, description="Not tested, but this kind of model can be chaotic: ask again with chaos_check")
    cobweb: Optional[Cobweb] = Field(default=None, description="1D maps: f(x) sampled over the orbit's range")
    energy: list[float] = Field(default_factory=list, description="Hamiltonian models: H along the saved times")
    poincare: Optional[Poincare] = None
    events: dict[str, list[float]] = Field(default_factory=dict, description="Event name -> times it fired")
    spread: dict[str, list[float]] = Field(
        default_factory=dict, description="Stochastic models: standard deviation across paths at each time"
    )
    samples: dict[str, list[list[float]]] = Field(
        default_factory=dict, description="Stochastic models: a few individual paths, for display"
    )
    paths: int = 0
    eigen: Optional[EigenOutput] = None
    network: Optional[NetworkOutput] = None
    derived_equations: list[Equation] = Field(
        default_factory=list, description="Hamiltonian models: the equations of motion the app derived from H"
    )
    units: Optional[UnitReport] = None


class TokenUsage(BaseModel):
    input_tokens: int
    output_tokens: int


class ExtractResponse(BaseModel):
    spec: ModelSpec
    attempts: int
    model: str
    usage: TokenUsage
    warnings: list[str] = Field(default_factory=list)
    attempt_errors: list[str] = Field(
        default_factory=list, description="What went wrong on earlier attempts that Claude then fixed"
    )
    citations: Optional[CitationReport] = None


class VerifyCitationsResponse(BaseModel):
    spec: ModelSpec
    citations: CitationReport
    warnings: list[str] = Field(default_factory=list)


class ExampleInfo(BaseModel):
    id: str
    title: str
    extractable: bool


class AskMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AskRequest(BaseModel):
    spec: ModelSpec
    question: str = Field(min_length=1, max_length=1000)
    params: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)
    t_end: Optional[float] = None
    history: list[AskMessage] = Field(default_factory=list, max_length=20)


class AskResponse(BaseModel):
    answer: str
    model: str
    usage: TokenUsage
