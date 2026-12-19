"""Holiday and weekend settlement tests per docs/CONVENTIONS.md §2–§3.

Step 3b-1.  Owner decision (final): settlement dates are NOT adjusted by
the engine — the settlement date is an input, used exactly as given.
Payment dates ARE adjusted by the business-day convention (the schedule's
payment_date via cal.adjust).  This file pins that behaviour; it does not
change it.

Every date below is derived by running Python from the schedule or the
calendar module (scans, calendar.monthrange, cal.adjust) — never
hand-picked, never hand-computed.  Tolerances follow existing
conventions: 1e-12 for float64 value comparison (same as cash-flow
parity and Step 3a).

Case (2) — settlement on a holiday — is covered for the 'US' and 'TARGET'
calendars (Step 3b-2; both registered in src/yubi_bond/calendars.py since
Step 1b-2 with QuantLib parity verified).  The India calendar does not
exist in this repo yet and is added in a later step per owner decision, so
no test or placeholder for India is written here.
"""
from __future__ import annotations

import calendar as stdcal
from datetime import date, timedelta

import pytest

from yubi_bond.calendars import FOLLOWING, MODIFIED_FOLLOWING, get_calendar
from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.schedule import build_schedule

FACE = 1000.0
RATE = 0.06
ISSUE = date(2024, 1, 15)
MATURITY = date(2027, 1, 15)
YIELD = 0.05
TOL = 1e-12         # float64 value comparison (matches Step 3a / parity tests)
NOISE_GUARD = 1e-9  # "the two prices differ" guard — far above float noise


def _bond(**kw) -> Instrument:
    """3-year semi-annual bullet, 30/360, weekends-only, Following."""
    defaults = dict(
        face=FACE,
        coupon_rate=RATE,
        issue_date=ISSUE,
        maturity_date=MATURITY,
        frequency=2,
        day_count="30/360",
    )
    defaults.update(kw)
    return Instrument(**defaults)


def _dc(inst: Instrument, prev: date, next_: date):
    """Day-count module + the context build_schedule/pricing supplies.

    Identical to the Step 3a helper (tests/test_ex_coupon.py).
    """
    dc = get_daycount(inst.day_count)
    ctx = {
        "frequency": inst.frequency,
        "termination": inst.maturity_date,
        "ref_start": prev,
        "ref_end": next_,
    }
    return dc, ctx


def _expected(inst: Instrument, settle: date, yield_: float) -> dict:
    """Independent CONVENTIONS §3 recomputation (non-ex path).

    Never calls settle_flows/price.  Requires settle strictly inside a
    period (accrual_start <= settle < accrual_end), which every case in
    this file guarantees by construction.  Mirrors the Step 3a helper with
    the ex-coupon branch removed (no ex window is exercised here).
    """
    periods = build_schedule(inst)
    i = next(k for k, p in enumerate(periods) if p.accrual_start <= settle < p.accrual_end)
    prev, next_ = periods[i].accrual_start, periods[i].accrual_end
    dc, ctx = _dc(inst, prev, next_)
    w = dc.year_fraction(settle, next_, **ctx) / dc.year_fraction(prev, next_, **ctx)
    coupon = periods[i].coupon_amount
    accrued = coupon * dc.year_fraction(prev, settle, **ctx) / dc.year_fraction(prev, next_, **ctx)
    b = 1.0 + yield_ / inst.frequency
    dirty = sum(
        (periods[j].coupon_amount + periods[j].principal) * b ** (-(w + (j - i)))
        for j in range(i, len(periods))
    )
    return {"i": i, "prev": prev, "next": next_, "w": w, "accrued": accrued, "dirty": dirty}


def _first_weekend_days(periods) -> tuple[date, date]:
    """First Saturday and first Sunday at/after the schedule start (scan)."""
    sat = sun = None
    d = periods[0].accrual_start
    while d <= periods[-1].accrual_end and (sat is None or sun is None):
        if sat is None and d.weekday() == 5:
            sat = d
        elif sun is None and d.weekday() == 6:
            sun = d
        d += timedelta(days=1)
    assert sat is not None and sun is not None, "schedule span must contain a weekend"
    return sat, sun


def _mid(p) -> date:
    """Midpoint of a period's accrual window (derived from the schedule)."""
    return p.accrual_start + (p.accrual_end - p.accrual_start) // 2


def _month_end(y: int, m: int) -> date:
    """Last day of month m in year y (calendar.monthrange — no hand arithmetic)."""
    return date(y, m, stdcal.monthrange(y, m)[1])


