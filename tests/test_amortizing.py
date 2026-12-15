"""Tests for amortizing bond support (Phase 2b).

Covers:
- Principal sums to face exactly for equal and custom schemes
- 3-period face-100 case where last period absorbs residue
- Notional ends at 0
- Price equals sum of discounted flows computed independently
- Custom with all principal in last period equals bullet price exactly
- On coupon date with yield == coupon, dirty price equals remaining notional
- Yield round trip
- Price strictly decreasing in yield
- Accrued within [0, coupon_i]
- Batch result equals scalar result for mixed corpus
- Invalid custom fractions raise ValueError
"""
from __future__ import annotations

import math
from datetime import date

import pytest

from yubi_bond.model import Instrument
from yubi_bond.schedule import build_schedule
from yubi_bond.pricing import price
from yubi_bond.batch import batch_price, verify_fast_path_matches_scalar


def test_equal_scheme_principal_sums_to_face():
    """Equal amortization: each period repays face/n, last absorbs residue."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),  # 3 years, frequency 1 -> 3 periods
        frequency=1,
        amortization="equal",
    )
    periods = build_schedule(inst)
    principal_sum = sum(p.principal for p in periods)
    assert math.isclose(principal_sum, inst.face, rel_tol=1e-12)
    # Notional ends at 0
    assert math.isclose(periods[-1].remaining_notional, 0.0, rel_tol=1e-12)


def test_custom_scheme_principal_sums_to_face():
    """Custom amortization with explicit principal_fractions."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.06,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="custom",
        principal_fractions=(0.3, 0.3, 0.4),
    )
    periods = build_schedule(inst)
    principal_sum = sum(p.principal for p in periods)
    assert math.isclose(principal_sum, inst.face, rel_tol=1e-12)
    assert math.isclose(periods[-1].remaining_notional, 0.0, rel_tol=1e-12)


def test_three_period_face_100_last_absorbs_residue():
    """3-period equal scheme on face 100: 100/3 each, last takes residue."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.04,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    periods = build_schedule(inst)
    assert len(periods) == 3
    # First two periods: 100/3 each
    expected_first_two = 100.0 / 3.0
    assert math.isclose(periods[0].principal, expected_first_two, rel_tol=1e-12)
    assert math.isclose(periods[1].principal, expected_first_two, rel_tol=1e-12)
    # Last period absorbs residue: 100 - 2*(100/3)
    expected_last = 100.0 - 2.0 * (100.0 / 3.0)
    assert math.isclose(periods[2].principal, expected_last, rel_tol=1e-12)
    # Sum is exactly face (within 1e-12)
    assert math.isclose(sum(p.principal for p in periods), 100.0, rel_tol=1e-12)


def test_price_equals_sum_of_discounted_flows():
    """Price equals sum of discounted flows computed independently in test."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    settle = date(2020, 7, 1)  # Mid-year, before first coupon
    yield_ = 0.06
    result = price(inst, settle, yield_)
    
    # Compute independently: flows are coupon_i + principal_i for future periods
    periods = build_schedule(inst)
    # Find first period after settle
    first_idx = None
    for i, p in enumerate(periods):
        if p.accrual_start <= settle < p.accrual_end:
            first_idx = i
            break
    if first_idx is None:
        # settle on coupon date or at end
        for i, p in enumerate(periods):
            if p.accrual_end == settle:
                first_idx = i + 1
                break
    
    # Compute w = D(settle, next) / D(prev, next)
    from yubi_bond.daycount import get as get_daycount
    dc = get_daycount(inst.day_count)
    prev = periods[first_idx].accrual_start
    next_ = periods[first_idx].accrual_end
    w = dc.year_fraction(settle, next_, frequency=inst.frequency, termination=inst.maturity_date, ref_start=prev, ref_end=next_) / \
        dc.year_fraction(prev, next_, frequency=inst.frequency, termination=inst.maturity_date, ref_start=prev, ref_end=next_)
    
    b = 1.0 + yield_ / inst.frequency
    manual_dirty = 0.0
    for j in range(first_idx, len(periods)):
        flow = periods[j].coupon_amount + periods[j].principal
        n = w + (j - first_idx)
        manual_dirty += flow * b ** (-n)
    
    assert math.isclose(result.dirty, manual_dirty, rel_tol=1e-12)


