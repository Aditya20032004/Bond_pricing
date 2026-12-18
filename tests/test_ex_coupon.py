"""Ex-coupon settlement tests per docs/CONVENTIONS.md §3.

Step 3a.  The ex-coupon rule is pinned by the owner's decision (final):
with ex_coupon_days > 0 and settlement inside the ex period
[next_coupon - ex_coupon_days, next_coupon), the next coupon is excluded
from the cash flows and accrued becomes
    -(coupon_amount * D(settle, next) / D(prev, next)).

Every expected value is computed in-test from our own schedule and
day-count modules (build_schedule + daycount.get) — no hand arithmetic.
Tolerances follow existing conventions: 1e-12 for float64 value
comparison (same as cash-flow parity), 1e-10 for the yield round trip
(same as the invariant test).
"""
from __future__ import annotations

from datetime import date, timedelta

from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.pricing import price, settle_flows
from yubi_bond.schedule import build_schedule
from yubi_bond.solver import solve_yield

EX_DAYS = 10
YIELD = 0.05
TOL = 1e-12     # float64 value comparison (matches cash-flow parity tolerance)
RT_TOL = 1e-10  # yield round trip (matches invariant-test tolerance)


def _bond() -> Instrument:
    """3-year semi-annual bullet, 30/360, backward grid from maturity."""
    return Instrument(
        face=1000.0,
        coupon_rate=0.06,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2027, 1, 15),
        frequency=2,
        day_count="30/360",
    )


