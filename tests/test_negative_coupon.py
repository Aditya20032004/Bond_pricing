"""Negative-coupon tests per docs/CONVENTIONS.md §3 (coupon_rate < 0).

Step 3a.  The model accepts negative coupon rates; every downstream formula
(accrued, discounting, round trip, monotonicity) treats coupon amounts as
signed numbers.  Expected values are recomputed in-test from our own
schedule and day-count modules (build_schedule + daycount.get) — no hand
arithmetic.  Tolerances follow existing conventions: 1e-12 for float64
value comparison, 1e-10 for the yield round trip.
"""
from __future__ import annotations

from datetime import date

from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.schedule import build_schedule
from yubi_bond.solver import solve_yield

TOL = 1e-12     # float64 value comparison (matches cash-flow parity tolerance)
RT_TOL = 1e-10  # yield round trip (matches invariant-test tolerance)


def _bond(rate: float = -0.04) -> Instrument:
    """3-year semi-annual bullet, 30/360, backward grid from maturity."""
    return Instrument(
        face=1000.0,
        coupon_rate=rate,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2027, 1, 15),
        frequency=2,
        day_count="30/360",
    )


def _mid_settle(inst: Instrument) -> date:
    """Mid-period settlement derived from the schedule (no hand-picked date)."""
    periods = build_schedule(inst)
    p = periods[len(periods) // 2]
    return p.accrual_start + (p.accrual_end - p.accrual_start) // 2


def _expected(inst: Instrument, settle: date, yield_: float) -> dict:
    """Independent CONVENTIONS §3 recomputation from schedule + day-count.

    Never calls price().  No ex period here (ex_coupon_days defaults to 0).
    """
    periods = build_schedule(inst)
    i = next(k for k, p in enumerate(periods) if p.accrual_start <= settle < p.accrual_end)
    prev, next_ = periods[i].accrual_start, periods[i].accrual_end
    dc = get_daycount(inst.day_count)
    ctx = {
        "frequency": inst.frequency,
        "termination": inst.maturity_date,
        "ref_start": prev,
        "ref_end": next_,
    }
    w = dc.year_fraction(settle, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
    coupon = periods[i].coupon_amount
    accrued = coupon * dc.year_fraction(prev, settle, **ctx) / dc.year_fraction(prev, next_, **ctx)
    b = 1.0 + yield_ / inst.frequency
    dirty = sum(
        (periods[j].coupon_amount + periods[j].principal) * b ** (-(w + (j - i)))
        for j in range(i, len(periods))
    )
    return {"i": i, "prev": prev, "next": next_, "coupon": coupon,
            "accrued": accrued, "dirty": dirty}


# ------------------------------------------------- rate < 0 accepted; coupon amounts negative

def test_negative_rate_is_accepted_and_coupon_amounts_are_negative():
    inst = _bond(-0.04)  # construction must not raise for a negative rate
    assert inst.coupon_rate == -0.04
    periods = build_schedule(inst)
    assert periods, "schedule must be non-empty"
    assert all(p.coupon_amount < 0.0 for p in periods), \
        "every period's coupon amount must be negative"
    # the final period still nets positive (negative coupon + redemption):
    assert periods[-1].coupon_amount + periods[-1].principal > 0.0


# ------------------------------------------------- accrued lies between the coupon amount and 0

def test_accrued_lies_between_coupon_amount_and_zero():
    inst = _bond()
    settle = _mid_settle(inst)
    pr = price(inst, settle, 0.05)
    exp = _expected(inst, settle, 0.05)

    assert exp["coupon"] < 0.0
    assert exp["coupon"] < pr.accrued < 0.0, (
        f"accrued {pr.accrued} must lie strictly between coupon amount "
        f"{exp['coupon']} and 0")
    assert abs(pr.accrued - exp["accrued"]) <= TOL
    # dirty = clean + accrued identity holds with signed quantities:
    assert abs(pr.clean - (pr.dirty - pr.accrued)) <= TOL


# ------------------------------------------------- dirty == independent sum of discounted flows

def test_dirty_equals_independent_sum_of_discounted_flows():
    inst = _bond()
    settle = _mid_settle(inst)
    y = 0.05
    pr = price(inst, settle, y)
    exp = _expected(inst, settle, y)

    assert abs(pr.dirty - exp["dirty"]) <= TOL
    # flow structure straight from the schedule (payment dates + signed amounts):
    periods = build_schedule(inst)
    i = exp["i"]
    assert [(d, a) for d, a, _n in pr.flows] == [
        (p.accrual_end, p.coupon_amount + p.principal) for p in periods[i:]
    ]


# ------------------------------------------------- yield round trip

def test_yield_round_trip_with_negative_coupon():
    inst = _bond()
    settle = _mid_settle(inst)
    y_star = 0.05
    pr = price(inst, settle, y_star)
    assert pr.dirty > 0.0, "solver requires a positive target price"

    yr = solve_yield(inst, settle, pr.dirty, y0=y_star)
    assert yr.converged, f"solver failed: {yr.reason}"
    assert yr.value is not None
    assert abs(yr.value - y_star) <= RT_TOL

    pr2 = price(inst, settle, yr.value)
    assert abs(pr2.dirty - pr.dirty) <= RT_TOL


# ------------------------------------------------- price strictly decreasing in yield

def test_price_strictly_decreasing_in_yield():
    inst = _bond()
    settle = _mid_settle(inst)
    # -0.02 .. 0.10 in 0.01 steps; every yield keeps b = 1 + y/f > 0
    yields = [round(-0.02 + 0.01 * k, 4) for k in range(13)]
    prices = [price(inst, settle, y).dirty for y in yields]
    for y_lo, y_hi, p_lo, p_hi in zip(yields, yields[1:], prices, prices[1:]):
        assert p_lo > p_hi, (
            f"price must strictly decrease with yield: "
            f"P({y_lo})={p_lo} not > P({y_hi})={p_hi}")