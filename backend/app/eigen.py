"""Linear eigenvalue problems in one variable by Chebyshev collocation.

    sum_k A_k(x) y^(k)(x) = lam * sum_k B_k(x) y^(k)(x),   x in [a, b]

y is represented by its values at N + 1 Chebyshev points, and d/dx by the
Chebyshev differentiation matrix D (Trefethen, Spectral Methods in MATLAB,
ch. 6), so the problem becomes the matrix pencil A v = lam B v. For smooth
coefficients the eigenvalues converge faster than any power of 1/N (1e-12 at
N ~ 150 is typical), where finite differences would give 1e-4.

Boundary conditions replace rows: the first and last row for a 2nd-order
problem, the first two and last two for a 4th-order one, with the matching
rows of B set to zero. Those rows give infinite eigenvalues, which are
dropped. A coefficient that is singular at an endpoint (1/r for hydrogen) is
harmless because its row is one of the replaced ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import sympy as sp
from scipy.interpolate import BarycentricInterpolator
from scipy.linalg import eig

from .parser import make_symbols, parse_equation
from .schemas import ModelSpec

N_PLOT = 400  # uniform points for the plotted mode shapes


@dataclass
class EigenResult:
    success: bool
    message: str
    x: np.ndarray  # uniform grid for plotting
    values: np.ndarray  # lowest eigenvalues, ascending
    modes: np.ndarray  # (n_found, len(x)), normalised so that the integral of y^2 dx is 1
    params_used: dict[str, float]
    potential: Optional[np.ndarray] = None  # A_0 / B_0 for Schrodinger-type problems, for the "ladder" plot
    dropped: int = 0  # complex or spurious eigenvalues that were left out
    t: np.ndarray = field(default_factory=lambda: np.array([]))
    states: dict = field(default_factory=dict)
    initial_used: dict = field(default_factory=dict)


def cheb(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Chebyshev points on [-1, 1] in ascending order and the differentiation matrix."""
    x = np.cos(np.pi * np.arange(n + 1) / n)
    c = np.ones(n + 1)
    c[0] = c[-1] = 2.0
    c *= (-1.0) ** np.arange(n + 1)
    X = np.tile(x, (n + 1, 1)).T
    dX = X - X.T
    D = np.outer(c, 1.0 / c) / (dX + np.eye(n + 1))
    D -= np.diag(D.sum(axis=1))
    return x[::-1].copy(), D[::-1, ::-1].copy()


def _coef_arrays(spec: ModelSpec, terms, xs: np.ndarray, p: dict[str, float]) -> dict[int, np.ndarray]:
    e = spec.eigen
    params = [q.name for q in spec.parameters]
    syms = make_symbols([e.space_var, *params])
    out: dict[int, np.ndarray] = {}
    for t in terms:
        expr = parse_equation(t.coef, syms, context=f"coefficient of order {t.order}")
        f = sp.lambdify([syms[e.space_var], *(syms[n] for n in params)], expr, "numpy")
        with np.errstate(all="ignore"):
            vals = np.broadcast_to(np.asarray(f(xs, *(p[n] for n in params)), dtype=float), xs.shape).copy()
        out[t.order] = out.get(t.order, 0.0) + vals
    return out


def _bc_rows(kind: str, side: int, Ds: list[np.ndarray]) -> list[np.ndarray]:
    """Rows expressing one boundary condition at row index `side` (0 = left, -1 = right)."""
    I = np.eye(Ds[0].shape[0])
    pick = {
        "dirichlet": [I], "neumann": [Ds[1]],
        "pinned": [I, Ds[2]], "clamped": [I, Ds[1]], "free": [Ds[2], Ds[3]],
    }[kind]
    return [m[side] for m in pick]


