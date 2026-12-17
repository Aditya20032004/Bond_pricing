"""STEP 2c-A (corrected): large-sample QuantLib cash-flow parity (invariant 12, flows only).

Owner decisions (final, 2026-12-17, corrected):
- 10,000 seeded bullets, ``pytest.importorskip("QuantLib")``, plain-function
  oracle helper, evaluation date restored in a ``finally`` block; the file is
  self-contained.
- Cash-flow parity for ALL SIX day counts at absolute tolerance 1e-12 with NO
  exclusions (CONVENTIONS §0.3).
- CORRECTS the earlier "annual rates" decision (AI_AUDIT_LOG.md, entries
  22-23): our coupons are flat ``face * rate / f`` per period, while
  QuantLib computes ``rate * face * yearFraction(period)``; the two agree only
  when every period's year fraction equals 1/f.  The coupons list therefore
  carries PER-PERIOD rates: ``rate_i = coupon_rate / (f * yf_i)``, where
  ``yf_i`` is OUR year fraction for period i from our own day-count module,
  computed with the same ctx ``build_schedule`` supplies (termination =
  maturity, frequency, ref_start/ref_end = the period's own accrual span).
  QuantLib's counter is never used to compute yf_i.  Then QL amount =
  ``rate_i * face * yf_i`` = ``coupon_rate * face / f`` = our flat coupon.
- 30E/360 ISDA uses the termination-aware constructor
  ``ql.Thirty360(ql.Thirty360.ISDA, ql.Date(maturity...))`` -- owner-verified
  finding (AI_AUDIT_LOG.md, 2026-12-17): it reproduces our 30E/360 ISDA
  values exactly; the plain ISDA counter has no termination exception.
- Max and mean absolute error are printed per day count and overall
  (run: ``pytest -s``).

This step asserts cash flows ONLY.  No yield, dirty or accrued parity here.

Corpus design (unchanged from the first attempt): bullets only (FixedRateBond
represents a single terminal redemption, not amortizing principal).  The issue
date sits on the coupon grid -- maturity = issue + n*step whole months with
issue day <= 28 -- so every accrual period is a whole coupon period: no
front/back stub, no month-end clamping, and the backward grid lands exactly on
the issue date.  Day counts cycle ``i % 6`` so each of the six gets ~1,667
bonds deterministically.  A settlement date strictly between issue and maturity
is drawn for the oracle's evaluation date.
"""
import random
import sys
from datetime import date, timedelta

import pytest

ql = pytest.importorskip("QuantLib", reason="QuantLib not installed")

sys.path.insert(0, "src")

from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.schedule import build_schedule, shift_months

N_BONDS = 10_000
SEED = 20261217
FLOW_TOL = 1e-12  # CONVENTIONS §0.3: QuantLib parity absolute error <= 1e-12

DAY_COUNTS = [
    "ACT/360",
    "ACT/365F",
    "30/360",
    "30E/360",
    "30E/360 ISDA",
    "ACT/ACT ISDA",
]


def _ql_day_counter(dc_name: str, maturity: date):
    """QuantLib counter for our day count.

    30E/360 ISDA is termination-aware (owner decision + verified finding):
    passing the bond maturity as the termination date makes QL keep D2 on
    the final period when it is the last day of February, reproducing our
    convention exactly.  The other mappings are the ones verified against
    the installed binding in tests/test_pricing_parity.py (audit entry 11).
    """
    if dc_name == "30E/360 ISDA":
        return ql.Thirty360(
            ql.Thirty360.ISDA,
            ql.Date(maturity.day, maturity.month, maturity.year),
        )
    mapping = {
        "ACT/360": ql.Actual360(),
        "ACT/365F": ql.Actual365Fixed(),
        "30/360": ql.Thirty360(ql.Thirty360.BondBasis),
        "30E/360": ql.Thirty360(ql.Thirty360.EurobondBasis),
        "ACT/ACT ISDA": ql.ActualActual(ql.ActualActual.ISDA),
    }
    if dc_name not in mapping:
        raise ValueError(f"No QuantLib mapping for {dc_name!r}")
    return mapping[dc_name]


def _per_period_rates(inst: Instrument, periods) -> list:
    """One rate per period: ``rate_i = coupon_rate / (f * yf_i)``.

    ``yf_i`` is OUR year fraction for period i, computed with our own
    day-count module using the same ctx ``build_schedule`` supplies
    (termination = maturity, frequency = f, ref_start/ref_end = the
    period's own accrual span).  QuantLib's counter is NEVER used here.
    With these rates QL's amount for period i is
    ``rate_i * face * yf_i = coupon_rate * face / f`` -- our flat coupon.
    """
    f = inst.frequency
    dc = get_daycount(inst.day_count)
    rates = []
    for p in periods:
        yf_i = dc.year_fraction(
            p.accrual_start,
            p.accrual_end,
            termination=inst.maturity_date,
            frequency=f,
            ref_start=p.accrual_start,
            ref_end=p.accrual_end,
        )
        rates.append(inst.coupon_rate / (f * yf_i))
    return rates


