"""Suggest a dimensionless form of a model (Buckingham pi), on request.

From the declared units of the parameters this builds the dimension matrix
(one row per base dimension, one column per parameter) and finds its integer
null space with SymPy's exact rational arithmetic. Each null vector is a
product of parameter powers with no units: a dimensionless group such as
R0 = beta/gamma or g*T^2/L. The basis is not unique, so it is reduced
greedily towards small exponents, which usually gives the groups a physicist
would write down.

It also lists the natural time (and length) scales that one or two
parameters form (1/gamma, sqrt(L/g), ...). If they span more than three orders
of magnitude the model is probably stiff, and it says so.

Suggestions only: the spec is never rewritten.
"""

from __future__ import annotations

import itertools
import math
from fractions import Fraction
from typing import Any, Optional

import sympy as sp

from .schemas import DimensionlessGroup, ModelSpec, RescaledRate, RescaleResponse, Scale
from .units import Q, check_units, fmt, is_dimless, parse_units, same_dim

STIFF_SPREAD = 1e3
MAX_PARAMS = 20


def _expr(exps: dict[str, Fraction]) -> str:
    """beta/gamma, g*T^2/L, sqrt(L/g), 1/gamma."""
    exps = {k: Fraction(v) for k, v in exps.items() if v}
    if not exps:
        return "1"
    if any(v.denominator != 1 for v in exps.values()):
        inner = _expr({k: v * 2 for k, v in exps.items()})
        return f"sqrt({inner})"

    def part(items: list[tuple[str, Fraction]]) -> str:
        return "*".join(k if abs(v) == 1 else f"{k}^{abs(v)}" for k, v in items)

    num = [(k, v) for k, v in exps.items() if v > 0]
    den = [(k, v) for k, v in exps.items() if v < 0]
    top = part(num) or "1"
    if not den:
        return top
    bottom = part(den)
    return f"{top}/({bottom})" if len(den) > 1 else f"{top}/{bottom}"


