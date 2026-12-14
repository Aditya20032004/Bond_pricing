"""Risk metrics per docs/CONVENTIONS.md §4 (source of truth).

All formulas use the flows from pricing.settle_flows and the dirty price
from pricing.price.  No new date arithmetic — everything is derived from
the exponent n_i and the present values already computed by the pricer.

Formulas (CONVENTIONS §4):
    b          = 1 + y / f
    PV_i       = CF_i / b^n_i
    Macaulay   = (1 / (f * P)) * sum(n_i * PV_i)          P = dirty
    Modified   = Macaulay / b
    dP/dy      = -Modified * P
    Convexity  = sum(PV_i * n_i * (n_i + 1)) / (P * b^2 * f^2)
    DV01       = Modified * P * 0.0001
    EffDur     = (P_down - P_up) / (2 * P0 * dy),  dy = 1 bp = 0.0001
    Elasticity = -Modified * y
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .errors import PricingError
from .model import Instrument
from .pricing import PriceResult, price, settle_flows

_BP = 0.0001  # 1 basis point as a decimal yield shift


@dataclass(frozen=True)
class RiskResult:
    """All risk metrics for a bond at a given yield, per CONVENTIONS §4."""

    dirty: float
    macaulay: float
    modified: float
    dp_dy: float
    convexity: float
    dv01: float
    effective_duration: float
    elasticity: float


def _compute_analytical(
    flows: tuple, dirty: float, yield_: float, freq: int
) -> tuple[float, float, float]:
    """Analytical Macaulay, Modified, Convexity from flows (no bumping)."""
    b = 1.0 + yield_ / freq
    if b <= 0.0:
        raise PricingError(f"yield {yield_} not allowed: b must be > 0")
    sum_n_pv = 0.0
    sum_pv_n_n1 = 0.0
    for _date, amount, n in flows:
        pv = amount * b ** (-n)
        sum_n_pv += n * pv
        sum_pv_n_n1 += pv * n * (n + 1)
    macaulay = sum_n_pv / (freq * dirty)
    modified = macaulay / b
    convexity = sum_pv_n_n1 / (dirty * b * b * freq * freq)
    return macaulay, modified, convexity


def _effective_duration(
    inst: Instrument,
    settle: date,
    yield_: float,
    ex_coupon_days: int,
    dirty: float,
) -> float:
    """Parallel 1-bp shift: (P_down - P_up) / (2 * P0 * dy)."""
    p_up = price(inst, settle, yield_ + _BP, ex_coupon_days).dirty
    p_down = price(inst, settle, yield_ - _BP, ex_coupon_days).dirty
    return (p_down - p_up) / (2.0 * dirty * _BP)


def risk(
    inst: Instrument,
    settle: date,
    yield_: float,
    ex_coupon_days: int = 0,
) -> RiskResult:
    """Compute all CONVENTIONS §4 risk metrics for a bond.

    Raises PricingError for invalid inputs (same rules as pricing.price).
    """
    pr = price(inst, settle, yield_, ex_coupon_days)
    fl = settle_flows(inst, settle, ex_coupon_days)

    if not fl.flows:
        raise PricingError("no remaining cash flows — risk undefined")

    macaulay, modified, convexity = _compute_analytical(
        fl.flows, pr.dirty, yield_, inst.frequency
    )
    dp_dy = -modified * pr.dirty
    dv01 = modified * pr.dirty * _BP
    eff_dur = _effective_duration(inst, settle, yield_, ex_coupon_days, pr.dirty)
    elasticity = -modified * yield_

    return RiskResult(
        dirty=pr.dirty,
        macaulay=macaulay,
        modified=modified,
        dp_dy=dp_dy,
        convexity=convexity,
        dv01=dv01,
        effective_duration=eff_dur,
        elasticity=elasticity,
    )