def _ql_cashflows(inst: Instrument, settle: date) -> dict:
    """Plain-function QuantLib oracle: {accrual_end date: total amount}.

    Builds a FixedRateBond from OUR schedule boundaries (Unadjusted payment
    convention, redemption at par) with PER-PERIOD rates in the coupons list
    (corrected owner decision; see module docstring).  The evaluation date is
    set to `settle` and restored in a ``finally`` block.
    """
    periods = build_schedule(inst)
    boundaries = [periods[0].accrual_start] + [p.accrual_end for p in periods]
    ql_dates = [ql.Date(d.day, d.month, d.year) for d in boundaries]
    schedule = ql.Schedule(ql_dates)

    coupon_rates = _per_period_rates(inst, periods)  # per-period rates

    settings = ql.Settings.instance()
    original_eval = settings.evaluationDate
    settings.evaluationDate = ql.Date(settle.day, settle.month, settle.year)
    try:
        bond = ql.FixedRateBond(
            settlementDays=0,
            faceAmount=inst.face,
            schedule=schedule,
            coupons=coupon_rates,
            paymentDayCounter=_ql_day_counter(inst.day_count, inst.maturity_date),
            paymentConvention=ql.Unadjusted,
            # QL redemption is a percentage of par (100.0 = redeem at par);
            # see the comment in tests/test_pricing_parity.py::_build_ql_bond.
            redemption=100.0,
            issueDate=ql.Date(
                inst.issue_date.day, inst.issue_date.month, inst.issue_date.year
            ),
        )
        flows: dict = {}
        for cf in bond.cashflows():
            d = cf.date()
            key = date(d.year(), d.month(), d.dayOfMonth())
            # Coupon and redemption can land on the same date; sum per date.
            flows[key] = flows.get(key, 0.0) + float(cf.amount())
        return flows
    finally:
        settings.evaluationDate = original_eval


def _make_bond(rng: random.Random, dc_name: str):
    """One bullet bond with the issue date on the coupon grid (day <= 28).

    Returns (instrument, settle).  Maturity is issue + n whole coupon steps,
    so every accrual period is a whole coupon period.
    """
    f = rng.choice([1, 2, 4, 12])
    step = 12 // f
    issue = date(rng.randint(2015, 2029), rng.randint(1, 12), rng.randint(1, 28))
    # n >= max(f, 2) keeps the term within [1, 30] years and >= 2 periods.
    n = rng.randint(max(f, 2), 30 * f)
    maturity = shift_months(issue, n * step, eom=False)
    face = rng.choice([100.0, 1000.0])
    coupon_rate = rng.uniform(0.0, 0.12)
    span = (maturity - issue).days
    settle = issue + timedelta(days=rng.randint(1, span - 1))
    inst = Instrument(
        face=face,
        coupon_rate=coupon_rate,
        issue_date=issue,
        maturity_date=maturity,
        frequency=f,
        day_count=dc_name,
    )
    return inst, settle


@pytest.fixture(scope="module")
def corpus():
    rng = random.Random(SEED)
    return [(_make_bond(rng, DAY_COUNTS[i % len(DAY_COUNTS)])) for i in range(N_BONDS)]


def _describe(inst: Instrument, settle: date) -> str:
    return (
        f"face={inst.face!r}, coupon_rate={inst.coupon_rate!r}, "
        f"frequency={inst.frequency}, day_count={inst.day_count!r}, "
        f"issue={inst.issue_date}, maturity={inst.maturity_date}, settle={settle}"
    )


def test_cashflow_parity_scale(corpus):
    """Cash-flow parity, all six day counts, 1e-12, no exclusions."""
    stats = {
        dc: {"max": 0.0, "sum": 0.0, "count": 0, "bonds": 0} for dc in DAY_COUNTS
    }
    total_max = 0.0
    total_sum = 0.0
    total_count = 0
    worst = None  # (err, bond_id, inst, settle, flow_date, our_amt, ql_amt)

    for i, (inst, settle) in enumerate(corpus):
        dc = inst.day_count
        bond_id = f"bond-{i:05d}"
        ql_flows = _ql_cashflows(inst, settle)
        periods = build_schedule(inst)
        stats[dc]["bonds"] += 1
        for p in periods:
            if p.accrual_end not in ql_flows:
                raise AssertionError(
                    f"{bond_id}: no QuantLib cash flow on accrual end "
                    f"{p.accrual_end}. Exact bond inputs: {_describe(inst, settle)}"
                )
            our_amt = p.coupon_amount + p.principal
            ql_amt = ql_flows[p.accrual_end]
            err = abs(our_amt - ql_amt)
            st = stats[dc]
            st["sum"] += err
            st["count"] += 1
            if err > st["max"]:
                st["max"] = err
            total_sum += err
            total_count += 1
            if err > total_max:
                total_max = err
                worst = (err, bond_id, inst, settle, p.accrual_end, our_amt, ql_amt)

    mean_err = total_sum / total_count if total_count else 0.0
    print(
        f"\n[cash-flow parity] bonds={len(corpus)} seed={SEED} "
        f"tol={FLOW_TOL:.0e} flows={total_count}"
    )
    for dc in DAY_COUNTS:
        st = stats[dc]
        dc_mean = st["sum"] / st["count"] if st["count"] else 0.0
        print(
            f"  {dc:<14} bonds={st['bonds']:>5} flows={st['count']:>6} "
            f"max_abs_err={st['max']:.3e} mean_abs_err={dc_mean:.3e}"
        )
    print(
        f"  OVERALL        max_abs_err={total_max:.3e} mean_abs_err={mean_err:.3e}"
    )

    if total_max > FLOW_TOL:
        err, bond_id, inst, settle, flow_date, our_amt, ql_amt = worst
        table = "\n".join(
            f"    {dc:<14} max_abs_err={stats[dc]['max']:.3e}" for dc in DAY_COUNTS
        )
        raise AssertionError(
            f"cash-flow parity exceeds {FLOW_TOL:.0e}: max_abs_err={total_max:.3e}\n"
            f"worst case: {bond_id}, flow date {flow_date}: "
            f"ours={our_amt!r} QL={ql_amt!r} (abs err {err:.3e})\n"
            f"exact bond inputs: {_describe(inst, settle)}\n"
            f"per-day-count max errors:\n{table}"
        )