def _value(qs: dict[str, Any], exps: dict[str, Fraction]) -> Optional[float]:
    try:
        v = 1.0
        for k, e in exps.items():
            v *= float(qs[k].to_base_units().magnitude) ** float(e)
        return v if math.isfinite(v) else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def _reduce(vecs: list[list[int]]) -> list[list[int]]:
    """Greedy basis reduction: replace v_i by v_i +- c*v_j when that lowers the sum of |exponents|."""
    vecs = [list(v) for v in vecs]
    norm = lambda v: sum(abs(x) for x in v)  # noqa: E731
    for _ in range(30):
        changed = False
        for i, j in itertools.permutations(range(len(vecs)), 2):
            for c in (1, -1, 2, -2):
                cand = [a + c * b for a, b in zip(vecs[i], vecs[j])]
                if any(cand) and norm(cand) < norm(vecs[i]):
                    vecs[i] = cand
                    changed = True
        if not changed:
            break
    out = []
    for v in vecs:
        g = math.gcd(*[abs(x) for x in v if x]) or 1
        v = [x // g for x in v]
        # Orientation: the parameter with the largest power goes on top (c^2/(m*k), b^2*L/g);
        # with equal powers the first one does (beta/gamma).
        lead = max(v, key=abs)
        out.append([-x for x in v] if lead < 0 else v)
    return sorted(out, key=lambda v: (sum(abs(x) for x in v), [-abs(x) for x in v]))


def _scales(names: list[str], qs: dict[str, Any], target: Any) -> list[tuple[str, dict, Any]]:
    """Products of one or two parameters (exponents +-1, +-1/2) with the dimension of target."""
    out = []
    pows = [Fraction(1), Fraction(-1), Fraction(1, 2), Fraction(-1, 2)]
    singles = [((n,), (e,)) for n in names for e in pows + [Fraction(2), Fraction(-2)]]

    def fits(combo, es) -> Any:
        q = Q(1.0)
        for n, e in zip(combo, es):
            q = q * qs[n] ** float(e)
        return q if same_dim(q, target) else None

    # A pair is only listed when neither parameter makes a scale on its own: sqrt(L/g) yes,
    # sqrt(1/(beta*gamma)) no (it is just the geometric mean of 1/beta and 1/gamma).
    alone = {c[0] for c, es in singles if fits(c, es) is not None}
    pairs = [((a, b), (ea, eb)) for a, b in itertools.combinations(names, 2) if a not in alone and b not in alone
             for ea in pows for eb in pows]
    for combo, es in singles + pairs:
        try:
            q = Q(1.0)
            for n, e in zip(combo, es):
                q = q * qs[n] ** float(e)
            if same_dim(q, target):
                out.append((_expr(dict(zip(combo, es))), dict(zip(combo, es)), q))
        except Exception:
            continue
    return out


def _scale_list(names: list[str], qs: dict[str, Any], unit: Any) -> list[Scale]:
    seen: list[Scale] = []
    for text, _, q in _scales(names, qs, unit):
        try:
            v = float((q / unit).to("dimensionless").magnitude)
        except Exception:
            continue
        if not (math.isfinite(v) and v > 0):
            continue
        if any(abs(s.value - v) <= 1e-9 * v for s in seen):
            continue  # same scale written another way: keep the first (simplest)
        seen.append(Scale(expression=text, value=v, units=fmt(unit)))
    return sorted(seen, key=lambda s: s.value)


def rescale(spec: ModelSpec, params: Optional[dict[str, float]] = None) -> RescaleResponse:
    params = params or {}
    report = check_units(spec)
    qs: dict[str, Any] = {}
    skipped: list[str] = []
    for p in spec.parameters[:MAX_PARAMS]:
        u = parse_units(p.units).q
        val = params.get(p.name, p.default)
        if u is None or val == 0:
            skipped.append(p.name)
            continue
        qs[p.name] = abs(val) * u  # sign does not change units; groups use magnitudes
    names = list(qs)
    if not names:
        return RescaleResponse(message="No parameter has units the checker understands, so there is nothing to "
                               "rescale.", skipped=skipped)
    dimensional = [n for n in names if not is_dimless(qs[n])]
    if not dimensional:
        return RescaleResponse(
            message="Every parameter is already dimensionless, so the model is in dimensionless form.",
            groups=[DimensionlessGroup(expression=n, value=qs[n].to("dimensionless").magnitude, exponents={n: 1},
                                       note="already dimensionless") for n in names],
            skipped=skipped,
        )

    # Dimension matrix and its integer null space.
    dims = sorted({d for n in names for d in qs[n].dimensionality})
    M = sp.Matrix([[sp.Rational(str(float(qs[n].dimensionality.get(d, 0)))) for n in names] for d in dims])
    basis = []
    for v in M.nullspace():
        den = sp.ilcm(*[sp.fraction(x)[1] for x in v]) if len(v) else 1
        basis.append([int(x * den) for x in v])
    groups = []
    for vec in _reduce(basis) if basis else []:
        exps = {n: Fraction(e) for n, e in zip(names, vec) if e}
        note = "already dimensionless" if len(exps) == 1 and list(exps.values())[0] == 1 else ""
        groups.append(DimensionlessGroup(expression=_expr(exps), value=_value(qs, exps),
                                         exponents={k: int(v) for k, v in exps.items()}, note=note))

    out = RescaleResponse(
        message=f"{len(names)} parameters with units, {len(names) - M.rank()} independent dimensionless "
        f"group{'s' if len(names) - M.rank() != 1 else ''}. Any dimensionless form of the model depends on the "
        "parameters only through these.",
        groups=groups,
        skipped=skipped,
    )

    # Natural scales.
    T = parse_units(report.time_units).q if report.time_units else None
    if T is not None and not is_dimless(T):
        out.time_scales = _scale_list(dimensional, qs, T)
    X = parse_units(report.space_units).q if report.space_units else None
    if X is not None and not is_dimless(X):
        out.length_scales = _scale_list(dimensional, qs, X)

    ts = out.time_scales
    if len(ts) >= 2:
        out.spread = ts[-1].value / ts[0].value
        if out.spread > STIFF_SPREAD:
            out.hints.append(
                f"Time scales span a factor of {out.spread:.2g} ({ts[0].expression} = {ts[0].value:.3g} to "
                f"{ts[-1].expression} = {ts[-1].value:.3g} {ts[0].units}). A system like this is usually stiff."
                + ("" if spec.solver_hints.stiff else " Consider setting solver_hints.stiff = true (BDF/Radau).")
            )
    if ts:
        simple = [s for s in ts if "*" not in s.expression and "sqrt" not in s.expression] or ts
        ref = simple[len(simple) // 2]
        out.reference = ref
        for n in dimensional:
            try:
                rate = qs[n] * (ref.value * T)
                if is_dimless(rate):
                    v = float(rate.to("dimensionless").magnitude)
                    out.rescaled_rates.append(RescaledRate(parameter=n, expression=f"{n}*τ", value=v))
            except Exception:
                continue
        t_end = spec.time_span.t_end if spec.time_span else None
        if t_end:
            out.hints.append(
                f"With τ = {ref.expression} = {ref.value:.4g} {ref.units} as the unit of time, the run lasts "
                f"{t_end / ref.value:.4g} τ, and each rate r becomes r·τ (listed below)."
            )
    return out
