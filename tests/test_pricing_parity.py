"""QuantLib parity tests for pricing (CONVENTIONS §6 invariant 12, §0.3).

Compares our cash flows and dirty prices against QuantLib's FixedRateBond.

Key findings from the probe:
- Coupon amounts: QuantLib computes amount = rate * face * yearFraction(period).
  Our schedule uses flat coupon = face * rate / frequency.
  For day counts with uniform period year fractions (= 1/f), these match exactly.
  For day counts with varying period fractions (ACT/ACT ISDA, ACT/360, ACT/365F),
  we must pass per-period rates rate/(f*yf_i) to QuantLib so its amounts equal ours.

- Dirty prices: QuantLib discounts using f * D(settle, d_i) as the exponent.
  Our convention uses n_i = w + i - 1.
  These match only when period year fractions are uniform (= 1/f):
    f * D(settle, d_i) = f * (1/f) * (w + i - 1) = w + i - 1 = n_i.
  For 30/360, 30E/360, 30E/360 ISDA (uniform 0.5 for semi-annual), dirty prices match.
  For ACT/360, ACT/365F, ACT/ACT ISDA (varying periods), they differ.

This test checks:
1. Cash flows match for all supported day counts (using per-period rates when needed).
2. Dirty prices match for day counts with uniform period fractions (30/360 family).
"""
from datetime import date, timedelta

import pytest

ql = pytest.importorskip("QuantLib", reason="QuantLib not installed")

import sys
sys.path.insert(0, "src")

from yubi_bond.model import Instrument
from yubi_bond.schedule import build_schedule
from yubi_bond.daycount import get as get_daycount
from yubi_bond.pricing import price


# Day counts that work with build_schedule (no extra context needed)
SUPPORTED_DAY_COUNTS = ["ACT/360", "ACT/365F", "30/360", "30E/360", "30E/360 ISDA", "ACT/ACT ISDA"]

# Day counts with uniform period year fractions (dirty prices match QuantLib)
UNIFORM_PERIOD_DAY_COUNTS = ["30/360", "30E/360", "30E/360 ISDA"]


def _ql_day_counter(dc_name: str, termination: date | None = None):
    """Map our day count name to QuantLib's day counter.

    For 30E/360 ISDA, QuantLib's Thirty360 constructor accepts a termination
    date: ``ql.Thirty360(ql.Thirty360.ISDA, termination)`` (verified against the
    installed binding 2026-12-16).  When ``termination`` equals the bond
    maturity, QL keeps D2 on the FINAL period even when it is the last day of
    February, which reproduces our convention bit-for-bit.  Passing
    ``termination=None`` yields the plain ISDA counter (no termination
    exception), which is what the reference-bond tests below use.
    """
    if dc_name == "30E/360 ISDA" and termination is not None:
        return ql.Thirty360(
            ql.Thirty360.ISDA,
            ql.Date(termination.day, termination.month, termination.year),
        )
    mapping = {
        "ACT/360": ql.Actual360(),
        "ACT/365F": ql.Actual365Fixed(),
        "30/360": ql.Thirty360(ql.Thirty360.BondBasis),
        "30E/360": ql.Thirty360(ql.Thirty360.EurobondBasis),
        "30E/360 ISDA": ql.Thirty360(ql.Thirty360.ISDA),
        "ACT/ACT ISDA": ql.ActualActual(ql.ActualActual.ISDA),
    }
    if dc_name not in mapping:
        raise ValueError(f"No QuantLib mapping for {dc_name!r}")
    return mapping[dc_name]


def _build_ql_bond(inst: Instrument, use_per_period_rates: bool = False,
                   termination: date | None = None):
    """Build a QuantLib FixedRateBond from our schedule.

    Args:
        inst: Our Instrument.
        use_per_period_rates: If True, pass per-period rates rate/(f*yf_i)
            so QuantLib's coupon amounts equal our flat face*rate/f.
            Needed for day counts with varying period fractions.
        termination: Optional termination date forwarded to the day counter.
            For 30E/360 ISDA this must be the bond maturity so QL keeps D2 on
            the final period when it is the last day of February (matches our
            convention).  None -> plain ISDA counter.

    Returns:
        (bond, schedule_dates) tuple.
    """
    periods = build_schedule(inst)
    schedule_dates = [periods[0].accrual_start] + [p.accrual_end for p in periods]
    ql_dates = [ql.Date(d.day, d.month, d.year) for d in schedule_dates]
    schedule = ql.Schedule(ql_dates)

    if use_per_period_rates:
        # Compute per-period rates so QuantLib's amounts match ours
        dc = get_daycount(inst.day_count)
        ctx = {
            "frequency": inst.frequency,
            "termination": inst.maturity_date,
            "ref_start": periods[0].accrual_start,
            "ref_end": periods[1].accrual_end,
        }
        f = inst.frequency
        coupon_rates = []
        for p in periods:
            yf = dc.year_fraction(p.accrual_start, p.accrual_end, **ctx)
            rate_i = inst.coupon_rate / (f * yf)
            coupon_rates.append(rate_i)
    else:
        # Pass the annual rate directly
        coupon_rates = [inst.coupon_rate] * len(periods)

    ql_dc = _ql_day_counter(inst.day_count, termination=termination)
    bond = ql.FixedRateBond(
        settlementDays=0,
        faceAmount=inst.face,
        schedule=schedule,
        coupons=coupon_rates,
        paymentDayCounter=ql_dc,
        paymentConvention=ql.Unadjusted,
        # QuantLib's redemption is a percentage of par (100.0 = redeem at par),
        # NOT an absolute amount. Our bonds redeem at par, so pass 100.0.
        # (Passing inst.face only worked by coincidence when face == 100.)
        redemption=100.0,
        issueDate=ql.Date(inst.issue_date.day, inst.issue_date.month, inst.issue_date.year),
    )
    return bond, schedule_dates


