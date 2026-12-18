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

STEP 2c-B additions (dirty / accrued / yield parity), owner decisions final:
- Same oracle, same 10,000-bond corpus, same per-period-rate construction.
- Scope FIXED BY NAME: ONLY "30/360" and "30E/360".  QuantLib discounts with
  the actual year fraction of each period while our convention counts whole
  coupon periods; every other day count is out of scope for this step (owner:
  do not add them, do not test why).
- Scaling check (``test_scale_check``) prints our dirty next to QuantLib's for
  one face-1000 and one face-100 bond.  The printed output shows QuantLib
  quotes PER 100 OF FACE (QL dirty ~100.62 for both faces, our dirty ~1006.19
  / ~100.62 currency), so ours is normalized as ``price * 100 / face`` before
  comparing -- for dirty, clean and accrued alike (``_norm_ours``).
- Dirty & accrued: absolute tolerance 1e-8 after normalization, TWO-GROUP
  rule (owner decision, final; applies to BOTH day counts): settlement
  day != 31 compares dirty and clean@y* directly against QuantLib's
  bond.dirtyPrice / bond.cleanPrice; settlement day == 31 compares against a
  manual oracle -- QuantLib's future cash flows (bond.cashflows(); method
  names confirmed via dir(bond)) discounted as CF * (1 + y/f)**(-f * yf) with
  yf = the QuantLib counter's yearFraction(settlement, cf date), because QL's
  yield-based helpers use the UNADJUSTED D1=31 under BondBasis while its own
  counter -- and our engine -- adjust it (audit entries 26-27).  Accrued is
  compared directly in both groups.
- Yield: QuantLib's bondYield is NEVER called.  We price at the coupon-rate
  yield, solve our own yield y* on that dirty price, then compare the oracle
  clean price AT y* (direct or manual) with our clean price AT y* within
  1e-8 (the round-trip residual is <= the solver tolerance 1e-12 on price,
  so this is equivalent within tolerance to comparing against our clean at
  the original yield).  Explicit solver failures are counted, first 5 IDs
  printed -- not test failures.
- Max/mean absolute error printed per metric, per group and per day count,
  plus one QL-dirtyPrice-vs-manual-oracle example for a 30/360 day-31 bond
  (pytest -s).