def _ex_setup():
    """Settlement setup derived from the schedule — no hand-picked dates.

    Uses a non-final period so the 'next coupon' is a genuine coupon
    payment.  Returns (inst, i, prev, next_, settle_in, settle_before,
    settle_lo, settle_on) where:
      settle_in     strictly inside [next-ex, next)
      settle_before one day before the window starts (outside it)
      settle_lo     exactly next-ex (window's first day)
      settle_on     exactly next (the coupon date -> rolls)
    """
    inst = _bond()
    periods = build_schedule(inst)
    i = len(periods) - 2
    prev = periods[i].accrual_start
    next_ = periods[i].accrual_end
    assert next_ < inst.maturity_date, "setup requires a non-final period"
    settle_in = next_ - timedelta(days=EX_DAYS // 2)
    settle_before = next_ - timedelta(days=EX_DAYS + 1)
    settle_lo = next_ - timedelta(days=EX_DAYS)
    settle_on = next_
    assert prev <= settle_before, "ex window must fit inside the period"
    return inst, i, prev, next_, settle_in, settle_before, settle_lo, settle_on


def _dc(inst: Instrument, prev: date, next_: date):
    """Day-count module + the context build_schedule/pricing supplies."""
    dc = get_daycount(inst.day_count)
    ctx = {
        "frequency": inst.frequency,
        "termination": inst.maturity_date,
        "ref_start": prev,
        "ref_end": next_,
    }
    return dc, ctx


def _expected(inst: Instrument, settle: date, ex_coupon_days: int, yield_: float) -> dict:
    """Independent CONVENTIONS §3 recomputation from schedule + day-count.

    Never calls settle_flows/price.  The ex window follows the pinned
    decision: in_ex iff ex > 0 and next < maturity and next-ex <= settle <
    next.  When in_ex, the coupon paid at `next` is excluded and the first
    included flow carries exponent w + 1 (one period later on the grid).
    """
    periods = build_schedule(inst)
    i = next(k for k, p in enumerate(periods) if p.accrual_start <= settle < p.accrual_end)
    prev, next_ = periods[i].accrual_start, periods[i].accrual_end
    dc, ctx = _dc(inst, prev, next_)
    w = dc.year_fraction(settle, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
    coupon = periods[i].coupon_amount
    in_ex = (
        ex_coupon_days > 0
        and next_ < inst.maturity_date
        and (next_ - timedelta(days=ex_coupon_days)) <= settle < next_
    )
    if in_ex:
        accrued = -coupon * dc.year_fraction(settle, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
        start = i + 1
    else:
        accrued = coupon * dc.year_fraction(prev, settle, **ctx) / dc.year_fraction(prev, next_, **ctx)
        start = i
    b = 1.0 + yield_ / inst.frequency
    dirty = sum(
        (periods[j].coupon_amount + periods[j].principal) * b ** (-(w + (j - i)))
        for j in range(start, len(periods))
    )
    return {
        "i": i, "prev": prev, "next": next_, "w": w, "in_ex": in_ex,
        "accrued": accrued, "dirty": dirty, "coupon": coupon,
    }


# ------------------------------------------------- (1) inside window: negative accrued by formula

def test_settlement_inside_ex_period_gives_negative_accrued_per_formula():
    inst, i, prev, next_, settle_in, *_rest = _ex_setup()
    pr = price(inst, settle_in, YIELD, ex_coupon_days=EX_DAYS)
    fl = settle_flows(inst, settle_in, EX_DAYS)

    assert fl.in_ex is True
    assert (fl.prev, fl.next) == (prev, next_)
    assert pr.accrued < 0.0, f"accrued must be negative in the ex period, got {pr.accrued}"

    # Expected value from our own day-count module — CONVENTIONS §3 formula:
    dc, ctx = _dc(inst, prev, next_)
    coupon = build_schedule(inst)[i].coupon_amount
    expected = -coupon * dc.year_fraction(settle_in, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
    assert abs(pr.accrued - expected) <= TOL


# ------------------------------------------------- (2) dirty excludes the next coupon

def test_dirty_excludes_next_coupon_and_matches_independent_sum():
    inst, i, prev, next_, settle_in, *_rest = _ex_setup()
    pr = price(inst, settle_in, YIELD, ex_coupon_days=EX_DAYS)
    exp = _expected(inst, settle_in, EX_DAYS, YIELD)

    assert abs(pr.dirty - exp["dirty"]) <= TOL
    # the excluded coupon's payment date must not appear among the flows:
    assert all(d != next_ for d, _amount, _n in pr.flows)
    periods = build_schedule(inst)
    # first included flow is the coupon following the excluded one:
    assert pr.flows[0][0] == periods[i + 1].accrual_end
    # exactly one fewer cash flow than the non-ex case:
    pr_normal = price(inst, settle_in, YIELD, ex_coupon_days=0)
    assert len(pr.flows) == len(pr_normal.flows) - 1
    # street-convention identity still holds with negative accrued:
    assert abs(pr.clean - (pr.dirty - pr.accrued)) <= TOL


# ------------------------------------------------- (3) one day before the window: normal behaviour

def test_settlement_one_day_before_ex_window_is_normal():
    inst, i, prev, next_, _settle_in, settle_before, *_rest = _ex_setup()
    pr = price(inst, settle_before, YIELD, ex_coupon_days=EX_DAYS)
    exp = _expected(inst, settle_before, EX_DAYS, YIELD)

    assert exp["in_ex"] is False
    assert pr.accrued > 0.0, f"accrued must be positive outside the ex period, got {pr.accrued}"
    assert abs(pr.accrued - exp["accrued"]) <= TOL
    assert abs(pr.dirty - exp["dirty"]) <= TOL
    # the next coupon is included again:
    assert any(d == next_ for d, _amount, _n in pr.flows)


# ------------------------------------------------- (4) boundary days (documented rule)

def test_boundary_days_match_documented_rule():
    # Documented boundary rule (what the code does today, CONVENTIONS §3):
    #   the ex window is half-open [next - ex_coupon_days, next):
    #   * settle == next - ex_coupon_days -> inside (inclusive first day)
    #     -> in_ex True, negative accrued by the formula, next coupon excluded.
    #   * settle == next (the coupon date) -> _locate_settle rolls into the
    #     next period FIRST; the window never fires for the rolled-from
    #     period, and accrued is 0 on a coupon date.
    inst, i, prev, next_, _si, _sb, settle_lo, settle_on = _ex_setup()

    # lower boundary day: inside the window
    pr_lo = price(inst, settle_lo, YIELD, ex_coupon_days=EX_DAYS)
    dc, ctx = _dc(inst, prev, next_)
    coupon = build_schedule(inst)[i].coupon_amount
    expected_lo = -coupon * dc.year_fraction(settle_lo, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
    assert pr_lo.accrued < 0.0
    assert abs(pr_lo.accrued - expected_lo) <= TOL
    assert all(d != next_ for d, _amount, _n in pr_lo.flows)

    # upper boundary: settlement exactly on the coupon date rolls
    pr_on = price(inst, settle_on, YIELD, ex_coupon_days=EX_DAYS)
    periods = build_schedule(inst)
    assert pr_on.prev == next_, "settlement on a coupon date must roll to the next period"
    assert pr_on.next == periods[i + 1].accrual_end
    assert pr_on.accrued == 0.0, f"accrued must be zero on a coupon date, got {pr_on.accrued}"
    assert any(d == periods[i + 1].accrual_end for d, _amount, _n in pr_on.flows)


# ------------------------------------------------- (5) ex_coupon_days = 0 reproduces existing behavior

def test_ex_zero_reproduces_existing_behavior_exactly():
    inst, i, prev, next_, settle_in, *_rest = _ex_setup()
    # settle_in would be in_ex with EX_DAYS; with ex=0 every result must be
    # identical to the default (no-argument) call:
    pr_default = price(inst, settle_in, YIELD)
    pr_zero = price(inst, settle_in, YIELD, ex_coupon_days=0)
    assert pr_zero.dirty == pr_default.dirty
    assert pr_zero.clean == pr_default.clean
    assert pr_zero.accrued == pr_default.accrued
    assert pr_zero.flows == pr_default.flows

    fl = settle_flows(inst, settle_in, 0)
    assert fl.in_ex is False
    exp = _expected(inst, settle_in, 0, YIELD)
    assert exp["in_ex"] is False
    assert pr_zero.accrued > 0.0
    assert abs(pr_zero.accrued - exp["accrued"]) <= TOL
    assert abs(pr_zero.dirty - exp["dirty"]) <= TOL
    # the coupon that ex=EX_DAYS would exclude is included with ex=0:
    assert any(d == next_ for d, _amount, _n in pr_zero.flows)


# ------------------------------------------------- (6) yield round trip with the ex period active

def test_yield_round_trip_with_ex_period_active():
    inst, i, prev, next_, settle_in, *_rest = _ex_setup()
    y_star = 0.0537
    pr = price(inst, settle_in, y_star, ex_coupon_days=EX_DAYS)
    assert pr.dirty > 0.0, "solver requires a positive target price"

    yr = solve_yield(inst, settle_in, pr.dirty, y0=y_star, ex_coupon_days=EX_DAYS)
    assert yr.converged, f"solver failed with ex period active: {yr.reason}"
    assert yr.value is not None
    assert abs(yr.value - y_star) <= RT_TOL

    pr2 = price(inst, settle_in, yr.value, ex_coupon_days=EX_DAYS)
    assert abs(pr2.dirty - pr.dirty) <= RT_TOL
    # the round trip only closes if the solver priced the same excluded flow set:
    assert all(d != next_ for d, _amount, _n in pr2.flows)