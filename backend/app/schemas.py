"""Pydantic models for the model spec and the /simulate API.

The ModelSpec is the contract between Claude (Phase 2) and the solver.
Anything that passes validation here is safe to hand to the parser.
"""

from __future__ import annotations

import keyword
import re
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_POINTS = 5000
LOOSE_TOLERANCE = 0.05  # above this a validation target needs a written reason
MAX_TARGETS = 3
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


class StateVariable(BaseModel):
    name: str
    description: str = ""
    units: str = ""
    initial_value: float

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


class Assumption(BaseModel):
    target: str = Field(description="What this applies to, e.g. 'initial value of theta'")
    value: str = Field(description="The assumed value or choice")
    reason: str
    reviewed: bool = Field(
        default=False, description="Set by the user in the app after checking it. Always false when extracting."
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
        "first_local_max, time_of_first_local_max, final_value, value_at (needs at_time)",
    )
    at_time: Optional[float] = Field(default=None, description="Only for metric value_at")

    @model_validator(mode="after")
    def _at_time(self) -> "ValidationTarget":
        if self.metric == ValidationMetric.value_at and self.at_time is None:
            raise ValueError("validation metric value_at needs at_time")
        if self.tolerance is not None and self.tolerance < 0:
            raise ValueError("validation tolerance must be >= 0")
        if self.tolerance is not None and self.tolerance > LOOSE_TOLERANCE and not (self.tolerance_reason or "").strip():
            raise ValueError(
                f"validation tolerance {self.tolerance} is above {LOOSE_TOLERANCE}; give tolerance_reason "
                "explaining why the paper's number is that imprecise, or use a tighter tolerance. If the "
                "simulation is expected to differ from the paper, say so in the confidence note instead."
            )
        return self


class ConfidenceLevel(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class Confidence(BaseModel):
    level: ConfidenceLevel
    note: str = ""


class ModelSpec(BaseModel):
    title: str
    extractable: bool = True
    not_extractable_reason: Optional[str] = None
    independent_var: str = "t"
    state_variables: list[StateVariable] = Field(default_factory=list)
    parameters: list[Parameter] = Field(default_factory=list)
    equations: list[Equation] = Field(default_factory=list)
    time_span: Optional[TimeSpan] = None
    solver_hints: SolverHints = Field(default_factory=SolverHints)
    assumptions: list[Assumption] = Field(default_factory=list)
    validation_targets: list[ValidationTarget] = Field(
        default_factory=list,
        max_length=MAX_TARGETS,
        description=f"1 to {MAX_TARGETS} independent numbers printed in the paper that the simulation "
        "should reproduce, e.g. a peak's time and its height. Empty if the paper reports none.",
    )
    confidence: Confidence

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

        if not self.state_variables:
            raise ValueError("model has no state variables")
        if self.time_span is None:
            raise ValueError("model has no time_span")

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

        return self


# ---------- API request / response ----------


class SimulateRequest(BaseModel):
    spec: Optional[ModelSpec] = Field(default=None, description="If omitted, the pendulum example is used")
    params: dict[str, float] = Field(default_factory=dict, description="Parameter overrides")
    initial: dict[str, float] = Field(default_factory=dict, description="Initial condition overrides")
    t_end: Optional[float] = None
    n_points: Optional[int] = Field(default=None, ge=2, le=MAX_POINTS)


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
    passed: Optional[bool] = None


class SimulateResponse(BaseModel):
    success: bool
    message: str
    t: list[float]
    states: dict[str, list[float]]
    params_used: dict[str, float]
    initial_used: dict[str, float]
    validations: list[ValidationResult] = Field(default_factory=list)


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


class ExampleInfo(BaseModel):
    id: str
    title: str
    extractable: bool
