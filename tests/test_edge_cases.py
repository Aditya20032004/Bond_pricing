"""Edge case tests per docs/CONVENTIONS.md §7.

Covers boundary conditions and unusual inputs that the engine must handle
correctly without crashing or producing silent wrong values.
"""
from __future__ import annotations

import math
from datetime import date

import pytest

from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.risk import risk
from yubi_bond.solver import _price_and_deriv, solve_yield
from yubi_bond.errors import PricingError, SolverError


# ---------------------------------------------------------------- leap-day maturity

def test_leap_day_maturity():
    """Leap-day maturity (Feb 29) is handled correctly."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 2, 29),  # leap day
        maturity_date=date(2024, 2, 29),  # leap day
        frequency=2,
        day_count="30/360",
    )
    settle = date(2022, 6, 15)
    pr = price(inst, settle, 0.05)
    assert pr.dirty > 0
    assert pr.clean > 0


# ---------------------------------------------------------------- Feb 28/29/30/31 under 30/360 variants

@pytest.mark.parametrize("dc_name", ["30/360", "30E/360", "30E/360 ISDA"])
def test_feb_end_under_30_360_variants(dc_name):
    """Feb 28/29/30/31 are handled under each 30/360 variant."""
    # Feb 28 (non-leap)
    inst1 = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2021, 2, 28), maturity_date=date(2024, 2, 28),
        frequency=2, day_count=dc_name,
    )
    pr1 = price(inst1, date(2022, 6, 15), 0.05)
    assert pr1.dirty > 0

    # Feb 29 (leap)
    inst2 = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 2, 29), maturity_date=date(2024, 2, 29),
        frequency=2, day_count=dc_name,
    )
    pr2 = price(inst2, date(2022, 6, 15), 0.05)
    assert pr2.dirty > 0


# ---------------------------------------------------------------- settlement on coupon date

def test_settlement_on_coupon_date():
    """Settlement on a coupon date: accrued = 0."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    # First coupon date is 2020-07-15
    coupon_date = date(2020, 7, 15)
    pr = price(inst, coupon_date, 0.05)
    assert abs(pr.accrued) < 1e-10, f"Accrued={pr.accrued} on coupon date, expected 0"


# ---------------------------------------------------------------- settlement on maturity

def test_settlement_on_maturity():
    """Settlement on maturity: w=0, dirty = coupon + face."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    maturity = inst.maturity_date
    pr = price(inst, maturity, 0.05)
    expected_dirty = inst.face + inst.face * inst.coupon_rate / inst.frequency
    assert abs(pr.dirty - expected_dirty) < 1e-8


# ---------------------------------------------------------------- negative yields

def test_negative_yield():
    """Negative yields are handled (as long as b > 0)."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    y = -0.02  # negative yield, but b = 1 + (-0.02)/2 = 0.99 > 0

    pr = price(inst, settle, y)
    assert pr.dirty > 0
    assert math.isfinite(pr.dirty)


def test_yield_too_negative():
    """Yield that makes b <= 0 raises PricingError."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    y = -3.0  # b = 1 + (-3)/2 = -0.5 < 0

    with pytest.raises(PricingError):
        price(inst, settle, y)


# ---------------------------------------------------------------- yield near zero

def test_yield_near_zero():
    """Yield very close to zero is handled."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    y = 1e-10  # very small positive yield

    pr = price(inst, settle, y)
    assert pr.dirty > 0
    assert math.isfinite(pr.dirty)


# ---------------------------------------------------------------- yields above 100%

def test_yield_above_100_percent():
    """Yields above 100% are handled."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    y = 1.5  # 150% yield

    pr = price(inst, settle, y)
    assert pr.dirty > 0
    assert math.isfinite(pr.dirty)


# ---------------------------------------------------------------- 100-year maturity

def test_100_year_maturity():
    """100-year maturity is handled (long-dated bond)."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2120, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    y = 0.05

    pr = price(inst, settle, y)
    assert pr.dirty > 0
    assert math.isfinite(pr.dirty)


# ---------------------------------------------------------------- 1-day stub

def test_one_day_stub():
    """1-day stub (issue 1 day before first coupon) is handled."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 14),  # 1 day before first coupon
        maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    pr = price(inst, settle, 0.05)
    assert pr.dirty > 0


# ---------------------------------------------------------------- maturity before settlement

def test_maturity_before_settlement():
    """Settlement after maturity raises PricingError."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2026, 1, 15)  # after maturity

    with pytest.raises(PricingError):
        price(inst, settle, 0.05)


# ---------------------------------------------------------------- zero coupon

def test_zero_coupon():
    """Zero-coupon bond is handled."""
    inst = Instrument(
        face=100.0, coupon_rate=0.0,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    pr = price(inst, settle, 0.05)
    assert pr.dirty > 0
    assert pr.accrued == 0.0  # no coupon to accrue


# ---------------------------------------------------------------- NaN/inf inputs

def test_nan_yield():
    """NaN yield raises PricingError."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)

    with pytest.raises(PricingError):
        price(inst, settle, float("nan"))


def test_inf_yield():
    """Inf yield raises PricingError."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)

    with pytest.raises(PricingError):
        price(inst, settle, float("inf"))


def test_nan_target_price():
    """NaN target price raises SolverError."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)

    with pytest.raises(SolverError):
        solve_yield(inst, settle, float("nan"))


# ---------------------------------------------------------------- solver failure

def test_solver_no_solution():
    """Solver returns explicit failure when no solution exists."""
    inst = Instrument(
        face=100.0, coupon_rate=0.05,
        issue_date=date(2020, 1, 15), maturity_date=date(2025, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2022, 6, 15)
    target = 1e-10  # impossibly low price

    yr = solve_yield(inst, settle, target)
    # Should either converge or fail explicitly
    if not yr.converged:
        assert yr.reason != ""
        assert yr.value is None


# ------------------------------------------------- solver overflow at the singular boundary (PHASE 6a)

def test_price_and_deriv_singular_boundary_is_inf_not_overflow():
    """Regression (PHASE 6a): as y -> -f the price diverges to +inf.

    ``b ** (-n)`` overflows for long bonds (default corpus bond-02234:
    f=2, n=45.3, b_lo=5e-10 -> ~10^421).  The bracket/Brent machinery is
    written to treat an infinite g(lo) as the positive bracket endpoint,
    so the overflow must surface as +inf, never as an exception.
    """
    flows = ((date(2044, 1, 1), 100.0, 45.3),)
    pv, dpv = _price_and_deriv(-2.0 + 1e-9, 2.0, flows)
    assert pv == float("inf")
    assert dpv == float("-inf")


def test_solve_yield_brent_fallback_survives_lo_overflow():
    """Public-API regression: an unreachable target makes Newton fail, and
    the brent fallback brackets from -f+eps where ``b ** (-n)`` overflows.
    Before the fix this raised OverflowError out of ``_bracket``; the solver
    must return an explicit result (converged, or failure with a reason),
    never raise.
    """
    inst = Instrument(
        face=100.0, coupon_rate=0.0984,
        issue_date=date(2015, 6, 15), maturity_date=date(2044, 6, 15),
        frequency=2, day_count="30E/360 ISDA",
    )
    settle = date(2015, 7, 15)  # near issue: ~58 flows remain, n_max ~ 57
    yr = solve_yield(inst, settle, 1e12)
    if yr.converged:
        assert yr.value is not None
        assert -inst.frequency < yr.value < 0.0
    else:
        assert yr.value is None
        assert yr.reason != ""