def _first_weekday_holiday(periods, cal) -> date:
    """First Monday-to-Friday date at/after the schedule start that the
    calendar reports as NOT a business day (scan — never hand-picked)."""
    d = periods[0].accrual_start
    while d <= periods[-1].accrual_end:
        if d.weekday() < 5 and cal.is_business_day(d) is False:
            return d
        d += timedelta(days=1)
    raise AssertionError("schedule span must contain a weekday holiday")


def _next_business_day(cal, d: date) -> date:
    """First business day strictly after d, per the calendar (scan)."""
    d += timedelta(days=1)
    while cal.is_business_day(d) is False:
        d += timedelta(days=1)
    return d


# ------------------------------------------------- (1) weekend settlement is used as given

def test_settlement_on_saturday_and_sunday_is_used_as_given():
    """Settlement on a Saturday and on a Sunday: pricing succeeds, accrued
    uses the calendar date given, and the result equals the price at that
    same date computed independently in the test.  The engine does NOT
    adjust the settlement date (owner decision, final)."""
    inst = _bond()
    cal = get_calendar(inst.calendar)
    periods = build_schedule(inst)
    sat, sun = _first_weekend_days(periods)
    coupon_dates = {p.accrual_end for p in periods}

    for settle, wd in ((sat, 5), (sun, 6)):
        # dates are genuinely weekends and non-business days per the module
        assert settle.weekday() == wd
        assert cal.is_business_day(settle) is False
        # inside the settlement range and not a coupon date (no roll ambiguity)
        assert periods[0].accrual_start <= settle <= periods[-1].accrual_end
        assert settle not in coupon_dates

        pr = price(inst, settle, YIELD)  # pricing succeeds on a weekend
        exp = _expected(inst, settle, YIELD)  # independent recomputation at the SAME date
        assert abs(pr.accrued - exp["accrued"]) <= TOL
        assert abs(pr.dirty - exp["dirty"]) <= TOL
        assert abs(pr.w - exp["w"]) <= TOL
        assert (pr.prev, pr.next) == (exp["prev"], exp["next"])

        # The engine did not adjust the settlement: pricing at the
        # Following-adjusted date gives a DIFFERENT price, so the reported
        # figures above can only be the raw-date price.
        adj = cal.adjust(settle, FOLLOWING)
        assert adj != settle
        pr_adj = price(inst, adj, YIELD)
        assert abs(pr.dirty - pr_adj.dirty) > NOISE_GUARD


# ------------------------------------------------- (2) holiday settlement is used as given


def _settlement_on_holiday_checks(cal_name: str) -> None:
    """Shared body for case (2): settlement on the first weekday holiday of
    the named calendar is used exactly as given — never adjusted.

    Owner decision (STEP 3b-2, final): scan from the schedule start and pick
    the first Monday-to-Friday date on which the calendar reports
    is_business_day False; use it as the settlement date.  Assert pricing
    succeeds, accrued/dirty/w match the independent recomputation at that
    SAME date to 1e-12, and pricing at the next business day (per the
    calendar) differs by more than 1e-9 — so the reported figures can only
    be the raw-date price.  Every date comes from running the calendar
    module; nothing is hand-picked.  India is added in a later step.
    """
    inst = _bond(calendar=cal_name)
    cal = get_calendar(cal_name)
    periods = build_schedule(inst)
    settle = _first_weekday_holiday(periods, cal)
    coupon_dates = {p.accrual_end for p in periods}

    # a genuine weekday holiday (Mon-Fri), inside the settlement range and
    # not a coupon/accrual-end date — no roll-path ambiguity
    assert settle.weekday() < 5
    assert cal.is_business_day(settle) is False
    assert periods[0].accrual_start <= settle < periods[-1].accrual_end
    assert settle not in coupon_dates

    pr = price(inst, settle, YIELD)  # pricing succeeds on the holiday
    exp = _expected(inst, settle, YIELD)  # independent recomputation, SAME date
    assert abs(pr.accrued - exp["accrued"]) <= TOL
    assert abs(pr.dirty - exp["dirty"]) <= TOL
    assert abs(pr.w - exp["w"]) <= TOL
    assert (pr.prev, pr.next) == (exp["prev"], exp["next"])

    nxt = _next_business_day(cal, settle)
    assert cal.is_business_day(nxt) is True
    assert nxt != settle
    pr_next = price(inst, nxt, YIELD)
    assert abs(pr.dirty - pr_next.dirty) > NOISE_GUARD


def test_settlement_on_us_holiday_is_used_as_given():
    """Case (2a): settlement on a US weekday holiday (scan-derived)."""
    _settlement_on_holiday_checks("US")


def test_settlement_on_target_holiday_is_used_as_given():
    """Case (2b): settlement on a TARGET weekday holiday (scan-derived)."""
    _settlement_on_holiday_checks("TARGET")


# ------------------------------------------------- (3) weekend coupon date under Following

