"""Yield solver per docs/CONVENTIONS.md §5 (source of truth).

Newton on P(y) = sum_j CF_j / (1 + y/f)^n_j  with derivative
    P'(y) = -Modified(y) * P(y),  Modified = Macaulay_years / (1 + y/f),
    Macaulay_years = (1 / (f * P)) * sum_j n_j * PV_j,
i.e. P'(y) = -(1 / (f * b)) * sum_j n_j * PV_j  with b = 1 + y/f.
Tolerance 1e-12, fixed max iterations.  Newton falls back to a bracketed
Brent method.  The result is always explicit: a failure carries
``converged=False``, ``value=None`` and a ``reason`` - never a silent
wrong number.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Optional, Tuple

from .errors import SolverError
from .model import Instrument
from .pricing import Flows, settle_flows
from .yields import get as get_yield_convention

TOL = 1e-12
MAX_NEWTON_ITER = 100
MAX_BRENT_ITER = 200


@dataclass(frozen=True)
class YieldResult:
    """Explicit outcome of a yield solve.

    value: the yield on success; None on failure (never a silent wrong
    number).  residual: |P(value) - target| on success; nan on failure.
    """

    value: Optional[float]
    converged: bool
    method: str  # "newton" | "brent"
    iterations: int
    residual: float
    reason: str = ""


def _price_and_deriv(y: float, f: float, flows: Tuple) -> Tuple[float, float]:
    b = 1.0 + y / f
    pv = 0.0
    pv_mac = 0.0  # sum_j n_j * CF_j * b^-n_j
    try:
        for _date, amount, n in flows:
            disc = b ** (-n)
            pv += amount * disc
            pv_mac += n * amount * disc
    except OverflowError:
        # b ** (-n) overflows as b -> 0+ (y -> -f+): the price diverges to
        # +inf and its slope to -inf.  _bracket/_brent are written to treat
        # an infinite g(lo) as the positive bracket endpoint, so the
        # overflow must surface as inf, never as an exception (PHASE 6a
        # regression: default corpus bond-02234, f=2, n=45.3).
        return float("inf"), float("-inf")
    return pv, -pv_mac / (f * b)


def _newton(target: float, f: float, flows: Tuple, y0: float):
    """Returns (y, last_valid_y, iterations); y is None on failure."""
    y = y0
    last_valid = y0
    for k in range(MAX_NEWTON_ITER):
        pv, dpv = _price_and_deriv(y, f, flows)
        if not math.isfinite(pv) or not math.isfinite(dpv) or abs(dpv) < 1e-300:
            return None, last_valid, k + 1
        residual = pv - target
        if abs(residual) <= TOL:
            return y, last_valid, k
        y_new = y - residual / dpv
        if not math.isfinite(y_new) or 1.0 + y_new / f <= 0.0:
            return None, last_valid, k + 1
        y = y_new
        last_valid = y_new
    return None, last_valid, MAX_NEWTON_ITER


def _bracket(target: float, f: float, flows: Tuple, y_hint: float):
    """Bracket the unique root.  P is strictly decreasing on (-f, inf) for
    any bond with positive redemption; P(-f+) = +inf (or overflow to inf),
    P(inf) -> 0.  Returns (lo, hi) or None when no root exists."""
    lo = -f + 1e-9
    p_lo = _price_and_deriv(lo, f, flows)[0]
    if not (p_lo > target):  # covers finite p_lo <= target; inf passes
        return None
    hi = max(y_hint, 0.0)
    p_hi = _price_and_deriv(hi, f, flows)[0]
    for _ in range(200):
        if p_hi < target:
            return lo, hi
        hi = hi * 2.0 + 1.0
        p_hi = _price_and_deriv(hi, f, flows)[0]
    return None


def _brent(g, lo: float, hi: float, max_iter: int, tol: float):
    """Solve g(x) = 0 with g(lo) > 0 > g(hi) (signs checked via comparison,
    so an infinite g(lo) is handled).  Inverse quadratic interpolation with
    bisection fallback.  Returns (x, iterations, residual) or None."""
    a, b = lo, hi
    fa, fb = g(a), g(b)
    if fa == 0.0:
        return a, 1, 0.0
    if fb == 0.0:
        return b, 1, 0.0
    if (fa > 0.0) == (fb > 0.0):  # includes nan
        return None
    c, fc = a, fa  # third point for interpolation
    x_prev = a
    for k in range(2, max_iter + 1):
        mid = 0.5 * (a + b)
        x_new = None
        if math.isfinite(fc) and fa != fb and fa != fc and fb != fc:
            da = fa * fc / ((fa - fb) * (fa - fc))
            db = fb * fa / ((fb - fc) * (fb - fa))
            dc = fc * fb / ((fc - fa) * (fc - fb))
            xq = a * da + b * db + c * dc
            if math.isfinite(xq) and min(a, b) < xq < max(a, b):
                x_new = xq
        if x_new is None:
            x_new = mid
        fn = g(x_new)
        if fn == 0.0:
            return x_new, k, 0.0
        if not math.isfinite(fn):
            # Overflowed toward the singular boundary: keep the other
            # endpoint as the third point and shrink toward it.
            if (fn > 0.0) == (fa > 0.0):
                c, fc = a, fa
                a, fa = max(a, x_new), fn  # deeper on the positive side
            else:
                c, fc = b, fb
                b, fb = min(b, x_new), fn
        elif (fn > 0.0) == (fa > 0.0):
            c, fc = a, fa
            a, fa = x_new, fn
        else:
            c, fc = b, fb
            b, fb = x_new, fn
        if abs(fa) <= tol:
            return a, k, abs(fa)
        if abs(fb) <= tol:
            return b, k, abs(fb)
        if abs(x_new - x_prev) <= 1e-15 * max(1.0, abs(x_new)):
            width = max(a, b) - min(a, b)
            if width <= 1e-12 * max(1.0, abs(mid)):
                return mid, k, min(abs(fa), abs(fb))
        x_prev = x_new
    return None


def solve_yield(
    inst: Instrument,
    settle: date,
    target_price: float,
    y0: float = 0.0,
    ex_coupon_days: int = 0,
    yield_convention: str = "street",
) -> YieldResult:
    """Solve for the annual yield whose CONVENTIONS §3 dirty price equals
    ``target_price`` at the given settlement.

    ``y0`` stays a street-space seed and every iteration happens in the
    street yield; only the reported result is converted from street into
    ``yield_convention`` (default "street" -> bit-identical to before).  The
    residual remains a street-space price residual.
    """
    if not math.isfinite(target_price):
        raise SolverError(f"target price must be finite, got {target_price!r}")
    if not math.isfinite(y0):
        raise SolverError(f"y0 must be finite, got {y0!r}")
    if target_price <= 0.0:
        raise SolverError(f"target price must be positive, got {target_price}")
    conv = get_yield_convention(yield_convention)

    f = inst.frequency
    fl: Flows = settle_flows(inst, settle, ex_coupon_days)
    if not fl.flows:
        raise SolverError("no remaining cash flows at settlement")
    if all(n == 0 for _d, _a, n in fl.flows):
        return YieldResult(
            None, False, "newton", 0, float("nan"),
            "price is flat at settlement on maturity: yield indeterminate",
        )

    def p_at(y: float) -> float:
        return _price_and_deriv(y, f, fl.flows)[0]

    y, last_valid, it = _newton(target_price, f, fl.flows, y0)
    if y is not None:
        return YieldResult(
            conv.from_street(y, inst.frequency), True, "newton", it,
            abs(p_at(y) - target_price),
        )

    br = _bracket(target_price, f, fl.flows, last_valid)
    if br is None:
        return YieldResult(
            None, False, "brent", 0, float("nan"),
            "no yield in (-frequency, inf) produces this price",
        )
    res = _brent(lambda y: p_at(y) - target_price, br[0], br[1], MAX_BRENT_ITER, TOL)
    if res is None:
        return YieldResult(
            None, False, "brent", MAX_BRENT_ITER, float("nan"),
            "bracketed brent did not converge",
        )
    x, it, resid = res
    return YieldResult(
        conv.from_street(x, inst.frequency), True, "brent", it,
        abs(p_at(x) - target_price),
    )
