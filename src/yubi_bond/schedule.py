"""Coupon schedule generation per docs/CONVENTIONS.md section 2.

Grid construction (always computed from the anchor, never iteratively):

- No first_coupon_date: anchor = maturity, C_k = maturity - k*step (k >= 0)
  while C_k >= issue_date.  Front stub applies (short/long).
- first_coupon_date given: anchor = fcd, C_k = fcd + k*step (k >= 0) while
  C_k <= maturity_date.  Back stub applies (short/long).

First period always starts at issue_date; last period always ends at
maturity_date.  Payment dates = accrual end dates adjusted with the
business-day convention; the final payment date is therefore the adjusted
maturity.  Principal is a bullet: face at maturity, zero elsewhere.

Note: ACT/ACT ICMA requires a reference coupon period (ctx['ref_start']/
ctx['ref_end']); the schedule layer supplies it as the period's own accrual
span, so every registered day count can build a schedule.
"""
from __future__ import annotations

import calendar as _stdcal
from dataclasses import dataclass
from datetime import date
from typing import List

from .calendars import get_calendar
from .daycount import get as get_daycount
from .model import Instrument


def shift_months(anchor: date, months: int, eom: bool) -> date:
    """Add `months` to `anchor`, always computed from the anchor itself.

    EOM rule: if `eom` is True and the anchor is the last day of its month,
    the result is the last day of the target month.  If the anchor is not a
    month-end, EOM has no effect: the anchor's day is kept, clamped to the
    target month's length.
    """
    total = anchor.year * 12 + (anchor.month - 1) + months
    y = total // 12
    m = total % 12 + 1
    last = _stdcal.monthrange(y, m)[1]
    if eom and anchor.day == _stdcal.monthrange(anchor.year, anchor.month)[1]:
        return date(y, m, last)
    return date(y, m, min(anchor.day, last))


@dataclass(frozen=True)
class SchedulePeriod:
    """One payment period: accrual span, adjusted payment date, cash fields."""

    accrual_start: date
    accrual_end: date
    payment_date: date
    year_fraction: float
    coupon_amount: float
    principal: float
    remaining_notional: float  # face left after this period's principal


def grid_dates(inst: Instrument) -> List[date]:
    """Unadjusted coupon grid dates (C_k), strictly increasing."""
    step = 12 // inst.frequency
    if inst.first_coupon_date is None:
        anchor, sign, stop_at = inst.maturity_date, -1, inst.issue_date
        stop = lambda c: c < stop_at  # noqa: E731
    else:
        anchor, sign, stop_at = inst.first_coupon_date, 1, inst.maturity_date
        stop = lambda c: c > stop_at  # noqa: E731
    out: List[date] = []
    k = 0
    while True:
        c = shift_months(anchor, sign * k * step, inst.eom)
        if stop(c):
            break
        out.append(c)
        k += 1
    return sorted(out)


def build_schedule(inst: Instrument) -> List[SchedulePeriod]:
    """Build the period list for `inst` (see module docstring for rules)."""
    grid = grid_dates(inst)
    coupons = [d for d in grid if d > inst.issue_date]
    if not coupons:
        raise ValueError("no coupon date strictly after issue_date")
    # long front (backward grid only): skip the first grid date when issue is off-grid
    if (
        inst.first_coupon_date is None
        and inst.stub_front == "long"
        and inst.issue_date not in grid
    ):
        coupons = coupons[1:]
    # long back (forward grid only): drop the last grid date short of maturity
    if (
        inst.first_coupon_date is not None
        and coupons
        and coupons[-1] < inst.maturity_date
        and inst.stub_back == "long"
    ):
        coupons = coupons[:-1]

    boundaries = [inst.issue_date, *coupons]
    if boundaries[-1] != inst.maturity_date:
        boundaries.append(inst.maturity_date)

    dc = get_daycount(inst.day_count)
    cal = get_calendar(inst.calendar)
    ctx = {"termination": inst.maturity_date, "frequency": inst.frequency}
    remaining = inst.face

    # Compute principal schedule based on amortization type
    n_periods = len(boundaries) - 1
    if inst.amortization == "bullet":
        # Bullet: face at maturity, zero elsewhere (existing behavior)
        principals = [0.0] * n_periods
        principals[-1] = inst.face
    elif inst.amortization == "equal":
        # Equal: each period repays face/n, last absorbs residue
        equal_principal = inst.face / n_periods
        principals = [equal_principal] * n_periods
        # Last period absorbs the residue so principal sums to face exactly
        principals[-1] = inst.face - sum(principals[:-1])
    else:  # custom
        # Custom: use principal_fractions[i] * face (one fraction per period)
        assert inst.principal_fractions is not None  # validated in __post_init__
        if len(inst.principal_fractions) != n_periods:
            raise ValueError(
                f"custom amortization needs one principal_fraction per period: "
                f"got {len(inst.principal_fractions)} fractions for {n_periods} periods"
            )
        principals = [frac * inst.face for frac in inst.principal_fractions]
        # Ensure exact sum by adjusting last period
        principals[-1] = inst.face - sum(principals[:-1])

    # Compute per-period coupon based on notional at start of each period
    coupons = []
    notional = inst.face
    for i in range(n_periods):
        coupon_i = notional * inst.coupon_rate / inst.frequency
        coupons.append(coupon_i)
        notional -= principals[i]

    periods: List[SchedulePeriod] = []
    remaining = inst.face
    for i in range(n_periods):
        a, b = boundaries[i], boundaries[i + 1]
        principal = principals[i]
        coupon_amount = coupons[i]
        # Supply the ICMA reference period (the period's own accrual span);
        # the other conventions ignore the extra ctx keys.
        yf = dc.year_fraction(a, b, **ctx, ref_start=a, ref_end=b)
        payment = cal.adjust(b, inst.bd_convention)
        remaining -= principal
        if i == n_periods - 1:
            # Principal sums to face exactly, so the notional ends at exactly 0.
            remaining = 0.0
        periods.append(
            SchedulePeriod(a, b, payment, yf, coupon_amount, principal, remaining)
        )
    return periods