def test_custom_all_principal_last_equals_bullet():
    """Custom with all principal in last period equals bullet price exactly."""
    bullet = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        # amortization defaults to "bullet"
    )
    custom = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="custom",
        principal_fractions=(0.0, 0.0, 1.0),
    )
    settle = date(2020, 7, 1)
    yield_ = 0.06
    
    bullet_result = price(bullet, settle, yield_)
    custom_result = price(custom, settle, yield_)
    
    # Should be bit-identical (exact equality)
    assert bullet_result.dirty == custom_result.dirty


def test_coupon_date_yield_equals_coupon_dirty_equals_notional():
    """On a coupon date with yield == coupon, dirty price equals remaining notional."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    # Settle on the first coupon date (2021-01-01), yield == coupon rate.
    settle = date(2021, 1, 1)
    yield_ = 0.05

    result = price(inst, settle, yield_)
    periods = build_schedule(inst)

    # On a coupon date accrued is zero.
    assert math.isclose(result.accrued, 0.0, abs_tol=1e-12)

    # Key property: at a coupon date with yield == coupon, the dirty price
    # equals the remaining notional after that date (face minus principal
    # repaid up to and including the coupon just paid).
    remaining_notional_after = periods[0].remaining_notional
    assert math.isclose(result.dirty, remaining_notional_after, rel_tol=1e-12)


def test_yield_round_trip():
    """Round trip: price(yield(price)) == price."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    settle = date(2020, 7, 1)
    yield_ = 0.06
    
    result = price(inst, settle, yield_)

    # Solve for yield from dirty price
    from yubi_bond.solver import solve_yield
    solved = solve_yield(inst, settle, result.dirty)
    assert solved.converged, f"Solver failed: {solved.reason}"
    assert solved.value is not None

    # Re-price with solved yield
    reparsed_result = price(inst, settle, solved.value)

    # Should round-trip within tolerance
    assert math.isclose(reparsed_result.dirty, result.dirty, rel_tol=1e-10)


def test_price_strictly_decreasing_in_yield():
    """Price strictly decreases as yield rises."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    settle = date(2020, 7, 1)
    
    prices = []
    for yield_ in [0.04, 0.05, 0.06, 0.07, 0.08]:
        result = price(inst, settle, yield_)
        prices.append(result.dirty)
    
    # Check strictly decreasing
    for i in range(len(prices) - 1):
        assert prices[i] > prices[i + 1]


def test_accrued_within_coupon():
    """Accrued interest is within [0, coupon_i] for the current period."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="equal",
    )
    settle = date(2020, 7, 1)  # Mid-period
    
    result = price(inst, settle, 0.06)
    
    # Accrued should be within [0, coupon]
    # The coupon for the current period is based on notional at start
    periods = build_schedule(inst)
    # Find current period
    current_period = None
    for p in periods:
        if p.accrual_start <= settle < p.accrual_end:
            current_period = p
            break
    
    assert current_period is not None
    coupon_amount = current_period.coupon_amount
    
    assert 0.0 <= result.accrued <= coupon_amount


def test_batch_equals_scalar_mixed_corpus():
    """Batch result equals scalar result for a mixed corpus (bullet + amortizing)."""
    instruments = [
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            # bullet (default)
        ),
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="equal",
        ),
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="custom",
            principal_fractions=(0.5, 0.25, 0.25),  # 3 periods -> 3 fractions
        ),
    ]
    settlements = [date(2020, 7, 1)] * 3
    yields = [0.06, 0.06, 0.06]
    
    # Batch should fall back to scalar for amortizing bonds
    # Verify fast path matches scalar
    assert verify_fast_path_matches_scalar(instruments, settlements, yields)
    
    # Also verify batch_price gives same results
    batch_results = batch_price(instruments, settlements, yields)
    scalar_results = [price(inst, settle, y) for inst, settle, y in zip(instruments, settlements, yields)]
    
    for batch_res, scalar_res in zip(batch_results, scalar_results):
        assert batch_res.dirty == scalar_res.dirty


def test_invalid_custom_fractions_raise_value_error():
    """Invalid custom principal_fractions raise ValueError."""
    # Sum not within 1e-12 of 1.0
    with pytest.raises(ValueError):
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="custom",
            principal_fractions=(0.3, 0.3, 0.3),  # Sum = 0.9, not 1.0
        )
    
    # Negative fraction
    with pytest.raises(ValueError):
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="custom",
            principal_fractions=(-0.1, 0.5, 0.6),
        )
    
    # Custom without principal_fractions
    with pytest.raises(ValueError):
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="custom",
            # principal_fractions not provided
        )