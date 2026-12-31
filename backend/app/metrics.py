"""Measurements on a simulated signal, matching how papers usually report results.

Each function takes a time grid t and a signal y (already restricted to the
measurement window) and returns one number, or raises ValueError with a reason
a human can act on ("only 1 full cycle in the window, need at least 2").

Choices worth knowing when comparing with a paper:
- period: mean spacing of upward crossings of the window's mean value
  (or of `level`), each crossing located by linear interpolation. Robust for
  any roughly periodic signal, including relaxation oscillations.
- amplitude: half of (max - min) in the window.
- growth/decay rate: least-squares slope of log|y|. If y oscillates, the fit
  uses the peaks of |y| (the envelope), so a damped oscillation gives its
  damping rate, not the noise of the zero crossings.
- oscillation_count: local maxima that stand out by more than 1% of the range.
- lyapunov: largest Lyapunov exponent from the tangent (variational) equations,
  integrated together with the trajectory: d(delta)/dt = J delta with delta kept
  at unit length, and lambda = time average of delta . J delta. One smooth
  integration, no restarts, no finite-difference noise.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import sympy as sp
from scipy.integrate import solve_ivp

DEFAULT_SKIP = 0.25  # fraction of the run treated as transient for periodic metrics


def window_mask(t: np.ndarray, window: Optional[list[float]], skip_transient: bool) -> np.ndarray:
    if window is not None:
        a, b = window
        m = (t >= a) & (t <= b)
    elif skip_transient:
        m = t >= t[0] + DEFAULT_SKIP * (t[-1] - t[0])
    else:
        m = np.ones_like(t, dtype=bool)
    if m.sum() < 5:
        raise ValueError("the measurement window contains fewer than 5 saved points; widen t_window or run longer")
    return m


def _upward_crossings(t: np.ndarray, y: np.ndarray, level: float) -> np.ndarray:
    below = y[:-1] < level
    above = y[1:] >= level
    idx = np.flatnonzero(below & above)
    # Linear interpolation between the two samples around each crossing.
    frac = (level - y[idx]) / (y[idx + 1] - y[idx])
    return t[idx] + frac * (t[idx + 1] - t[idx])


def period(t: np.ndarray, y: np.ndarray, level: Optional[float] = None) -> float:
    c = float(np.mean(y)) if level is None else level
    times = _upward_crossings(t, y, c)
    if len(times) < 3:
        raise ValueError(
            f"only {max(len(times) - 1, 0)} full cycle(s) in the window; need at least 2 to measure a period "
            "(run longer, move t_window, or check the system actually oscillates)"
        )
    return float(np.mean(np.diff(times)))


def spectral_peak(t: np.ndarray, y: np.ndarray) -> float:
    """Frequency (cycles per time unit) of the highest peak of the power spectrum (Welch's method).

    For motion that repeats only roughly, where a period from zero crossings jumps about. Raises if no peak
    stands out, because the highest point of a flat spectrum is an accident.
    """
    from scipy.signal import welch

    n = len(y)
    if n < 64:
        raise ValueError(f"a spectrum needs at least 64 points, and the window holds {n}")
    dt = float(t[-1] - t[0]) / (n - 1)
    if float(np.ptp(y)) <= 1e-12 * (1 + float(np.max(np.abs(y)))):
        raise ValueError("the quantity is constant, so it has no frequency")
    seg = max(64, n // 3)
    f, p = welch(y, fs=1 / dt, nperseg=seg, nfft=8 * seg, detrend="linear")
    lowest = 2.0 / (seg * dt)  # fewer than two cycles per segment is drift, not a frequency
    ok = f >= lowest
    if not ok.any():
        raise ValueError("the window is too short to resolve a frequency")
    k = int(np.flatnonzero(ok)[np.argmax(p[ok])])
    width = 2.0 / (seg * dt)
    share = float(p[np.abs(f - f[k]) <= width].sum() / p.sum())
    edge = f[k] < 1.5 * lowest and p[k] <= p[max(k - 1, 0)]
    if share < 0.25 or edge:
        raise ValueError(f"no frequency stands out: the highest peak holds only {share:.0%} of the power")
    return _parabola(f, p, k)


def _parabola(x: np.ndarray, y: np.ndarray, k: int) -> float:
    if not 0 < k < len(y) - 1:
        return float(x[k])
    a, b, c = y[k - 1], y[k], y[k + 1]
    d = a - 2 * b + c
    return float(x[k] + (0.5 * (a - c) / d if d else 0.0) * (x[1] - x[0]))


def amplitude(y: np.ndarray) -> float:
    return float((np.max(y) - np.min(y)) / 2)


def _peaks(y: np.ndarray, prominence: float) -> np.ndarray:
    i = np.arange(1, len(y) - 1)
    is_max = (y[i] > y[i - 1]) & (y[i] >= y[i + 1])
    cand = i[is_max]
    # Keep peaks that rise above both neighbouring troughs by the prominence.
    keep = []
    for k in cand:
        left = y[: k + 1].min() if not keep else y[keep[-1] : k + 1].min()
        if y[k] - left >= prominence:
            keep.append(k)
    return np.asarray(keep, dtype=int)


def oscillation_count(y: np.ndarray) -> float:
    span = float(np.ptp(y))
    if span == 0:
        return 0.0
    return float(len(_peaks(y, 0.01 * span)))


def growth_rate(t: np.ndarray, y: np.ndarray) -> float:
    a = np.abs(y)
    if np.any(np.diff(np.sign(y)) != 0):
        # Oscillating: fit the envelope through the peaks of |y|.
        pk = _peaks(a, 0.0)
        if len(pk) < 3:
            raise ValueError("the signal oscillates but has fewer than 3 peaks in the window; cannot fit an envelope")
        tt, aa = t[pk], a[pk]
    else:
        tt, aa = t, a
    ok = aa > 0
    if ok.sum() < 3:
        raise ValueError("the signal is zero in the window; no growth rate")
    slope, _ = np.polyfit(tt[ok], np.log(aa[ok]), 1)
    return float(slope)


def time_average(t: np.ndarray, y: np.ndarray) -> float:
    return float(np.trapezoid(y, t) / (t[-1] - t[0]))


def rms(t: np.ndarray, y: np.ndarray) -> float:
    return float(np.sqrt(np.trapezoid(y * y, t) / (t[-1] - t[0])))


def front_speed(t: np.ndarray, x: np.ndarray, values: np.ndarray, level: float) -> float:
    """Speed of the rightmost point where the profile crosses `level`, fitted over time."""
    pos = []
    for row in values:
        s = row - level
        idx = np.flatnonzero(np.sign(s[:-1]) != np.sign(s[1:]))
        if len(idx) == 0:
            pos.append(np.nan)
            continue
        i = idx[-1]
        pos.append(x[i] + (level - row[i]) * (x[i + 1] - x[i]) / (row[i + 1] - row[i]))
    pos = np.asarray(pos)
    ok = np.isfinite(pos)
    if ok.sum() < 3:
        raise ValueError(f"the field crosses level {level} at fewer than 3 saved times; no front to track")
    slope, _ = np.polyfit(t[ok], pos[ok], 1)
    return float(slope)


def lyapunov(
    rhs_exprs: list[sp.Expr],
    x_syms: list[sp.Symbol],
    t_sym: sp.Symbol,
    param_subs: dict[sp.Symbol, float],
    x0: np.ndarray,
    t0: float,
    t1: float,
    window: Optional[list[float]],
    timeout_check,
) -> float:
    """Largest Lyapunov exponent of a flow: mean stretching rate of a tangent vector over the window."""
    a, b = (window if window is not None else (t0 + 0.1 * (t1 - t0), t1))
    if not (t0 <= a < b <= t1):
        raise ValueError(f"t_window [{a}, {b}] must lie inside the simulated span [{t0}, {t1}]")
    acc = stretching(rhs_exprs, x_syms, t_sym, param_subs, x0, t0, t1, [a, b], timeout_check)
    return float((acc[1] - acc[0]) / (b - a))


def stretching(
    rhs_exprs: list[sp.Expr],
    x_syms: list[sp.Symbol],
    t_sym: sp.Symbol,
    param_subs: dict[sp.Symbol, float],
    x0: np.ndarray,
    t0: float,
    t1: float,
    marks: list[float],
    timeout_check,
) -> np.ndarray:
    """Log of how much a small difference has grown, at each time in `marks`."""
    n = len(x_syms)
    exprs = [e.subs(param_subs) for e in rhs_exprs]
    jac = sp.Matrix(exprs).jacobian(x_syms)
    f = sp.lambdify([t_sym, *x_syms], exprs, "numpy")
    J = sp.lambdify([t_sym, *x_syms], jac, "numpy")

    def rhs(t: float, z: np.ndarray) -> np.ndarray:
        timeout_check()
        x, d = z[:n], z[n : 2 * n]
        fx = np.asarray(f(t, *x), dtype=float)
        Jx = np.asarray(J(t, *x), dtype=float).reshape(n, n)
        Jd = Jx @ d
        # Instantaneous stretching rate along d. Dividing by |d|^2 (instead of
        # assuming |d| = 1) makes d/dt |d|^2 exactly zero, so the normalisation
        # is neutral rather than unstable when the flow contracts (lambda < 0).
        r = float(d @ Jd) / float(d @ d)
        return np.concatenate([fx, Jd - r * d, [r]])

    d0 = np.ones(n) / np.sqrt(n)
    with np.errstate(all="ignore"):
        sol = solve_ivp(rhs, (t0, t1), np.concatenate([x0, d0, [0.0]]), method="DOP853", rtol=1e-9, atol=1e-11, t_eval=marks, dense_output=False)
    if not sol.success or not np.all(np.isfinite(sol.y)):
        raise ValueError(f"tangent-space integration failed: {sol.message}")
    return sol.y[-1]


# ---------- discrete maps ----------

MAX_ORBIT_PERIOD = 64


def orbit_period(y: np.ndarray, rel_tol: float = 1e-6) -> float:
    """Smallest p such that the tail of the orbit repeats with period p.

    Looks at the last part of the orbit only, so a transient does not matter as
    long as the orbit has settled by the end of the run.
    """
    scale = 1.0 + float(np.max(np.abs(y)))
    for p in range(1, MAX_ORBIT_PERIOD + 1):
        m = max(3 * p, 24)  # compare at least three full cycles
        if len(y) < m + p:
            break
        tail, shifted = y[-m:], y[-m - p : -p]
        if float(np.max(np.abs(tail - shifted))) <= rel_tol * scale:
            return float(p)
    raise ValueError(
        f"no period up to {MAX_ORBIT_PERIOD} found at the end of the run: the orbit is chaotic, quasi-periodic, "
        "or has not settled yet (run more iterations)"
    )


def map_lyapunov(
    rhs_exprs: list[sp.Expr],
    x_syms: list[sp.Symbol],
    n_sym: sp.Symbol,
    param_subs: dict[sp.Symbol, float],
    x0: np.ndarray,
    n0: int,
    n1: int,
    window: Optional[list[float]],
) -> float:
    """Largest Lyapunov exponent of a map: average of log|J d| with d renormalised each step (per iteration).

    The loop works on plain floats (math-module functions): for a handful of variables that is many
    times faster than numpy, and threshold searches call this hundreds of times.
    """
    import math

    k = len(x_syms)
    exprs = [e.subs(param_subs) for e in rhs_exprs]
    jac = sp.Matrix(exprs).jacobian(x_syms)
    args = [n_sym, *x_syms]
    try:
        f = sp.lambdify(args, exprs, "math")
        J = sp.lambdify(args, [list(jac.row(i)) for i in range(k)], "math")
        f(n0, *[float(v) for v in x0])
        J(n0, *[float(v) for v in x0])
    except (NameError, AttributeError, TypeError):
        fn, Jn = sp.lambdify(args, exprs, "numpy"), sp.lambdify(args, jac, "numpy")
        f = lambda *a: [float(v) for v in fn(*a)]  # noqa: E731
        J = lambda *a: np.asarray(Jn(*a), dtype=float).reshape(k, k).tolist()  # noqa: E731
    except (ValueError, ZeroDivisionError, OverflowError):
        pass
    a, b = (window if window is not None else (n0 + 0.1 * (n1 - n0), n1))
    if not (n0 <= a < b <= n1):
        raise ValueError(f"t_window [{a}, {b}] must lie inside the iterations [{n0}, {n1}]")
    x = [float(v) for v in x0]
    d = [1.0 / math.sqrt(k)] * k
    acc, count = 0.0, 0
    log = math.log
    try:
        for n in range(n0, n1):
            Jx = J(n, *x)
            d = [sum(Jx[i][j] * d[j] for j in range(k)) for i in range(k)]
            s = math.sqrt(sum(v * v for v in d))
            if not math.isfinite(s):
                raise ValueError(f"the tangent vector blew up at n = {n}")
            if s == 0.0:
                # Landed exactly on a critical point (e.g. x = 1/2 in the logistic map), a measure-zero
                # event in exact arithmetic: skip this step and restart the direction.
                d = [1.0 / math.sqrt(k)] * k
            else:
                if a <= n < b:
                    acc += log(s)
                    count += 1
                d = [v / s for v in d]
            x = list(f(n, *x))
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError(f"the orbit blew up while measuring the Lyapunov exponent ({exc})") from None
    if count < 10:
        raise ValueError("the measurement window contains fewer than 10 iterations")
    return float(acc / count)