def test_weekend_payment_date_following_flow_uses_accrual_end():
    """A coupon payment date falling on a weekend, Following convention.

    DOCUMENTED RULE (asserted as the code does today; owner to confirm):
    build_schedule stores the ADJUSTED date in SchedulePeriod.payment_date
    (schedule.py: cal.adjust(b, bd_convention)), but pricing discounts the
    cash flows at the UNADJUSTED accrual end date — pricing.py builds its
    flows from periods[j].accrual_end, and payment_date is referenced only
    by the CLI/report/run output code, never in the maths.  So for a weekend
    coupon the cash-flow date used for discounting is the accrual end date,
    and the adjusted payment date never enters discounting.  Do not change
    either side without an owner decision.
    """
    inst = _bond(frequency=12)  # monthly grid -> weekend accrual ends exist
    cal = get_calendar(inst.calendar)
    periods = build_schedule(inst)
    p = next((q for q in periods if q.accrual_end.weekday() >= 5), None)
    assert p is not None, "monthly grid must contain a weekend accrual end"

    settle = _mid(p)  # strictly inside the period (derived from the schedule)
    pr = price(inst, settle, YIELD)
    exp = _expected(inst, settle, YIELD)
    assert abs(pr.accrued - exp["accrued"]) <= TOL
    assert abs(pr.dirty - exp["dirty"]) <= TOL

    # the accrual end is a genuine weekend, adjusted away by Following
    assert cal.is_business_day(p.accrual_end) is False
    assert p.payment_date != p.accrual_end
    assert cal.is_business_day(p.payment_date) is True

    # the rule in code terms: settle is inside period p, so the FIRST flow
    # is period p's — and its date is the accrual end, not the payment date.
    assert pr.flows[0][0] == p.accrual_end
    assert pr.flows[0][0] != p.payment_date


# ------------------------------------------------- (4) Modified Following at month end

def test_modified_following_month_end_calendar_stays_in_month():
    """Calendar level: for a month-end that Following would push into the
    next month, Modified Following keeps the payment in the same month."""
    cal = get_calendar("weekends-only")
    found = None
    y, m = ISSUE.year, ISSUE.month
    while found is None and (y, m) <= (MATURITY.year, MATURITY.month):
        d = _month_end(y, m)  # derived month-end, no hand-picked dates
        if not cal.is_business_day(d):
            fwd = cal.adjust(d, FOLLOWING)
            if (fwd.year, fwd.month) != (d.year, d.month):
                found = (d, fwd)
                break
        m += 1
        if m == 13:
            m, y = 1, y + 1
    assert found is not None, "weekends-only must have a weekend month-end in range"

    d, fwd = found
    assert d.weekday() >= 5  # derived: the crossing case is a weekend month-end
    assert cal.is_business_day(d) is False
    assert fwd > d  # Following crossed into the next month (established above)

    mf = cal.adjust(d, MODIFIED_FOLLOWING)
    assert (mf.year, mf.month) == (d.year, d.month)  # stays in the same month
    assert cal.is_business_day(mf) is True
    assert mf < d  # fallback walks backwards within the month


def test_modified_following_eom_schedule_keeps_payment_in_month():
    """Schedule level: an EOM bond (every accrual end is a month-end,
    derived via calendar.monthrange) priced with Modified Following keeps
    every payment date in its accrual end's month."""
    mat_eom = _month_end(MATURITY.year, MATURITY.month)  # derived month-end maturity
    inst = Instrument(
        face=FACE,
        coupon_rate=RATE,
        issue_date=ISSUE,
        maturity_date=mat_eom,
        frequency=2,
        day_count="30/360",
        eom=True,
        bd_convention="Modified Following",
    )
    cal = get_calendar(inst.calendar)
    periods = build_schedule(inst)
    assert periods, "schedule must be non-empty"

    # the fixture really is month-ended at every accrual end (derived check)
    for p in periods:
        assert p.accrual_end.day == stdcal.monthrange(p.accrual_end.year, p.accrual_end.month)[1]

    # the pin: payment date stays in the same month as its accrual end
    for p in periods:
        assert (p.payment_date.year, p.payment_date.month) == (
            p.accrual_end.year,
            p.accrual_end.month,
        )

    adjusted = [p for p in periods if p.payment_date != p.accrual_end]
    assert adjusted, "EOM grid must contain a non-business-day month-end"
    for p in adjusted:
        assert cal.is_business_day(p.accrual_end) is False
        assert cal.is_business_day(p.payment_date) is True
        assert p.payment_date == cal.adjust(p.accrual_end, MODIFIED_FOLLOWING)
        assert p.payment_date < p.accrual_end  # fallback walks backwards in-month