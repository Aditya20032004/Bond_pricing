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

PHASE 2b amendment (owner decisions, final):
- principal_fractions must be empty for bullet and equal
- fraction count must equal the number of schedule periods
- ex-coupon inside the window excludes coupon AND principal on that date
- batch == scalar on a generated mixed corpus with amortizing_share=0.3
- default corpus hash unchanged vs AI_AUDIT_LOG.md entry 19
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from yubi_bond.corpus import generate
from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.schedule import build_schedule
from yubi_bond.pricing import price
from yubi_bond.batch import batch_price, verify_fast_path_matches_scalar

REPO_ROOT = Path(__file__).resolve().parents[1]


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


# --------------------------------------------------------------------------- #
# PHASE 2b amendment additions (owner decisions pinned; see AI_AUDIT_LOG.md)
# --------------------------------------------------------------------------- #

TOL = 1e-12  # float64 value comparison (repo convention, matches parity tests)


def test_bullet_and_equal_reject_nonempty_fractions():
    """Pinned decision: principal_fractions must be empty for bullet/equal."""
    with pytest.raises(ValueError):
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="bullet",
            principal_fractions=(1.0,),
        )
    with pytest.raises(ValueError):
        Instrument(
            face=100.0,
            coupon_rate=0.05,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2023, 1, 1),
            frequency=1,
            amortization="equal",
            principal_fractions=(0.5, 0.5),
        )


def test_custom_fraction_count_mismatch_raises_in_schedule_builder():
    """Fraction count must equal the number of schedule periods.

    The check lives in the schedule builder (model validation only checks
    sum >= 0 and sum == 1.0), so (0.5, 0.5) passes the model and must raise
    ValueError from build_schedule on a 3-period instrument.
    """
    inst = Instrument(
        face=100.0,
        coupon_rate=0.05,
        issue_date=date(2020, 1, 1),
        maturity_date=date(2023, 1, 1),
        frequency=1,
        amortization="custom",
        principal_fractions=(0.5, 0.5),  # sums to 1.0; wrong COUNT for 3 periods
    )
    with pytest.raises(ValueError):
        build_schedule(inst)


def _amort_ex_expected(inst, settle, ex_coupon_days, yield_):
    """Independent CONVENTIONS §3 recomputation from schedule + day-count only.

    Helper copied from tests/test_ex_coupon.py (never calls settle_flows/
    price), with the amortizing extension of the pinned rule: when in_ex,
    the flow paid at `next` — coupon_i AND principal_i — is excluded, and
    accrued is -(coupon_i * D(settle, next) / D(prev, next)).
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
    return {"i": i, "in_ex": in_ex, "accrued": accrued, "dirty": dirty,
            "excluded_flow": periods[i].coupon_amount + periods[i].principal}


def test_ex_coupon_amortizing_excludes_coupon_and_principal():
    """Settlement inside the ex window excludes BOTH coupon_i and principal_i.

    Owner decision (final): with ex-coupon active and settlement inside the
    ex window, the next coupon AND the principal paid on that date are both
    excluded.  An engine excluding only the coupon would be off by the PV of
    principal_i (measured ~166.55 on this face-1000 fixture) — far outside
    TOL — so this test pins the full-flow exclusion.
    """
    inst = Instrument(
        face=1000.0,
        coupon_rate=0.06,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2027, 1, 15),
        frequency=2,
        day_count="30/360",
        amortization="equal",
    )
    periods = build_schedule(inst)
    i = len(periods) - 2                    # non-final period -> genuine coupon date
    next_ = periods[i].accrual_end
    ex_days = 10
    settle_in = next_ - timedelta(days=ex_days // 2)   # strictly inside [next-ex, next)
    assert periods[i].accrual_start <= settle_in < next_

    exp = _amort_ex_expected(inst, settle_in, ex_days, 0.05)
    assert exp["in_ex"] is True             # fixture really exercises the window

    pr = price(inst, settle_in, 0.05, ex_coupon_days=ex_days)
    assert math.isclose(pr.dirty, exp["dirty"], rel_tol=TOL)
    assert math.isclose(pr.accrued, exp["accrued"], rel_tol=TOL)
    assert pr.accrued < 0.0                 # ex-coupon accrued is negative by the rule


def test_batch_equals_scalar_mixed_corpus_share_03():
    """Batch == scalar on a generated mixed corpus (amortizing_share=0.3).

    Amortizing bonds route through the scalar path (Phase 2b decision), so
    their dirty prices are bit-identical to scalar.  Bullet bonds use the
    NumPy fast path, which can differ from the scalar sum in the last bits
    on long-flow corpus draws (measured <= 2.9e-14 on this seed), so the
    all-bond comparison uses the repo's 1e-12 value tolerance.
    """
    bonds = generate(40, seed=20261219, amortizing_share=0.3)
    equal_count = sum(1 for b in bonds if b["amortization"] == "equal")
    assert 0 < equal_count < len(bonds)     # genuinely mixed
    insts = [
        Instrument(
            face=float(b["face"]),
            coupon_rate=float(b["coupon_rate"]),
            issue_date=date.fromisoformat(b["issue_date"]),
            maturity_date=date.fromisoformat(b["maturity_date"]),
            frequency=int(b["frequency"]),
            day_count=b["day_count"],
            amortization=b["amortization"],
        )
        for b in bonds
    ]
    settlements = [date.fromisoformat(b["settlement_date"]) for b in bonds]
    yields = [b["yield"] for b in bonds]

    batch_results = batch_price(insts, settlements, yields)
    scalar_results = [
        price(inst, settle, y) for inst, settle, y in zip(insts, settlements, yields)
    ]

    for b, br, sr in zip(bonds, batch_results, scalar_results):
        assert math.isclose(br.dirty, sr.dirty, rel_tol=TOL)
        assert br.accrued == sr.accrued     # batch computes accrued scalar-side
        if b["amortization"] == "equal":
            assert br.dirty == sr.dirty     # scalar routing -> bit-identical


def test_default_corpus_hash_unchanged():
    """Default corpus keeps the hashes recorded in AI_AUDIT_LOG.md entry 19.

    Owner decision (final): amortizing_share defaults to 0.0 and the
    per-bond draw is skipped at 0.0, so the default corpus stays the
    pre-Phase-2b bullet corpus.  The two values below are verbatim from
    entry 19; entry 20 recorded different values for the old 0.2 default,
    which this amendment supersedes.  `make run` must also exit 0 (all five
    self-checks pass on the default corpus).
    """
    proc = subprocess.run(
        ["make", "run"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, (
        f"make run failed (exit {proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
    )
    report_sha = hashlib.sha256(
        (REPO_ROOT / "out" / "report.html").read_bytes()
    ).hexdigest()
    assert report_sha == "d7a0084bc6dca355d10ed7173c5731a73c6184055395d875bcf4e0cb0fd4bdb4"
    timing = json.loads((REPO_ROOT / "out" / "timing.json").read_text())
    assert timing["batch_sha256"] == "c681d1299ddba4c528a0aed20c5fe936c9132b152db317188df46d8b66e71a2b"