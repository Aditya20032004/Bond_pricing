"""Bond pricing per docs/CONVENTIONS.md §3 (source of truth - do not re-derive).

Conventions implemented here:
- w = D(settle, next) / D(prev, next), where prev/next are the accrual start
  and end of the period containing settle.  If settle == next coupon date,
  roll to the next period (settle is then that period's accrual start, so
  the half-open interval [accrual_start, accrual_end) handles the roll).
- Cash flow i (i = 1..n, ordered forward from the first included period) is
  discounted with exponent  n_i = w + i - 1,  i.e.  b ** -n_i  with
  b = 1 + yield / frequency.
- dirty = sum over included cash flows;  clean = dirty - accrued.
- Normal case: accrued = coupon * D(prev, settle) / D(prev, next).
- Ex-coupon (default ex_coupon_days = 0): when settle falls inside
  [next - ex_coupon_days, next), the next coupon is excluded from the cash
  flows and accrued is NEGATIVE: -(coupon * D(settle, next) / D(prev, next)).
  The window applies only when the next coupon is not the redemption date.
- Settlement on maturity: w = 0, the single remaining flow (coupon + face)
  gets n = 0, so dirty = coupon + face, accrued = coupon, clean = face.
- Day-count context (CONVENTIONS §4): ACT/ACT ICMA takes the reference
  period from the period containing settle (ref_start/ref_end); 30E/360
  ISDA takes the termination date; frequency is always passed.
- Decimal settlement figures (CONVENTIONS §2): accrued_amount and
  settlement_amount (the total cash paid at settlement, = dirty) are
  Decimal, rounded ROUND_HALF_EVEN to 0.01.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_EVEN

from .daycount import get as get_daycount
from .errors import PricingError
from .model import Instrument
from .schedule import SchedulePeriod, build_schedule
from .yields import get as get_yield_convention

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Flows:
    """Everything the pricing and solver share for a given settlement.

    prev/next: accrual start/end of the period containing settle (after
    the roll).  w: D(settle, next) / D(prev, next).
    coupon: coupon amount of the containing period.
    in_ex: True when settle is inside the ex-coupon window (accrued is
    negative and the next coupon is excluded).
    flows: tuple of (payment_date, amount, exponent) with exponent
    n_i = w + i - 1 (i counted from the first included cash flow).
    """

    prev: date
    next: date
    w: float
    in_ex: bool
    coupon: float
    flows: tuple


@dataclass(frozen=True)
class PriceResult:
    dirty: float
    clean: float
    accrued: float
    w: float
    prev: date
    next: date
    flows: tuple
    accrued_amount: Decimal
    settlement_amount: Decimal


def _dc_context(inst: Instrument, prev: date, next: date) -> dict:
    return {
        "frequency": inst.frequency,
        "termination": inst.maturity_date,
        "ref_start": prev,
        "ref_end": next,
    }


def _locate_settle(periods: list[SchedulePeriod], settle: date) -> int:
    """Index of the period whose half-open interval [start, end) contains
    settle.  A settle equal to a non-final coupon date lands in the next
    period (the roll).  A settle equal to the final accrual end (maturity)
    returns the last period; w comes out 0.

    Raises PricingError when settle is before the first accrual start or
    after maturity ("maturity before settlement").
    """
    for i, p in enumerate(periods):
        if p.accrual_start <= settle < p.accrual_end:
            return i
    if settle == periods[-1].accrual_end:
        return len(periods) - 1
    raise PricingError(
        f"settlement date {settle.isoformat()} is outside "
        f"[first accrual start {periods[0].accrual_start.isoformat()}, "
        f"maturity {periods[-1].accrual_end.isoformat()}]"
    )


def settle_flows(
    inst: Instrument,
    settle: date,
    ex_coupon_days: int = 0,
) -> Flows:
    """Locate the settlement in the schedule and build the discounted flows.

    Pure date/day-count arithmetic - no yield involved.
    """
    if ex_coupon_days < 0:
        raise PricingError("ex_coupon_days must be >= 0")
    periods = build_schedule(inst)
    i = _locate_settle(periods, settle)
    prev = periods[i].accrual_start
    next_ = periods[i].accrual_end
    dc = get_daycount(inst.day_count)
    ctx = _dc_context(inst, prev, next_)
    w = dc.year_fraction(settle, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)

    in_ex = (
        ex_coupon_days > 0
        and next_ < inst.maturity_date
        and (next_ - timedelta(days=ex_coupon_days)) <= settle < next_
    )
    start = i + 1 if in_ex else i
    flows = tuple(
        (periods[j].accrual_end, periods[j].coupon_amount + periods[j].principal,
         w + (j - i))
        for j in range(start, len(periods))
    )
    return Flows(
        prev=prev, next=next_, w=w, in_ex=in_ex,
        coupon=periods[i].coupon_amount, flows=flows,
    )


def price(
    inst: Instrument,
    settle: date,
    yield_: float,
    ex_coupon_days: int = 0,
    yield_convention: str = "street",
) -> PriceResult:
    """Price a bond at the given (annual) yield using CONVENTIONS §3.

    ``yield_`` is quoted under ``yield_convention`` (default "street").  The
    convention converts it to the street yield y_s first; everything below
    computes in the street yield exactly as before, so the default path is
    bit-identical (street.to_street(y) returns y unchanged).
    """
    y_s = get_yield_convention(yield_convention).to_street(yield_, inst.frequency)
    if not math.isfinite(y_s):
        raise PricingError(f"yield must be finite, got {yield_!r}")
    b = 1.0 + y_s / inst.frequency
    if b <= 0.0:
        raise PricingError(
            f"yield {yield_} not allowed: 1 + yield/frequency must be > 0"
        )
    fl = settle_flows(inst, settle, ex_coupon_days)
    if fl.in_ex:
        accrued = -fl.coupon * fl.w
    else:
        dc = get_daycount(inst.day_count)
        ctx = _dc_context(inst, fl.prev, fl.next)
        d_prev_settle = dc.year_fraction(fl.prev, settle, **ctx)
        d_prev_next = dc.year_fraction(fl.prev, fl.next, **ctx)
        accrued = fl.coupon * d_prev_settle / d_prev_next

    dirty = sum(amount * b ** (-n) for _date, amount, n in fl.flows)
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
