"""Fixed points and their linear stability, computed from the extracted equations.

Root finding is numeric and seeded from the simulated trajectory (plus the
origin and the initial condition), so it works for non-polynomial right-hand
sides like sin(theta) where symbolic solving can hang. The Jacobian is exact
(SymPy), and stability comes from its eigenvalues at each fixed point.

What this deliberately does not try to do: prove that every fixed point was
found. Seeds come from where the system actually goes, which finds the ones
that matter for the dynamics on screen; the note says so.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import sympy as sp
from scipy.optimize import root

from .parser import make_symbols, parse_equation
from .schemas import AnalysisResult, FixedPoint, ModelSpec
from .solver import SimulationResult

MAX_STATES = 10
MAX_POINTS = 8
N_TRAJECTORY_SEEDS = 20


def _classify(eig: np.ndarray) -> tuple[str, str, bool]:
    """Returns (classification, stability, hyperbolic)."""
    scale = 1.0 + float(np.max(np.abs(eig))) if eig.size else 1.0
    tol = 1e-7 * scale
    re, im = eig.real, eig.imag
    complex_pair = bool(np.any(np.abs(im) > tol))
    zero = np.abs(re) <= tol

    if np.any(zero):
        # A positive real part means unstable even if other eigenvalues sit on the axis
        # (e.g. the saddle-centers of Hamiltonian systems, eigenvalues +-a and +-ib).
        if np.any(re > tol):
            return ("saddle-center" if complex_pair else "non-hyperbolic saddle"), "unstable", False
        if np.all(zero) and np.all(np.abs(im) > tol):
            return "center (linear)", "marginal", False
        return "non-hyperbolic", "marginal", False
    if len(eig) == 1:
        return ("stable" if re[0] < 0 else "unstable"), ("stable" if re[0] < 0 else "unstable"), True
    if np.all(re < 0):
        return ("stable focus" if complex_pair else "stable node"), "stable", True
    if np.all(re > 0):
        return ("unstable focus" if complex_pair else "unstable node"), "unstable", True
    return ("saddle-focus" if complex_pair else "saddle"), "unstable", True


def _classify_map(eig: np.ndarray) -> tuple[str, str, bool]:
    """Fixed point of a map: stable if every |eigenvalue| < 1. Returns (classification, stability, hyperbolic)."""
    mod = np.abs(eig)
    tol = 1e-7
    if np.any(np.abs(mod - 1.0) <= tol):
        return "non-hyperbolic (|λ| = 1)", "marginal", False
    complex_pair = bool(np.any(np.abs(eig.imag) > tol))
    flip = bool(np.any((np.abs(eig.imag) <= tol) & (eig.real < 0)))
    if np.all(mod < 1):
        kind = "stable focus" if complex_pair else "stable node"
        return kind + (" (orbit alternates sides)" if flip and not complex_pair else ""), "stable", True
    if np.all(mod > 1):
        kind = "unstable focus" if complex_pair else "unstable node"
        return kind + (" (orbit alternates sides)" if flip and not complex_pair else ""), "unstable", True
    return "saddle", "unstable", True


def _slopes(F, x: np.ndarray) -> np.ndarray:
    """Jacobian of F at x by finite differences. NaN where the slope does not exist (for example sqrt(|x|) at 0).

    For formulas that are 0/0 at a point where the slope is fine: SymPy writes d(x*y)**2/dx as 2*(x*y)**2/x.
    """
    n = len(x)
    out = np.full((n, n), np.nan)
    f0 = F(x)
    for j in range(n):
        got = []
        for h in (1e-5, 1e-7):
            for sign in (1.0, -1.0):
                step = sign * h * (1.0 + abs(x[j]))
                y = x.copy()
                y[j] += step
                got.append((F(y) - f0) / step)
        g = np.array(got)
        mid = (g[0] + g[1]) / 2
        # Both sides and both step sizes must agree, or there is no slope to report.
        ok = np.all(np.isfinite(g), axis=0) & (np.ptp(g, axis=0) <= 1e-3 * (1.0 + np.abs(mid)))
        out[ok, j] = mid[ok]
    return out


def analyze(
    spec: ModelSpec, params: dict[str, float], result: Optional[SimulationResult] = None
) -> Optional[AnalysisResult]:
    if not spec.extractable:
        return None
    if spec.kind == "eigen":
        return None  # no dynamics: the spectrum is the result
    if spec.kind == "network":
        return AnalysisResult(
            autonomous=False, state_order=[], note="Fixed-point analysis is not available for network models yet."
        )
    if spec.kind == "pde1d":
        return AnalysisResult(
            autonomous=False,
            state_order=[],
            note="Fixed-point analysis here is for ODE models. For a PDE, a steady state shows up in the Profile "
            "tab as a profile that stops changing, and in the Heatmap as horizontal bands.",
        )

    state_names = [s.name for s in spec.state_variables]
    param_names = [p.name for p in spec.parameters]
    tvar = spec.independent_var
    syms = make_symbols([tvar, *state_names, *param_names])
    xs = [syms[n] for n in state_names]

    rhs = {e.state: e.rhs for e in spec.equations}
    discrete = spec.kind == "map"
    from .solver import equation_exprs

    exprs = equation_exprs(spec, syms)  # delays replaced by the current state: right for equilibria
    jac_sym = sp.Matrix(exprs).jacobian(xs)
    # A map's fixed points solve f(x) = x, i.e. roots of f(x) - x; the Jacobian shown and used for
    # stability is still that of f itself.
    root_exprs = [e - x for e, x in zip(exprs, xs)] if discrete else exprs
    jac_strings = [[str(jac_sym[i, j]) for j in range(len(xs))] for i in range(len(xs))]

    if len(xs) > MAX_STATES:
        return AnalysisResult(
            autonomous=True,
            state_order=state_names,
            jacobian=jac_strings,
            note=f"Skipped: more than {MAX_STATES} state variables.",
        )

    if any(syms[tvar] in e.free_symbols for e in exprs):
        return AnalysisResult(
            autonomous=False,
            state_order=state_names,
            jacobian=jac_strings,
            discrete=discrete,
            note=f"The equations depend explicitly on {tvar} (e.g. a periodic drive), so there are no fixed "
            "points in the usual sense. Look for periodic orbits instead (a Poincaré section is the standard tool).",
        )

    subs = {syms[n]: sp.Float(params[n]) for n in param_names}
    f_num = sp.lambdify(xs, [e.subs(subs) for e in root_exprs], modules="numpy")
    j_num = sp.lambdify(xs, jac_sym.subs(subs), modules="numpy")
    eye = np.eye(len(xs))

    def F(x: np.ndarray) -> np.ndarray:
        return np.asarray(f_num(*x), dtype=float)

    def J(x: np.ndarray) -> np.ndarray:
        """Jacobian of f (the map itself, or the ODE right-hand side)."""
        with np.errstate(all="ignore"):
            m = np.array(j_num(*x), dtype=float).reshape(len(xs), len(xs))
            bad = ~np.isfinite(m)
            if np.any(bad):
                m[bad] = _slopes(F, np.asarray(x, dtype=float))[bad]
        return m

    def JF(x: np.ndarray) -> np.ndarray:
        """Jacobian of the function whose roots are the fixed points."""
        return J(x) - eye if discrete else J(x)

    seeds: list[np.ndarray] = [np.zeros(len(xs))]
    seeds.append(np.array([s.initial_value for s in spec.state_variables], dtype=float))
    if result is not None:
        traj = np.vstack([result.states[n] for n in state_names]).T
        idx = np.linspace(0, len(traj) - 1, N_TRAJECTORY_SEEDS).astype(int)
        seeds.extend(traj[idx])
        # Many physical models are symmetric under x -> -x (Lorenz, Duffing,
        # pendulum). The trajectory may visit only one wing, so also try the
        # mirror images; that finds the partner fixed point cheaply.
        seeds.extend(-traj[idx])
        # The trajectory can stay inside a potential well and never come near the saddles
        # that bound it (Henon-Heiles, a pendulum's inverted position). Seeds pushed further
        # out along the same directions find those too.
        seeds.extend(3.0 * traj[idx[::2]])
        seeds.extend(-3.0 * traj[idx[::2]])

    found: list[np.ndarray] = []
    with np.errstate(all="ignore"):
        for x0 in seeds:
            try:
                sol = root(F, x0, jac=JF, method="hybr")
            except Exception:  # singular Jacobian, overflow, etc.
                continue
            x = sol.x
            if not np.all(np.isfinite(x)):
                continue
            scale = 1.0 + float(np.max(np.abs(x)))
            if float(np.max(np.abs(F(x)))) > 1e-8 * scale:
                continue
            if any(np.max(np.abs(x - y)) <= 1e-6 * scale for y in found):
                continue
            found.append(x)

    if result is not None and found:
        # Periodic potentials (cos theta) have copies of every fixed point every 2 pi. Keep the ones
        # near where the motion happens: within 3x the trajectory's extent.
        reach = 3.0 * float(np.max(np.abs(traj))) + 1e-9
        # A force that fades with distance (gravity, 1/x^2) sends the root finder off to 1e40, where
        # it is zero to rounding. That is "infinity", not a place where the system can rest.
        found = [x for x in found if float(np.max(np.abs(x))) <= 1e6 * (1.0 + reach)]
        found = [x for x in found if float(np.max(np.abs(x))) <= reach] or found

    points: list[FixedPoint] = []
    for x in sorted(found, key=lambda v: float(np.linalg.norm(v))):
        jac_here = J(x)
        if np.all(np.isfinite(jac_here)):
            eig = np.linalg.eigvals(jac_here)
            cls, stab, hyp = _classify_map(eig) if discrete else _classify(eig)
        else:
            eig = np.array([])
            cls, stab, hyp = "equilibrium (the equations have no slope here, so stability is not computed)", "unknown", False
        points.append(
            FixedPoint(
                coords={n: float(v) for n, v in zip(state_names, x)},
                eigenvalues=[[float(e.real), float(e.imag)] for e in eig],
                classification=cls,
                stability=stab,
                hyperbolic=hyp,
            )
        )

    # Many non-hyperbolic points usually means a whole line/plane of equilibria
    # (e.g. SIR: every state with I = 0 is at rest). Report a few, not dozens.
    # A zero eigenvalue is the signature of a continuum; other non-hyperbolic points (centers,
    # saddle-centers) are isolated and are kept.
    def has_zero_eig(p: FixedPoint) -> bool:
        if not p.eigenvalues:
            return False
        lam = np.array([complex(a, b) for a, b in p.eigenvalues])
        return bool(np.any(np.abs(lam) <= 1e-7 * (1.0 + float(np.max(np.abs(lam))))))

    non_hyp = [p for p in points if has_zero_eig(p)]
    continuum = len(non_hyp) > 3
    note = "Fixed points found by numeric root finding seeded along the simulated trajectory."
    if discrete:
        note += (
            " For a map, a fixed point satisfies f(x) = x and is stable when every eigenvalue of the "
            "Jacobian has |λ| < 1. Periodic orbits (2-cycles and longer) are not fixed points; use the orbit_period check."
        )
    if continuum:
        note += (
            " Many non-isolated equilibria were found: the model has a continuum of rest states "
            "(for example, every state with no infected individuals). A few representatives are shown."
        )
        # Prefer representatives near where the trajectory actually ends up.
        if result is not None:
            end = {n: float(result.states[n][-1]) for n in state_names}
            non_hyp.sort(key=lambda p: sum((p.coords[n] - end[n]) ** 2 for n in state_names))
        reps: list[FixedPoint] = []
        for p in non_hyp:
            scale = 1.0 + max(abs(v) for v in p.coords.values())
            if all(max(abs(p.coords[n] - q.coords[n]) for n in state_names) > 1e-3 * scale for q in reps):
                reps.append(p)
            if len(reps) == 2:
                break
        points = [p for p in points if not has_zero_eig(p)] + reps
    if not points:
        note += " None found near the trajectory."
    if spec.kind == "dde":
        # With a delay, x(t - tau) = x(t) at an equilibrium, so the points are right; their stability is not:
        # it is set by the roots of a transcendental equation (lambda = J0 + J1 e^(-lambda tau)), and the
        # undelayed Jacobian's eigenvalues can say "stable" for a point the delay has made unstable.
        points = [
            p.model_copy(update={"classification": "equilibrium (stability with delay not computed)", "stability": "unknown"})
            for p in points
        ]
        note += (
            " For a delay equation these equilibria are exact, but their stability depends on the delay and is not "
            "computed here: a delay can turn a stable point into an oscillating one (a Hopf bifurcation as the delay "
            "grows). Use a sweep or a threshold check on the delay to find where that happens."
        )
    if spec.kind == "sde":
        note += " For a stochastic model these are fixed points of the drift alone (the noise is left out)."
    if spec.events:
        note += (
            " These are fixed points of the smooth flow between events. A reset can stop the system from ever "
            "reaching one (for example a neuron whose resting point lies above its firing threshold keeps firing)."
        )

    return AnalysisResult(
        autonomous=True,
        state_order=state_names,
        jacobian=jac_strings,
        fixed_points=points[:MAX_POINTS],
        continuum=continuum,
        discrete=discrete,
        note=note,
    )