def solve_eigen(spec: ModelSpec, p: dict[str, float], n: Optional[int] = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Lowest eigenvalues (ascending, real) and eigenvectors at the Chebyshev points. Returns (x, values, vecs, dropped)."""
    from .solver import SimulationError

    e = spec.eigen
    N = n or e.points()
    xi, D = cheb(N)
    a, b = e.x_min, e.x_max
    x = 0.5 * (a + b) + 0.5 * (b - a) * xi
    D = D * (2.0 / (b - a))
    Ds = [np.eye(N + 1), D, D @ D]
    Ds += [Ds[2] @ D, Ds[2] @ Ds[2]]

    def build(terms) -> np.ndarray:
        M = np.zeros((N + 1, N + 1))
        for k, c in _coef_arrays(spec, terms, x, p).items():
            M += c[:, None] * Ds[k]
        return M

    Am, Bm = build(e.A), build(e.B)
    order = e.order()
    nb = 1 if order == 2 else 2  # rows replaced at each end
    left_rows = [0, 1][:nb]
    right_rows = [N, N - 1][:nb]
    if e.left.type == "periodic":
        rows = [Ds[0][0] - Ds[0][N], Ds[1][0] - Ds[1][N]]
        targets = [0, N]
    else:
        rows = _bc_rows(e.left.type, 0, Ds) + _bc_rows(e.right.type, N, Ds)
        targets = left_rows + right_rows
    for r, row in zip(targets, rows):
        Am[r] = row
        Bm[r] = 0.0
    interior = np.setdiff1d(np.arange(N + 1), targets)
    if not (np.all(np.isfinite(Am[interior])) and np.all(np.isfinite(Bm[interior]))):
        bad = x[interior][~np.all(np.isfinite(Am[interior]), axis=1)]
        raise SimulationError(
            f"a coefficient is infinite or undefined inside the domain (near {e.space_var} = {bad[0]:.4g} if listed)"
            if bad.size else "a coefficient is infinite or undefined inside the domain"
        )
    try:
        with np.errstate(all="ignore"):
            w, V = eig(Am, Bm)
    except (ValueError, np.linalg.LinAlgError) as exc:
        raise SimulationError(f"eigenvalue solver failed: {exc}") from None
    finite = np.isfinite(w) & (np.abs(w) < 1e12)
    real = finite & (np.abs(w.imag) <= 1e-7 * (1.0 + np.abs(w.real)))
    dropped = int(np.sum(finite & ~real))
    idx = np.where(real)[0]
    idx = idx[np.argsort(w[idx].real)]
    return x, w[idx].real, V[:, idx].real, dropped


def simulate_eigen(spec: ModelSpec, params: Optional[dict[str, float]] = None, **_ignored) -> EigenResult:
    from .solver import SimulationError, _merge_overrides

    e = spec.eigen
    p = _merge_overrides({q.name: q.default for q in spec.parameters}, params or {}, "parameter")
    x, vals, vecs, dropped = solve_eigen(spec, p)
    if vals.size == 0:
        raise SimulationError("no real eigenvalues found: check the operator signs and boundary conditions")
    k = min(e.n_modes, vals.size)
    xu = np.linspace(e.x_min, e.x_max, N_PLOT)
    modes = np.empty((k, N_PLOT))
    for j in range(k):
        y = BarycentricInterpolator(x, vecs[:, j])(xu)
        norm = np.sqrt(np.trapezoid(y**2, xu))
        y = y / norm if norm > 0 else y
        big = np.where(np.abs(y) > 0.1 * np.max(np.abs(y)))[0]
        if big.size and y[big[0]] < 0:
            y = -y  # sign convention: positive where the mode first becomes large
        modes[j] = y

    potential = None
    orders_a = {t.order for t in e.A}
    if {t.order for t in e.B} == {0} and 0 in orders_a and max(orders_a) == 2:
        a0 = _coef_arrays(spec, [t for t in e.A if t.order == 0], xu, p)[0]
        b0 = _coef_arrays(spec, e.B, xu, p)[0]
        with np.errstate(all="ignore"):
            pot = a0 / b0
        potential = np.where(np.isfinite(pot), pot, np.nan)

    msg = f"Chebyshev collocation, {e.points()} points: {vals.size} real eigenvalues"
    if dropped:
        msg += f" ({dropped} complex ones left out: spurious high modes, normal for collocation)"
    return EigenResult(
        success=True,
        message=msg,
        x=xu,
        values=vals[:k],
        modes=modes,
        params_used=p,
        potential=potential,
        dropped=dropped,
    )


def eigen_sanity(spec: ModelSpec, result: EigenResult) -> list:
    """Grid refinement (always: solves are cheap) and, for Sturm-Liouville problems, node counting."""
    from .schemas import SanityResult

    e = spec.eigen
    out = []
    n = e.points()
    cap = 64 if e.order() == 4 else 400
    other = int(round(1.5 * n)) if 1.5 * n <= cap else int(round(n / 1.5))
    try:
        _, vals2, _, _ = solve_eigen(spec, result.params_used, other)
        m = min(len(result.values), len(vals2), 6)
        v1, v2 = result.values[:m], vals2[:m]
        scale = np.maximum(np.abs(v1), 1e-3 * float(np.max(np.abs(v1))) + 1e-300)
        diff = float(np.max(np.abs(v1 - v2) / scale)) if m else 0.0
        ok = diff <= 1e-5
        out.append(SanityResult(
            kind="grid_refinement", label=f"lowest {m} eigenvalues, {n} vs {other} points", passed=ok, value=diff,
            tolerance=1e-5,
            note=f"largest relative change {diff:.1e}" + ("" if ok else
                 ": not converged. Raise n_grid; a discontinuous coefficient (e.g. a square well) converges slowly."),
        ))
    except Exception as exc:  # noqa: BLE001  report, never break the run
        out.append(SanityResult(kind="grid_refinement", label="grid refinement", passed=None, note=f"could not run: {exc}"))

    # Sturm oscillation theorem: for -(p y')' + q y = lam w y with p, w > 0 and separated boundary conditions,
    # mode n has exactly n - 1 zeros inside the interval. A spurious or mis-ordered mode breaks the count.
    a2 = [t for t in e.A if t.order == 2]
    if e.order() == 2 and e.left.type != "periodic" and {t.order for t in e.B} == {0} and a2:
        xs = result.x[1:-1]
        p_ = result.params_used
        a2v = _coef_arrays(spec, a2, xs, p_)[2]
        b0 = _coef_arrays(spec, e.B, xs, p_)[0]
        if np.all(np.isfinite(a2v)) and np.all(a2v < 0) and np.all(b0 > 0):
            bad = []
            for j, y in enumerate(result.modes):
                yy = y[1:-1]
                yy = yy[np.abs(yy) > 1e-6 * np.max(np.abs(yy))]
                nodes = int(np.sum(np.sign(yy[1:]) != np.sign(yy[:-1])))
                if nodes != j:
                    bad.append(f"mode {j + 1} has {nodes} nodes, expected {j}")
            out.append(SanityResult(
                kind="nodes", label="Sturm oscillation theorem: mode n has n - 1 nodes", passed=not bad,
                value=float(len(bad)), tolerance=0.0,
                note="all modes have the expected number of nodes" if not bad else "; ".join(bad[:3]),
            ))
    return out
