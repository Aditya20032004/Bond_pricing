"""Vectorized batch pricing (CONVENTIONS §6 invariant 11).

Provides a fast path for pricing many bonds at once: bullet and zero-coupon
bonds go through the Numba kernel in fast_kernels.py, which mirrors the
scalar reference path's operation order exactly so fast == scalar is
bit-identical (PHASE 4 decision).  The scalar reference path (pricing.price)
is kept and asserted equal to the fast path.  Amortizing bonds use the
scalar reference path (Phase 2b decision).  The pre-Phase-4 NumPy
vectorization is kept as ``numpy_reference_dirty`` for tests only.

This module is optional — the engine works without NumPy/Numba, in which
case batch_price falls back to the scalar path.  Import this module only
when you need batch throughput.
"""
from __future__ import annotations

from datetime import date
from typing import List, Optional, Sequence, Tuple, cast

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore

try:
    from .fast_kernels import bullet_dirty
except ImportError:
    bullet_dirty = None  # type: ignore

from .model import Instrument
from .pricing import Flows, PriceResult, price, settle_flows


def batch_price(
    instruments: List[Instrument],
    settlements: List[date],
    yields: List[float],
    ex_coupon_days: int = 0,
) -> List[PriceResult]:
    """Price a batch of bonds.

    Bullet (and zero-coupon, i.e. bullet with coupon_rate 0.0) bonds go
    through the Numba kernel ``fast_kernels.bullet_dirty``, which mirrors
    the scalar reference path's operation order exactly (PHASE 4 decision:
    fast == scalar bit-identical, no tolerance).  Amortizing bonds go
    through the scalar reference path (Phase 2b decision).  Without NumPy
    or Numba the whole batch falls back to the scalar path.

    Returns a list of PriceResult, one per instrument, in input order.
    """
    if np is None or bullet_dirty is None:
        # Scalar fallback (NumPy or Numba not installed)
        return [
            price(inst, settle, y, ex_coupon_days)
            for inst, settle, y in zip(instruments, settlements, yields)
        ]

    results: List[Optional[PriceResult]] = [None] * len(instruments)
    bullet_slots: List[int] = []
    bullet_flows: List[Flows] = []
    w_list: List[float] = []
    coupon_list: List[float] = []
    face_list: List[float] = []
    freq_list: List[int] = []
    yield_list: List[float] = []
    n_list: List[int] = []

    for k, (inst, settle, y) in enumerate(zip(instruments, settlements, yields)):
        # Fast path is bullet/zero-coupon only; amortizing bonds go through
        # the scalar reference path (Phase 2b decision).
        if inst.amortization != "bullet":
            results[k] = price(inst, settle, y, ex_coupon_days)
            continue

        fl = settle_flows(inst, settle, ex_coupon_days)
        b = 1.0 + y / inst.frequency
        if b <= 0.0:
            from .errors import PricingError
            raise PricingError(f"yield {y} not allowed: b must be > 0")

        bullet_slots.append(k)
        bullet_flows.append(fl)
        w_list.append(fl.w)
        # Bullet coupon amounts are uniform across periods (schedule.build_schedule:
        # the notional stays at face until maturity), so the located period's
        # coupon is the per-period amount for every remaining flow.
        coupon_list.append(fl.coupon)
        face_list.append(inst.face)
        freq_list.append(inst.frequency)
        yield_list.append(y)
        n_list.append(len(fl.flows))

    if bullet_slots:
        dirty_vals = bullet_dirty(
            np.array(w_list, dtype=np.float64),
            np.array(coupon_list, dtype=np.float64),
            np.array(face_list, dtype=np.float64),
            np.array(freq_list, dtype=np.int64),
            np.array(yield_list, dtype=np.float64),
            np.array(n_list, dtype=np.int64),
        )
    else:
        dirty_vals = ()

    for slot, fl, d in zip(bullet_slots, bullet_flows, dirty_vals):
        dirty = float(d)

        # Accrued (scalar — not worth vectorizing)
        if fl.in_ex:
            accrued = -fl.coupon * fl.w
        else:
            from .daycount import get as get_daycount
            dc = get_daycount(instruments[slot].day_count)
            ctx = {
                "frequency": instruments[slot].frequency,
                "termination": instruments[slot].maturity_date,
                "ref_start": fl.prev,
                "ref_end": fl.next,
            }
            d_prev_settle = dc.year_fraction(fl.prev, settlements[slot], **ctx)
            d_prev_next = dc.year_fraction(fl.prev, fl.next, **ctx)
            accrued = fl.coupon * d_prev_settle / d_prev_next

        clean = dirty - accrued

        from decimal import Decimal, ROUND_HALF_EVEN
        CENT = Decimal("0.01")
        results[slot] = PriceResult(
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
    # Every slot is filled by construction: amortizing bonds in the first
    # pass, bullet bonds after the kernel call (the zip covers exactly the
    # slots collected above).
    return cast(List[PriceResult], results)


def numpy_reference_dirty(flows: Sequence[Tuple], b: float) -> float:
    """The pre-Phase-4 vectorized NumPy discounting, kept as a reference.

    TEST-ONLY (PHASE 4 decision): batch_price no longer uses this path — the
    Numba kernel in fast_kernels.py replaced it.  It discounts with np.power
    and sums pairwise via np.sum, a different order than the scalar loop, so
    on long-flow draws it can differ from pricing.price in the last bits
    (~1e-14 relative, measured on the corpus).  Never assert exact equality
    against the scalar path with it; the kernel is the fast path that is
    bit-exact.

    ``flows`` is a settle_flows-style list of (date, amount, exponent) tuples.
    Requires NumPy (this module's optional import).
    """
    if np is None:  # pragma: no cover - only reachable without NumPy installed
        raise ImportError("numpy_reference_dirty requires NumPy")
    amounts = np.array([amt for _d, amt, _n in flows])
    exponents = np.array([n for _d, _a, n in flows])
    pvs = amounts * np.power(b, -exponents)
    return float(np.sum(pvs))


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