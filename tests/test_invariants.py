"""Invariant tests per docs/CONVENTIONS.md §6.

Each invariant has at least one automated test.  Tests are deterministic
(fixed seed via conftest.py) and never import QuantLib.
"""
from __future__ import annotations

import hashlib
import math
import threading
from datetime import date, timedelta

import pytest

from yubi_bond.model import Instrument
from yubi_bond.schedule import build_schedule
from yubi_bond.pricing import price, settle_flows
from yubi_bond.risk import risk
from yubi_bond.solver import solve_yield


# ---------------------------------------------------------------- helpers

def _ref_bond(coupon_rate: float = 0.05, freq: int = 2) -> Instrument:
    """Standard reference bond: 5-year, semi-annual, 30/360."""
    return Instrument(
        face=100.0,
        coupon_rate=coupon_rate,
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=freq,
        day_count="30/360",
    )


def _mid_period_settle(inst: Instrument) -> date:
    """A settlement date strictly inside the schedule (not on a coupon date)."""
    periods = build_schedule(inst)
    # Pick the middle period's midpoint
    mid = periods[len(periods) // 2]
    return mid.accrual_start + (mid.accrual_end - mid.accrual_start) // 2


# ---------------------------------------------------------------- invariant 1

def test_round_trip_price_yield():
    """Round trip: price(yield(price)) == price."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)
    y0 = 0.06

    pr = price(inst, settle, y0)
    yr = solve_yield(inst, settle, pr.dirty, y0=y0)

    assert yr.converged, f"Solver failed: {yr.reason}"
    assert yr.value is not None, f"Solver converged but value is None"
    assert abs(yr.value - y0) < 1e-10, f"Round-trip yield mismatch: {yr.value} vs {y0}"

    # Verify the price at the solved yield matches
    pr2 = price(inst, settle, yr.value)
    assert abs(pr2.dirty - pr.dirty) < 1e-10


# ---------------------------------------------------------------- invariant 2

def test_par_bond_at_face():
    """Par bond: price equals face when coupon = yield (on coupon dates)."""
    inst = _ref_bond(coupon_rate=0.05)
    # Settle on a coupon date (first period's end)
    periods = build_schedule(inst)
    coupon_date = periods[0].accrual_end  # first coupon date
    y = 0.05  # coupon = yield

    pr = price(inst, coupon_date, y)
    # On a coupon date, accrued = 0, so dirty = clean
    assert abs(pr.accrued) < 1e-10
    # Dirty should be close to face (not exact due to remaining periods' discounting)
    # Actually for a par bond, dirty = clean = face on a coupon date
    # Let me verify: sum of CF_i / b^n_i where b = 1 + y/f = 1.025
    # For a par bond, this should equal face
    assert abs(pr.dirty - inst.face) < 1e-8, f"Par bond dirty={pr.dirty}, expected {inst.face}"


# ---------------------------------------------------------------- invariant 3

def test_price_decreases_as_yield_rises():
    """Price strictly decreases as yield rises."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)

    yields = [0.03, 0.04, 0.05, 0.06, 0.07]
    prices = [price(inst, settle, y).dirty for y in yields]

    for i in range(len(prices) - 1):
        assert prices[i] > prices[i + 1], (
            f"Price not decreasing: P({yields[i]})={prices[i]} <= P({yields[i+1]})={prices[i+1]}"
        )


# ---------------------------------------------------------------- invariant 4

def test_convexity_non_negative():
    """Convexity >= 0 for option-free bullets."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)

    for y in [0.01, 0.05, 0.10]:
        rr = risk(inst, settle, y)
        assert rr.convexity >= 0.0, f"Convexity={rr.convexity} < 0 at yield={y}"


# ---------------------------------------------------------------- invariant 5

def test_zero_coupon_price():
    """Zero-coupon price = face * discount factor (only redemption flow has amount)."""
    inst = Instrument(
        face=100.0,
        coupon_rate=0.0,  # zero coupon
        issue_date=date(2020, 1, 15),
        maturity_date=date(2025, 1, 15),
        frequency=2,
        day_count="30/360",
    )
    settle = date(2022, 8, 30)
    y = 0.05

    pr = price(inst, settle, y)
    fl = settle_flows(inst, settle)

    # Zero-coupon: multiple flows, but only the last (redemption) has amount > 0
    # All coupon flows have amount = 0
    for _date, amount, _n in fl.flows[:-1]:
        assert amount == 0.0, f"Zero-coupon bond should have zero coupon flows, got {amount}"
    assert fl.flows[-1][1] == inst.face  # redemption

    # Dirty = PV of redemption only (all other flows are 0)
    _date, amount, n = fl.flows[-1]
    b = 1.0 + y / inst.frequency
    expected_dirty = amount * b ** (-n)
    assert abs(pr.dirty - expected_dirty) < 1e-10, (
        f"Zero-coupon dirty={pr.dirty}, expected={expected_dirty}"
    )


# ---------------------------------------------------------------- invariant 6

def test_sum_of_discounted_flows_equals_dirty():
    """Sum of discounted flows = dirty price."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)
    y = 0.05

    pr = price(inst, settle, y)
    b = 1.0 + y / inst.frequency

    computed_dirty = sum(amount * b ** (-n) for _d, amount, n in pr.flows)
    assert abs(computed_dirty - pr.dirty) < 1e-12, (
        f"Sum of flows={computed_dirty}, dirty={pr.dirty}"
    )


# ---------------------------------------------------------------- invariant 7

def test_accrued_in_range():
    """Accrued in [0, coupon] when the ex-coupon period is 0."""
    inst = _ref_bond(coupon_rate=0.05)
    periods = build_schedule(inst)
    coupon = inst.face * inst.coupon_rate / inst.frequency

    # Test settlement dates inside various periods
    for p in periods:
        if p.accrual_start == p.accrual_end:
            continue  # skip degenerate periods
        # Pick a date strictly inside the period (not on boundaries)
        mid = p.accrual_start + (p.accrual_end - p.accrual_start) // 2
        pr = price(inst, mid, 0.05)
        assert 0.0 <= pr.accrued <= coupon + 1e-10, (
            f"Accrued={pr.accrued} not in [0, {coupon}] for settle={mid}"
        )


# ---------------------------------------------------------------- invariant 8

def test_pull_to_par_at_maturity():
    """Pull-to-par at maturity: dirty = face + coupon at maturity."""
    inst = _ref_bond(coupon_rate=0.05)
    maturity = inst.maturity_date

    pr = price(inst, maturity, 0.05)
    # At maturity, w=0, the single remaining flow is (coupon + face)
    # dirty = coupon + face, accrued = coupon, clean = face
    assert abs(pr.dirty - (inst.face + inst.face * inst.coupon_rate / inst.frequency)) < 1e-8
    assert abs(pr.clean - inst.face) < 1e-8


# ---------------------------------------------------------------- invariant 9

def test_schedule_properties():
    """Schedule dates strictly increasing; principal sums to face."""
    inst = _ref_bond()
    periods = build_schedule(inst)

    # Dates strictly increasing
    for i in range(len(periods) - 1):
        assert periods[i].accrual_start < periods[i].accrual_end
        assert periods[i].accrual_end <= periods[i + 1].accrual_start

    # First period starts at issue, last ends at maturity
    assert periods[0].accrual_start == inst.issue_date
    assert periods[-1].accrual_end == inst.maturity_date

    # Principal sums to face (bullet: face at maturity, 0 elsewhere)
    total_principal = sum(p.principal for p in periods)
    assert abs(total_principal - inst.face) < 1e-10

    # Only the last period has principal
    for p in periods[:-1]:
        assert p.principal == 0.0
    assert periods[-1].principal == inst.face


# ---------------------------------------------------------------- invariant 10

def test_deterministic_output_hash():
    """Deterministic output hash across repeated runs."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)
    y = 0.05

    # Run twice, compute hash
    def compute_hash():
        pr = price(inst, settle, y)
        rr = risk(inst, settle, y)
        data = f"{pr.dirty:.15f}|{pr.clean:.15f}|{rr.macaulay:.15f}|{rr.convexity:.15f}"
        return hashlib.sha256(data.encode()).hexdigest()

    h1 = compute_hash()
    h2 = compute_hash()
    assert h1 == h2, f"Hash mismatch: {h1} vs {h2}"


def test_deterministic_output_hash_concurrent():
    """Deterministic output hash across concurrent runs."""
    inst = _ref_bond()
    settle = _mid_period_settle(inst)
    y = 0.05

    results = []
    lock = threading.Lock()

    def worker():
        pr = price(inst, settle, y)
        with lock:
            results.append(pr.dirty)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All results should be identical
    assert len(set(results)) == 1, f"Concurrent results differ: {results}"


# ---------------------------------------------------------------- invariant 11

def test_fast_path_matches_scalar():
    """Fast path == scalar reference (bit-identical)."""
    from yubi_bond.batch import verify_fast_path_matches_scalar

    instruments = [_ref_bond(coupon_rate=r) for r in [0.03, 0.05, 0.07]]
    settlements = [_mid_period_settle(inst) for inst in instruments]
    yields = [0.04, 0.05, 0.06]

    assert verify_fast_path_matches_scalar(instruments, settlements, yields), (
        "Fast path dirty prices differ from scalar reference"
    )


# ---------------------------------------------------------------- invariant 12
# (QuantLib parity >= 10,000 bonds is in test_pricing_parity.py)