"""
import random
import sys
from datetime import date, timedelta

import pytest

ql = pytest.importorskip("QuantLib", reason="QuantLib not installed")

sys.path.insert(0, "src")

from yubi_bond.daycount import get as get_daycount
from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.schedule import build_schedule, shift_months
from yubi_bond.solver import solve_yield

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

# STEP 2c-B (owner decisions, final): scope FIXED BY NAME -- only these two
# day counts; every other day count is out of scope for this step (do not add
# them, do not test why).  Dirty/accrued/clean tolerance after normalization.
IN_SCOPE_DAY_COUNTS = ["30/360", "30E/360"]
PRICE_TOL = 1e-8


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


def _build_ql_bond(inst: Instrument, periods=None):
    """QuantLib FixedRateBond from OUR schedule boundaries + per-period rates.

    Shared oracle construction (owner decision: reuse for STEP 2c-B).
    Unadjusted payment convention, redemption at par (QL reads redemption as
    a percentage of par: 100.0).  Coupons carry PER-PERIOD rates so QL
    amounts equal our flat face*rate/f (module docstring; audit entries
    22-25).  Callers needing a controlled evaluation date should construct
    the bond inside their settings window, as _ql_cashflows does.
    """
    if periods is None:
        periods = build_schedule(inst)
    boundaries = [periods[0].accrual_start] + [p.accrual_end for p in periods]
    ql_dates = [ql.Date(d.day, d.month, d.year) for d in boundaries]
    schedule = ql.Schedule(ql_dates)

    coupon_rates = _per_period_rates(inst, periods)  # per-period rates

    return ql.FixedRateBond(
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


def _norm_ours(x: float, face: float) -> float:
    """Normalize our currency-scale quote to QuantLib's per-100-of-face scale.

    Scaling-check evidence (printed by ``test_scale_check`` at runtime): QL
    dirty is ~100.62 for BOTH a face-1000 and a face-100 bond while our dirty
    is ~1006.19 / ~100.62 currency -- QuantLib quotes per 100 of face, so the
    owner decision normalizes ours as ``price * 100 / face``.  Applied to
    dirty, clean and accrued alike.
    """
    return x * 100.0 / face


def _ql_cashflows(inst: Instrument, settle: date) -> dict:
    """Plain-function QuantLib oracle: {accrual_end date: total amount}.

    Builds the FixedRateBond (see _build_ql_bond) inside an evaluation-date
    window set to `settle`; the original evaluation date is restored in a
    ``finally`` block.
    """
    periods = build_schedule(inst)
    settings = ql.Settings.instance()
    original_eval = settings.evaluationDate
    settings.evaluationDate = ql.Date(settle.day, settle.month, settle.year)
    try:
        bond = _build_ql_bond(inst, periods)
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


def test_scale_check():
    """STEP 2c-B scaling check (owner decision): print our dirty price next
    to QuantLib's dirty price for one face-1000 and one face-100 bond, and
    read the result.

    Print-only evidence: if QuantLib quotes per 100 of face, its dirty values
    are face-independent while our currency-scale dirty scales with face; the
    parity test then normalizes ours as ``price * 100 / face`` (see
    ``_norm_ours``).  Clean and accrued print alongside because the same
    normalization applies to them alike.
    """
    settle = date(2022, 8, 30)
    y = 0.05
    dc_name = "30/360"
    rows = []
    for face in (1000.0, 100.0):
        inst = Instrument(
            face=face,
            coupon_rate=y,
            issue_date=date(2020, 1, 15),
            maturity_date=date(2025, 1, 15),
            frequency=2,
            day_count=dc_name,
        )
        our = price(inst, settle, y)
        ql_dc = _ql_day_counter(dc_name, inst.maturity_date)
        ql_settle = ql.Date(settle.day, settle.month, settle.year)
        settings = ql.Settings.instance()
        original_eval = settings.evaluationDate
        settings.evaluationDate = ql_settle
        try:
            bond = _build_ql_bond(inst)
            ql_dirty = float(
                bond.dirtyPrice(y, ql_dc, ql.Compounded, inst.frequency, ql_settle)
            )
            ql_clean = float(
                bond.cleanPrice(y, ql_dc, ql.Compounded, inst.frequency, ql_settle)
            )
            ql_accrued = float(bond.accruedAmount(ql_settle))
        finally:
            settings.evaluationDate = original_eval
        rows.append((face, our, ql_dirty, ql_clean, ql_accrued))

    print("\n[scale check] settle=2022-08-30 yield=0.05 day_count=30/360")
    for face, our, ql_dirty, ql_clean, ql_accrued in rows:
        print(
            f"  face={face:>7}: our dirty={our.dirty!r}  QL dirty={ql_dirty!r}  "
            f"ratio(ours/QL)={our.dirty / ql_dirty!r}"
        )
        print(
            f"              our clean={our.clean!r}  QL clean={ql_clean!r} | "
            f"our accrued={our.accrued!r}  QL accrued={ql_accrued!r}"
        )
    d1000, d100 = rows[0][2], rows[1][2]
    per100 = abs(d1000 - d100) < 1e-9
    print(
        "  => QL dirty is "
        + (
            "FACE-INDEPENDENT (~per-100 quoting): normalize ours as price*100/face"
            if per100
            else "FACE-SCALED (currency quoting): compare directly"
        )
    )
    for face, our, ql_dirty, ql_clean, ql_accrued in rows:
        assert our.dirty > 0 and ql_dirty > 0 and ql_clean > 0 and ql_accrued >= 0


def test_dirty_accrued_yield_parity(corpus):
    """STEP 2c-B: dirty / accrued / yield parity at scale -- two-group rule.

    Scope FIXED BY NAME to "30/360" and "30E/360" (owner decision; other day
    counts out of scope -- do not add them, do not test why).  Same corpus,
    same oracle construction (per-period rates).  Tolerance unchanged:
    PRICE_TOL = 1e-8 after per-100 normalization (``_norm_ours``); our
    conventions (CONVENTIONS 1.2 / 3) stay exactly as they are.

    Two-group rule (owner decision, final; applied to BOTH day counts):

    - settlement day != 31: dirty and clean@y* are compared DIRECTLY against
      QuantLib's ``bond.dirtyPrice`` / ``bond.cleanPrice`` (dirty at our
      pricing yield y, clean at our solved y*).
    - settlement day == 31: compared against a MANUAL ORACLE -- QuantLib's
      own future cash flows (``bond.cashflows()``, ``cf.date()`` /
      ``cf.amount()``; method names confirmed via ``dir(bond)`` at probe
      time), each discounted as ``CF * (1 + y/f)**(-f * yf)`` with ``yf`` =
      QuantLib's day-counter ``yearFraction(settlement, cash-flow date)``.
      Why: QL's yield-based pricing helpers apply the UNADJUSTED D1=31 in
      the discount exponent under Thirty360(BondBasis), while QL's own
      counter -- and our engine per CONVENTIONS 1.2/3 -- adjust D1 31->30
      (audit entries 26-27); discounting QL cash flows with QL's counter
      reproduces our price to ~4e-14 on such bonds.  QL cash-flow amounts are
      currency-scale (probe: face-1000 bond -> first coupon ~25, redemption
      1000), so the oracle is normalized per-100 like everything else.
    - accrued: compared directly (``bond.accruedAmount``) in BOTH groups.
    - yield check (both groups): oracle clean price at our solved y* --
      direct (day != 31) or manual (day == 31: oracle dirty at y* minus QL
      accrued) -- vs our clean price at y*, within 1e-8.

    QuantLib's bondYield is NEVER called.  Explicit solver failures are
    counted and the first 5 IDs printed -- they are NOT test failures.
    """
    in_scope = [
        (i, inst, settle)
        for i, (inst, settle) in enumerate(corpus)
        if inst.day_count in IN_SCOPE_DAY_COUNTS
    ]
    metrics = ("dirty", "accrued", "clean@y*")
    groups = ("day!=31", "day==31")
    stats = {
        dc: {
            g: {m: {"max": 0.0, "sum": 0.0, "count": 0} for m in metrics}
            for g in groups
        }
        for dc in IN_SCOPE_DAY_COUNTS
    }
    sizes = {dc: {g: 0 for g in groups} for dc in IN_SCOPE_DAY_COUNTS}
    worst = {}  # (dc, group, metric) -> (err, bond_id, inst, settle, ours, ref)
    solver_failures: list = []
    example31 = None  # first 30/360 day-31 bond: (id, inst, settle, ql_direct, oracle_norm)

    for i, inst, settle in in_scope:
        dc = inst.day_count
        bond_id = f"bond-{i:05d}"
        group = "day==31" if settle.day == 31 else "day!=31"
        sizes[dc][group] += 1
        f = inst.frequency
        y = inst.coupon_rate  # price at the coupon-rate yield; no new draws
        our = price(inst, settle, y)
        # Our solver only -- QuantLib's bondYield is never called.
        res = solve_yield(inst, settle, target_price=our.dirty)

        ql_dc = _ql_day_counter(dc, inst.maturity_date)
        ql_settle = ql.Date(settle.day, settle.month, settle.year)
        settings = ql.Settings.instance()
        original_eval = settings.evaluationDate
        settings.evaluationDate = ql_settle
        ref_dirty = None        # per-100 reference for the dirty metric
        ref_clean_star = None   # per-100 reference for the clean@y* metric
        try:
            bond = _build_ql_bond(inst)
            ql_accrued = float(bond.accruedAmount(ql_settle))

            if group == "day!=31":
                # DIRECT: QuantLib's own yield-based pricing helpers.
                ref_dirty = float(
                    bond.dirtyPrice(y, ql_dc, ql.Compounded, f, ql_settle)
                )
                if res.converged:
                    ref_clean_star = float(
                        bond.cleanPrice(res.value, ql_dc, ql.Compounded, f, ql_settle)
                    )
            else:
                # MANUAL ORACLE from QuantLib's future cash flows.  Settle day
                # == 31 can never equal a coupon date (the grid keeps the issue
                # day <= 28), so strictly-after filtering has no boundary case.
                flows: dict = {}
                for cf in bond.cashflows():
                    d = cf.date()
                    if d <= ql_settle:
                        continue
                    key = date(d.year(), d.month(), d.dayOfMonth())
                    flows[key] = flows.get(key, 0.0) + float(cf.amount())

                def _oracle_pv(yy):
                    """Sum CF * (1 + yy/f)**(-f * yf) over QL future flows."""
                    total = 0.0
                    for d, amt in flows.items():
                        qd = ql.Date(d.day, d.month, d.year)
                        yf = ql_dc.yearFraction(ql_settle, qd)
                        total += amt * (1.0 + yy / f) ** (-f * yf)
                    return total

                oracle_dirty = _oracle_pv(y)
                ref_dirty = _norm_ours(oracle_dirty, inst.face)
                if res.converged:
                    # QL pricing methods quote per 100 of face (test_scale_check),
                    # so ql_accrued is already per-100; normalize the
                    # currency-scale oracle before subtracting.
                    ref_clean_star = (
                        _norm_ours(_oracle_pv(res.value), inst.face) - ql_accrued
                    )
                if dc == "30/360" and example31 is None:
                    example31 = (
                        bond_id,
                        inst,
                        settle,
                        float(bond.dirtyPrice(y, ql_dc, ql.Compounded, f, ql_settle)),
                        _norm_ours(oracle_dirty, inst.face),
                    )
        finally:
            settings.evaluationDate = original_eval

        pairs = [
            ("dirty", _norm_ours(our.dirty, inst.face), ref_dirty),
            ("accrued", _norm_ours(our.accrued, inst.face), ql_accrued),
        ]
        if res.converged:
            our_clean_star = _norm_ours(price(inst, settle, res.value).clean, inst.face)
            pairs.append(("clean@y*", our_clean_star, ref_clean_star))
        else:
            solver_failures.append(bond_id)

        for metric, ours_val, ref_val in pairs:
            err = abs(ours_val - ref_val)
            st = stats[dc][group][metric]
            st["sum"] += err
            st["count"] += 1
            if err > st["max"]:
                st["max"] = err
            key = (dc, group, metric)
            if key not in worst or err > worst[key][0]:
                worst[key] = (err, bond_id, inst, settle, ours_val, ref_val)

    print(
        f"\n[2c-B dirty/accrued/yield parity -- two-group rule] "
        f"scope={'+'.join(IN_SCOPE_DAY_COUNTS)} bonds={len(in_scope)} tol={PRICE_TOL:.0e}"
    )
    print("  normalization: ours * 100 / face (QL quotes per 100 -- see test_scale_check)")
    print("  day==31 group: manual oracle = QL future cash flows discounted "
          "CF * (1+y/f)**(-f*yf), yf via QL counter yearFraction")
    for dc in IN_SCOPE_DAY_COUNTS:
        print(
            f"  {dc}: group sizes day!=31={sizes[dc]['day!=31']} "
            f"day==31={sizes[dc]['day==31']}"
        )
        for g in groups:
            parts = []
            for m in metrics:
                st = stats[dc][g][m]
                mean = st["sum"] / st["count"] if st["count"] else 0.0
                parts.append(f"{m} max={st['max']:.3e} mean={mean:.3e}")
            print(f"    {g:<9} " + " | ".join(parts))

    first5 = solver_failures[:5]
    print(
        f"  solver failures: {len(solver_failures)} (not test failures); "
        f"first 5 IDs: {first5 if first5 else 'none'}"
    )
    if example31 is not None:
        bid, ex_inst, ex_settle, ql_direct, oracle_norm = example31
        print(
            f"  example (30/360, day-31 settle): {bid} {_describe(ex_inst, ex_settle)}\n"
            f"    QL dirtyPrice={ql_direct!r} vs manual oracle={oracle_norm!r} "
            f"(abs diff {abs(ql_direct - oracle_norm):.3e}) -- the D1=31 exponent "
            f"quirk of QL's pricing helpers (audit entries 26-27)"
        )

    exceeded = [
        (dc, g, m)
        for dc in IN_SCOPE_DAY_COUNTS
        for g in groups
        for m in metrics
        if stats[dc][g][m]["max"] > PRICE_TOL
    ]
    if exceeded:
        blocks = []
        for dc, g, m in exceeded:
            err, bond_id, inst, settle, ours_val, ref_val = worst[(dc, g, m)]
            blocks.append(
                f"  {dc} [{g}] {m}: max_abs_err={stats[dc][g][m]['max']:.3e} "
                f"> {PRICE_TOL:.0e}\n"
                f"    worst: {bond_id}, ours(normalized)={ours_val!r} ref={ref_val!r} "
                f"(abs err {err:.3e})\n"
                f"    exact bond inputs: {_describe(inst, settle)}"
            )
        raise AssertionError("parity exceeds tolerance:\n" + "\n".join(blocks))
