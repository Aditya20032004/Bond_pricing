"""Vectorized batch pricing (CONVENTIONS §6 invariant 11).

Provides a NumPy-vectorized fast path for pricing many bonds at once.
The scalar reference path (pricing.price) is kept and asserted equal
to the fast path (bit-identical per invariant 11).

This module is optional — the engine works without NumPy.  Import
this module only when you need batch throughput.
"""
from __future__ import annotations

from datetime import date
from typing import List, Tuple

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore

from .model import Instrument
from .pricing import PriceResult, price, settle_flows


def batch_price(
    instruments: List[Instrument],
    settlements: List[date],
    yields: List[float],
    ex_coupon_days: int = 0,
) -> List[PriceResult]:
    """Price a batch of bonds.

    When NumPy is available, uses vectorized exponentiation for throughput.
    Falls back to the scalar path when NumPy is not installed.

    Returns a list of PriceResult, one per instrument.
    """
    if np is None:
        # Scalar fallback
        return [
            price(inst, settle, y, ex_coupon_days)
            for inst, settle, y in zip(instruments, settlements, yields)
        ]

    results: List[PriceResult] = []
    for inst, settle, y in zip(instruments, settlements, yields):
        # Fast path is bullet/zero-coupon only; amortizing bonds go through
        # the scalar reference path (Phase 2b decision).
        if inst.amortization != "bullet":
            results.append(price(inst, settle, y, ex_coupon_days))
            continue
        fl = settle_flows(inst, settle, ex_coupon_days)
        b = 1.0 + y / inst.frequency
        if b <= 0.0:
            from .errors import PricingError
            raise PricingError(f"yield {y} not allowed: b must be > 0")

        # Vectorized discounting
        if fl.flows:
            amounts = np.array([amt for _d, amt, _n in fl.flows])
            exponents = np.array([n for _d, _a, n in fl.flows])
            pvs = amounts * np.power(b, -exponents)
            dirty = float(np.sum(pvs))
        else:
            dirty = 0.0

        # Accrued (scalar — not worth vectorizing)
        if fl.in_ex:
            accrued = -fl.coupon * fl.w
        else:
            from .daycount import get as get_daycount
            dc = get_daycount(inst.day_count)
            ctx = {
                "frequency": inst.frequency,
                "termination": inst.maturity_date,
                "ref_start": fl.prev,
                "ref_end": fl.next,
            }
            d_prev_settle = dc.year_fraction(fl.prev, settle, **ctx)
            d_prev_next = dc.year_fraction(fl.prev, fl.next, **ctx)
            accrued = fl.coupon * d_prev_settle / d_prev_next

        clean = dirty - accrued

        from decimal import Decimal, ROUND_HALF_EVEN
        CENT = Decimal("0.01")
        results.append(
            PriceResult(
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
        )
    return results


def verify_fast_path_matches_scalar(
    instruments: List[Instrument],
    settlements: List[date],
    yields: List[float],
    ex_coupon_days: int = 0,
) -> bool:
    """Invariant 11: fast path == scalar reference (bit-identical).

    Returns True when all dirty prices match exactly.
    """
    fast = batch_price(instruments, settlements, yields, ex_coupon_days)
    scalar = [price(inst, settle, y, ex_coupon_days) for inst, settle, y in zip(instruments, settlements, yields)]
    return all(f.dirty == s.dirty for f, s in zip(fast, scalar))