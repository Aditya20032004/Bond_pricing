"""PHASE 3b: zero curves, curve pricing and spreads (additive module).

The engine core price path (pricing.py) is untouched; `make run` does not use
these functions.  Standard library only.  Conventions:

* ZeroCurve is built from CurveNode objects as returned by load_curve:
  decimal zero rates, tenor in years.  Input zero rates compound ANNUALLY,
  EFFECTIVE.  Rates must be > -1: a rate <= -1 would make (1 + z) ** (-t)
  complex for fractional t -- a silent wrong value (probe-verified).
* Time t of a cash flow = ACT/365F year fraction from the curve date to the
  cash-flow date, computed with the day-count module.  load_curve produces
  undated curves; such a curve anchors its time axis at settlement
  (curve_date None), so DF(t_settle) = DF(0) = 1.  With an explicit
  curve_date, curve_price discounts by the ratio DF(t_cf)/DF(t_settle).
* Discount factor: DF(t) = (1 + z(t)) ** (-t), z annual effective.
* Interpolation modes (argument interp): "linear_zero" is linear in the zero
  rate between nodes; "loglinear_df" is linear in log DF between nodes, node
  DFs computed from the node rates as (1 + z) ** (-tenor).  Both pass exactly
  through every node.  The zero rate is FLAT-EXTRAPOLATED before the first
  and after the last node in both modes: outside the node range
  DF(t) = (1 + z_edge) ** (-t), the edge rate's compounding continued.
* curve_price: dirty = sum of cashflow * DF(t_i) * (1 + spread) ** (-t_i) over
  future flows, t_i measured from settlement; accrued uses the existing
  accrued rule (formula-identical to pricing.price); clean = dirty - accrued.
  Flow amounts come from the existing flow builder (settle_flows), so
  amortizing bonds work; the ex-coupon rule is the existing one.
* solve_z_spread: constant annual-effective spread s with 1 + s > 0 such that
  curve_price(..., spread=s) == target_dirty.  Re-expressed with f = 1 --
  price(s) = sum (amount * DF_i) * (1 + s) ** (-t_i) -- so solver.py's
  _price_and_deriv, _newton, _bracket and _brent are reused as-is (bracket
  bound -1 + 1e-9 exactly as in solver.py).  Failure returns a YieldResult
  with value None and an explicit reason -- solve_yield's failure shape,
  never a silent wrong value.  Unlike solve_yield, finite impossible targets
  (negative or huge) fail at the bracket stage as a RESULT, per the decision.
* g_spread: bond YTM converted to annual effective via the yield registry,
  minus the curve zero rate interpolated (linear_zero) at the bond's
  remaining maturity in years (ACT/365F).  Returns a float in decimal.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import List, Optional

from .daycount import get as get_daycount
from .errors import PricingError, SolverError
from .model import Instrument
from .pricing import CENT, PriceResult, settle_flows
from .solver import (
    MAX_BRENT_ITER,
    TOL,
    YieldResult,
    _bracket,
    _brent,
    _newton,
    _price_and_deriv,
)
from .yields import get as get_yield_convention

INTERP_MODES = ("linear_zero", "loglinear_df")


def _check_interp(interp: str) -> None:
    if interp not in INTERP_MODES:
        raise PricingError(
            f"unknown interpolation mode {interp!r}; "
            f"valid modes: {', '.join(INTERP_MODES)}"
        )


class ZeroCurve:
    """Zero curve built from CurveNode objects (decimal rates, tenor years).

    curve_date is the curve's as-of date; None (the load_curve form) means
    callers anchor times at settlement.
    """

    def __init__(self, nodes, curve_date: Optional[date] = None):
        rows = list(nodes)
        if not rows:
            raise PricingError("zero curve requires at least one node")
        tenors = tuple(float(n.tenor_years) for n in rows)
        rates = tuple(float(n.zero_rate) for n in rows)
        for t, z in zip(tenors, rates):
            if not math.isfinite(t) or not math.isfinite(z):
                raise PricingError(f"non-finite curve node: tenor {t!r}, rate {z!r}")
            if z <= -1.0:
                raise PricingError(f"zero rate must be > -1, got {z!r}")
        for a, b in zip(tenors, tenors[1:]):
            if b <= a:
                raise PricingError(
                    f"curve tenors must be strictly increasing: {a!r} -> {b!r}"
                )
        self.nodes = tuple(rows)
        self.curve_date = curve_date
        self._tenors = tenors
        self._rates = rates

    def _segment(self, t: float):
        """(i, t0, t1, z0, z1) with tenors[i] < t < tenors[i+1]; else None."""
        for i in range(len(self._tenors) - 1):
            if self._tenors[i] < t < self._tenors[i + 1]:
                return (i, self._tenors[i], self._tenors[i + 1],
                        self._rates[i], self._rates[i + 1])
        return None

    def zero_rate(self, t: float, interp: str = "linear_zero") -> float:
        """Annual-effective zero rate at time t (years along the curve axis).

        Node hits are exact; flat extrapolation outside the node range in both
        modes.  In loglinear_df mode between nodes the returned zero is the
        one implied by the interpolated DF, z = df(t) ** (-1/t) - 1; at t = 0
        every zero gives DF(0) = 1, so 0.0 is returned by convention.
        """
        _check_interp(interp)
        if not math.isfinite(t):
            raise PricingError(f"time must be finite, got {t!r}")
        for T, z in zip(self._tenors, self._rates):
            if t == T:
                return z
        if t < self._tenors[0]:
            return self._rates[0]
        if t > self._tenors[-1]:
            return self._rates[-1]
        _i, t0, t1, z0, z1 = self._segment(t)
        if interp == "linear_zero":
            return z0 + (z1 - z0) * (t - t0) / (t1 - t0)
        df = self.df(t, "loglinear_df")
        if t == 0.0:
            return 0.0
        return df ** (-1.0 / t) - 1.0

    def df(self, t: float, interp: str = "linear_zero") -> float:
        """Discount factor DF(t) = (1 + z(t)) ** (-t), z annual effective.

        Node hits and flat extrapolation are exact powers of the node rate;
        between nodes linear_zero interpolates the zero rate and loglinear_df
        interpolates ln DF linearly in t (node DFs from the node rates).
        """
        _check_interp(interp)
        if not math.isfinite(t):
            raise PricingError(f"time must be finite, got {t!r}")
        for T, z in zip(self._tenors, self._rates):
            if t == T:
                return (1.0 + z) ** (-t)
        if t < self._tenors[0]:
            return (1.0 + self._rates[0]) ** (-t)
        if t > self._tenors[-1]:
            return (1.0 + self._rates[-1]) ** (-t)
        _i, t0, t1, z0, z1 = self._segment(t)
        if interp == "linear_zero":
            z = z0 + (z1 - z0) * (t - t0) / (t1 - t0)
            return (1.0 + z) ** (-t)
        df0 = (1.0 + z0) ** (-t0)
        df1 = (1.0 + z1) ** (-t1)
        ln0, ln1 = math.log(df0), math.log(df1)
        return math.exp(ln0 + (ln1 - ln0) * (t - t0) / (t1 - t0))


def _curve_items(fl, settle: date, curve: ZeroCurve, interp: str) -> List:
    """(date, amount, t_from_settlement, df) per flow.  DF is the ratio
    DF(t_cf)/DF(t_settle) on the curve axis; t for the spread exponent is the
    ACT/365F year fraction from settlement."""
    dc = get_daycount("ACT/365F")
    items = []
    if curve.curve_date is None:
        # Settlement anchors the curve axis: DF(t_settle) = DF(0) = 1.
        for d, amount, _n in fl.flows:
            t = dc.year_fraction(settle, d)
            items.append((d, amount, t, curve.df(t, interp)))
    else:
        df_set = curve.df(dc.year_fraction(curve.curve_date, settle), interp)
        for d, amount, _n in fl.flows:
            t = dc.year_fraction(settle, d)
            t_cf = dc.year_fraction(curve.curve_date, d)
            items.append((d, amount, t, curve.df(t_cf, interp) / df_set))
    return items


def curve_price(inst: Instrument, settle: date, curve: ZeroCurve,
                interp: str = "linear_zero", spread: float = 0.0,
                ex_coupon_days: int = 0) -> PriceResult:
    """Dirty/clean price of inst off a zero curve (PHASE 3b, additive).

    dirty = sum of cashflow * DF(t_i) * (1 + spread) ** (-t_i) over future
    flows; accrued uses the existing accrued rule; clean = dirty - accrued.
    Returns the same PriceResult shape as pricing.price.
    """
    _check_interp(interp)
    if not math.isfinite(spread):
        raise PricingError(f"spread must be finite, got {spread!r}")
    if 1.0 + spread <= 0.0:
        raise PricingError(f"spread {spread!r} not allowed: requires 1 + spread > 0")

    fl = settle_flows(inst, settle, ex_coupon_days)
    items = _curve_items(fl, settle, curve, interp)

    dirty = 0.0
    for _d, amount, t, df in items:
        dirty += amount * df * (1.0 + spread) ** (-t)

    # Accrued interest: the existing rule, formula-identical to pricing.price.
    if fl.in_ex:
        accrued = -fl.coupon * fl.w
    else:
        dc = get_daycount(inst.day_count)
        ctx = {
            "frequency": inst.frequency,
            "termination": inst.maturity_date,
            "ref_start": fl.prev,
            "ref_end": fl.next,
        }
        accrued = (
            fl.coupon
            * dc.year_fraction(fl.prev, settle, **ctx)
            / dc.year_fraction(fl.prev, fl.next, **ctx)
        )
    clean = dirty - accrued

    return PriceResult(
        dirty=dirty,
        clean=clean,
        accrued=accrued,
        w=fl.w,
        prev=fl.prev,
        next=fl.next,
        flows=fl.flows,
        accrued_amount=Decimal(accrued).quantize(CENT, rounding=ROUND_HALF_EVEN),
        settlement_amount=Decimal(dirty).quantize(CENT, rounding=ROUND_HALF_EVEN),
    )


def solve_z_spread(inst: Instrument, settle: date, curve: ZeroCurve,
                   target_dirty: float, interp: str = "linear_zero",
                   ex_coupon_days: int = 0) -> YieldResult:
    """Solve the constant annual-effective spread s off a zero curve.

    Finds s with 1 + s > 0 such that curve_price(..., spread=s) ==
    target_dirty.  The price is re-expressed with f = 1 -- sum (amount * DF_i)
    * (1 + s) ** (-t_i) -- so solver.py's Newton + bracketed-Brent helpers are
    reused as-is.  Failure returns a YieldResult with value None and an
    explicit reason (the solve_yield failure shape), never a silent wrong
    value; finite impossible targets fail at the bracket stage as a RESULT.
    """
    if not math.isfinite(target_dirty):
        raise SolverError(f"target price must be finite, got {target_dirty!r}")
    _check_interp(interp)

    fl = settle_flows(inst, settle, ex_coupon_days)
    if not fl.flows:
        raise SolverError("no remaining cash flows at settlement")
    items = _curve_items(fl, settle, curve, interp)
    tf = tuple((d, amount * df, t) for d, amount, t, df in items)

    if all(t == 0.0 for _d, _amount, t in tf):
        return YieldResult(
            None, False, "newton", 0, float("nan"),
            "price is flat at settlement on maturity: spread indeterminate",
        )

    def p_at(s: float) -> float:
        return _price_and_deriv(s, 1, tf)[0]

    s, last_valid, it = _newton(target_dirty, 1, tf, 0.0)
    if s is not None:
        return YieldResult(s, True, "newton", it, abs(p_at(s) - target_dirty))

    br = _bracket(target_dirty, 1, tf, last_valid)
    if br is None:
        return YieldResult(
            None, False, "brent", 0, float("nan"),
            "no spread s with 1 + s > 0 produces this price",
        )
    res = _brent(lambda s: p_at(s) - target_dirty, br[0], br[1],
                 MAX_BRENT_ITER, TOL)
    if res is None:
        return YieldResult(
            None, False, "brent", MAX_BRENT_ITER, float("nan"),
            "bracketed brent did not converge",
        )
    x, it, _resid = res
    return YieldResult(x, True, "brent", it, abs(p_at(x) - target_dirty))


def g_spread(ytm_street: float, inst: Instrument, settle: date,
             curve: ZeroCurve) -> float:
    """G-spread: bond YTM (street quote) converted to annual effective via the
    yield registry, minus the curve zero rate interpolated (linear_zero) at
    the bond's remaining maturity in years (ACT/365F).  Decimal float.

    Settlement after maturity gives a negative year fraction; the curve then
    flat-extrapolates before its first node.
    """
    conv = get_yield_convention("effective_annual")
    y_eff = conv.from_street(ytm_street, inst.frequency)
    dc = get_daycount("ACT/365F")
    t_m = dc.year_fraction(settle, inst.maturity_date)
    z_m = curve.zero_rate(t_m, "linear_zero")
    return y_eff - z_m