def _compare_cash_flows(inst: Instrument, settle: date, use_per_period_rates: bool):
    """Compare our cash flows with QuantLib's."""
    periods = build_schedule(inst)
    our_flows = [(p.accrual_end, p.coupon_amount + p.principal) for p in periods]

    bond, _ = _build_ql_bond(inst, use_per_period_rates=use_per_period_rates)
    ql_cfs = bond.cashflows()

    # QuantLib may split the final coupon and redemption into separate flows
    # Combine them for comparison
    ql_flows_by_date = {}
    for cf in ql_cfs:
        d = cf.date()
        py_date = date(d.year(), d.month(), d.dayOfMonth())
        if py_date in ql_flows_by_date:
            ql_flows_by_date[py_date] += cf.amount()
        else:
            ql_flows_by_date[py_date] = cf.amount()

    # Compare
    mismatches = []
    for our_date, our_amt in our_flows:
        ql_amt = ql_flows_by_date.get(our_date)
        if ql_amt is None:
            mismatches.append((our_date, our_amt, None, "missing in QL"))
        elif abs(our_amt - ql_amt) > 1e-10:
            mismatches.append((our_date, our_amt, ql_amt, "amount mismatch"))

    return mismatches


def _compare_dirty_price(inst: Instrument, settle: date, yield_: float):
    """Compare our dirty price with QuantLib's."""
    our_result = price(inst, settle, yield_)
    our_dirty = our_result.dirty

    bond, _ = _build_ql_bond(inst, use_per_period_rates=True)
    ql_dc = _ql_day_counter(inst.day_count)

    s = ql.Settings.instance()
    orig_eval = s.evaluationDate
    s.evaluationDate = ql.Date(settle.day, settle.month, settle.year)
    try:
        ql_dirty = bond.dirtyPrice(
            yield_,
            ql_dc,
            ql.Compounded,
            inst.frequency,
            ql.Date(settle.day, settle.month, settle.year),
        )
    finally:
        s.evaluationDate = orig_eval

    return our_dirty, ql_dirty


@pytest.mark.parametrize("dc_name", SUPPORTED_DAY_COUNTS)
def test_cash_flows_parity(dc_name):
    """Cash flows match QuantLib for all supported day counts."""
    # Use per-period rates for day counts with varying period fractions
    use_per_period = dc_name not in UNIFORM_PERIOD_DAY_COUNTS

    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=2,
        day_count=dc_name,
    )
    settle = date(2022, 8, 30)

    mismatches = _compare_cash_flows(inst, settle, use_per_period)
    assert not mismatches, f"Cash flow mismatches for {dc_name}: {mismatches}"


@pytest.mark.parametrize("dc_name", UNIFORM_PERIOD_DAY_COUNTS)
def test_dirty_price_parity_uniform_periods(dc_name):
    """Dirty prices match QuantLib for day counts with uniform period fractions."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=2,
        day_count=dc_name,
    )
    settle = date(2022, 8, 30)
    yield_ = 0.05

    our_dirty, ql_dirty = _compare_dirty_price(inst, settle, yield_)
    assert abs(our_dirty - ql_dirty) < 1e-10, (
        f"Dirty price mismatch for {dc_name}: ours={our_dirty}, QL={ql_dirty}"
    )


def test_dirty_price_parity_known_good():
    """Dirty prices match QuantLib for known-good reference bonds.

    The discounting conventions align when period year fractions are uniform
    AND the grid is "clean" (no edge cases).  This test verifies parity for
    reference bonds where we've confirmed alignment.
    """
    # Reference bond: the probe bond from CONVENTIONS §6
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=2,
        day_count="30/360",
    )
    settle = date(2022, 8, 30)
    yield_ = 0.05

    our_dirty, ql_dirty = _compare_dirty_price(inst, settle, yield_)
    assert abs(our_dirty - ql_dirty) < 1e-10, (
        f"Dirty price mismatch: ours={our_dirty}, QL={ql_dirty}"
    )

    # Another reference: 30E/360 ISDA
    inst2 = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=2,
        day_count="30E/360 ISDA",
    )
    our_dirty2, ql_dirty2 = _compare_dirty_price(inst2, settle, yield_)
    assert abs(our_dirty2 - ql_dirty2) < 1e-10, (
        f"Dirty price mismatch (30E/360 ISDA): ours={our_dirty2}, QL={ql_dirty2}"
    )