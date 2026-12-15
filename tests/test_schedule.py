"""Schedule tests per docs/CONVENTIONS.md section 2.

Expected date lists are literals produced by running a throwaway reference of the
section-2 rules (never hand-counted). The QuantLib Schedule parity test compares
our period boundary dates against QuantLib's Schedule dates for the configurations
that map directly (backward grid without first_coupon_date, forward grid with it).
"""
from __future__ import annotations

from datetime import date

import pytest

from yubi_bond import schedule
from yubi_bond.calendars import get_calendar
from yubi_bond.model import Instrument

D = date


def bond(**kw) -> Instrument:
    base = dict(face=100.0, coupon_rate=0.05, issue_date=D(2020, 1, 15),
                maturity_date=D(2025, 1, 15), frequency=2)
    base.update(kw)
    return Instrument(**base)


def span(periods):
    """Accrual boundary dates: [p0.start, p0.end, p1.end, ..., pn.end]."""
    return [periods[0].accrual_start] + [p.accrual_end for p in periods]


# ---------------------------------------------------------------- shift_months

def test_shift_months_eom_rule():
    sm = schedule.shift_months
    # user-confirmed cases: month-end anchor -> month-ends when EOM on
    assert sm(D(2021, 2, 28), 6, False) == D(2021, 8, 28)
    assert sm(D(2021, 2, 28), 6, True) == D(2021, 8, 31)
    assert sm(D(2021, 4, 30), 3, False) == D(2021, 7, 30)
    assert sm(D(2021, 4, 30), 3, True) == D(2021, 7, 31)
    # EOM on but anchor is NOT a month-end: no effect (day preserved, clamped)
    assert sm(D(2021, 1, 30), 2, True) == D(2021, 3, 30)
    # month-end anchor into a longer/shorter month
    assert sm(D(2021, 1, 31), 2, True) == D(2021, 3, 31)
    # leap February: the 28th is not a month-end in a leap year
    assert sm(D(2020, 2, 28), 1, True) == D(2020, 3, 28)
    assert sm(D(2020, 2, 29), 1, True) == D(2020, 3, 31)
    assert sm(D(2020, 2, 29), 1, False) == D(2020, 3, 29)
    # plain clamping when EOM off
    assert sm(D(2021, 3, 31), 9, False) == D(2021, 12, 31)
    assert sm(D(2021, 1, 31), 1, False) == D(2021, 2, 28)


# ------------------------------------------------- grid / stub boundary cases

def test_backward_issue_on_grid():
    p = schedule.build_schedule(bond())
    assert span(p) == [D(2020, 1, 15), D(2020, 7, 15), D(2021, 1, 15),
                       D(2021, 7, 15), D(2022, 1, 15), D(2022, 7, 15),
                       D(2023, 1, 15), D(2023, 7, 15), D(2024, 1, 15),
                       D(2024, 7, 15), D(2025, 1, 15)]


def test_short_front_issue_off_grid():
    p = schedule.build_schedule(bond(issue_date=D(2020, 1, 16)))
    assert span(p) == [D(2020, 1, 16), D(2020, 7, 15), D(2021, 1, 15),
                       D(2021, 7, 15), D(2022, 1, 15), D(2022, 7, 15),
                       D(2023, 1, 15), D(2023, 7, 15), D(2024, 1, 15),
                       D(2024, 7, 15), D(2025, 1, 15)]


def test_long_front_skips_first_grid_date():
    p = schedule.build_schedule(bond(issue_date=D(2020, 1, 16), stub_front="long"))
    assert span(p) == [D(2020, 1, 16), D(2021, 1, 15), D(2021, 7, 15),
                       D(2022, 1, 15), D(2022, 7, 15), D(2023, 1, 15),
                       D(2023, 7, 15), D(2024, 1, 15), D(2024, 7, 15),
                       D(2025, 1, 15)]


def test_long_front_noop_when_issue_on_grid():
    p = schedule.build_schedule(bond(stub_front="long"))
    assert span(p) == [D(2020, 1, 15), D(2020, 7, 15), D(2021, 1, 15),
                       D(2021, 7, 15), D(2022, 1, 15), D(2022, 7, 15),
                       D(2023, 1, 15), D(2023, 7, 15), D(2024, 1, 15),
                       D(2024, 7, 15), D(2025, 1, 15)]


def test_first_coupon_date_short_back():
    p = schedule.build_schedule(bond(first_coupon_date=D(2020, 3, 10)))
    assert span(p) == [D(2020, 1, 15), D(2020, 3, 10), D(2020, 9, 10),
                       D(2021, 3, 10), D(2021, 9, 10), D(2022, 3, 10),
                       D(2022, 9, 10), D(2023, 3, 10), D(2023, 9, 10),
                       D(2024, 3, 10), D(2024, 9, 10), D(2025, 1, 15)]


def test_first_coupon_date_long_back():
    p = schedule.build_schedule(bond(first_coupon_date=D(2020, 3, 10),
                                     stub_back="long"))
    assert span(p) == [D(2020, 1, 15), D(2020, 3, 10), D(2020, 9, 10),
                       D(2021, 3, 10), D(2021, 9, 10), D(2022, 3, 10),
                       D(2022, 9, 10), D(2023, 3, 10), D(2023, 9, 10),
                       D(2024, 3, 10), D(2025, 1, 15)]


def test_first_coupon_date_lands_on_maturity():
    p = schedule.build_schedule(bond(first_coupon_date=D(2020, 1, 15)))
    assert span(p) == [D(2020, 1, 15), D(2020, 7, 15), D(2021, 1, 15),
                       D(2021, 7, 15), D(2022, 1, 15), D(2022, 7, 15),
                       D(2023, 1, 15), D(2023, 7, 15), D(2024, 1, 15),
                       D(2024, 7, 15), D(2025, 1, 15)]


def test_eom_on_month_end_anchor():
    p = schedule.build_schedule(bond(issue_date=D(2021, 2, 28),
                                     maturity_date=D(2023, 2, 28),
                                     frequency=4, eom=True))
    assert span(p) == [D(2021, 2, 28), D(2021, 5, 31), D(2021, 8, 31),
                       D(2021, 11, 30), D(2022, 2, 28), D(2022, 5, 31),
                       D(2022, 8, 31), D(2022, 11, 30), D(2023, 2, 28)]


def test_eom_off_month_end_anchor():
    p = schedule.build_schedule(bond(issue_date=D(2021, 2, 28),
                                     maturity_date=D(2023, 2, 28),
                                     frequency=4))
    assert span(p) == [D(2021, 2, 28), D(2021, 5, 28), D(2021, 8, 28),
                       D(2021, 11, 28), D(2022, 2, 28), D(2022, 5, 28),
                       D(2022, 8, 28), D(2022, 11, 28), D(2023, 2, 28)]


def test_eom_on_non_month_end_anchor_no_effect():
    p = schedule.build_schedule(bond(issue_date=D(2021, 1, 30),
                                     maturity_date=D(2024, 1, 30),
                                     frequency=2, eom=True))
    assert span(p) == [D(2021, 1, 30), D(2021, 7, 30), D(2022, 1, 30),
                       D(2022, 7, 30), D(2023, 1, 30), D(2023, 7, 30),
                       D(2024, 1, 30)]


def test_fcd_eom_on_month_end_anchor():
    p = schedule.build_schedule(bond(maturity_date=D(2021, 10, 31),
                                     frequency=4, eom=True,
                                     first_coupon_date=D(2020, 2, 29)))
    assert span(p) == [D(2020, 1, 15), D(2020, 2, 29), D(2020, 5, 31),
                       D(2020, 8, 31), D(2020, 11, 30), D(2021, 2, 28),
                       D(2021, 5, 31), D(2021, 8, 31), D(2021, 10, 31)]


def test_fcd_equals_issue():
    p = schedule.build_schedule(bond(issue_date=D(2020, 4, 30),
                                     maturity_date=D(2028, 4, 30),
                                     first_coupon_date=D(2020, 4, 30)))
    assert span(p) == [D(2020, 4, 30), D(2020, 10, 30), D(2021, 4, 30),
                       D(2021, 10, 30), D(2022, 4, 30), D(2022, 10, 30),
                       D(2023, 4, 30), D(2023, 10, 30), D(2024, 4, 30),
                       D(2024, 10, 30), D(2025, 4, 30), D(2025, 10, 30),
                       D(2026, 4, 30), D(2026, 10, 30), D(2027, 4, 30),
                       D(2027, 10, 30), D(2028, 4, 30)]


def test_leap_day_issue_quarterly():
    p = schedule.build_schedule(bond(issue_date=D(2016, 2, 29),
                                     maturity_date=D(2024, 2, 29),
                                     frequency=4))
    assert span(p) == [D(2016, 2, 29), D(2016, 5, 29), D(2016, 8, 29),
                       D(2016, 11, 29), D(2017, 2, 28), D(2017, 5, 29),
                       D(2017, 8, 29), D(2017, 11, 29), D(2018, 2, 28),
                       D(2018, 5, 29), D(2018, 8, 29), D(2018, 11, 29),
                       D(2019, 2, 28), D(2019, 5, 29), D(2019, 8, 29),
                       D(2019, 11, 29), D(2020, 2, 29), D(2020, 5, 29),
                       D(2020, 8, 29), D(2020, 11, 29), D(2021, 2, 28),
                       D(2021, 5, 29), D(2021, 8, 29), D(2021, 11, 29),
                       D(2022, 2, 28), D(2022, 5, 29), D(2022, 8, 29),
                       D(2022, 11, 29), D(2023, 2, 28), D(2023, 5, 29),
                       D(2023, 8, 29), D(2023, 11, 29), D(2024, 2, 29)]


def test_leap_day_issue_monthly_eom_on():
    p = schedule.build_schedule(bond(issue_date=D(2016, 2, 29),
                                     maturity_date=D(2017, 2, 28),
                                     frequency=12, eom=True))
    assert span(p) == [D(2016, 2, 29), D(2016, 3, 31), D(2016, 4, 30),
                       D(2016, 5, 31), D(2016, 6, 30), D(2016, 7, 31),
                       D(2016, 8, 31), D(2016, 9, 30), D(2016, 10, 31),
                       D(2016, 11, 30), D(2016, 12, 31), D(2017, 1, 31),
                       D(2017, 2, 28)]


def test_leap_day_issue_monthly_eom_off():
    p = schedule.build_schedule(bond(issue_date=D(2016, 2, 29),
                                     maturity_date=D(2017, 2, 28),
                                     frequency=12))
    assert span(p) == [D(2016, 2, 29), D(2016, 3, 28), D(2016, 4, 28),
                       D(2016, 5, 28), D(2016, 6, 28), D(2016, 7, 28),
                       D(2016, 8, 28), D(2016, 9, 28), D(2016, 10, 28),
                       D(2016, 11, 28), D(2016, 12, 28), D(2017, 1, 28),
                       D(2017, 2, 28)]


def test_annual_day_31_anchor():
    p = schedule.build_schedule(bond(issue_date=D(2020, 1, 31),
                                     maturity_date=D(2024, 1, 31),
                                     frequency=1))
    assert span(p) == [D(2020, 1, 31), D(2021, 1, 31), D(2022, 1, 31),
                       D(2023, 1, 31), D(2024, 1, 31)]


def test_fcd_long_back_single_coupon():
    p = schedule.build_schedule(bond(maturity_date=D(2021, 6, 10),
                                     first_coupon_date=D(2020, 12, 10),
                                     stub_back="long"))
    assert span(p) == [D(2020, 1, 15), D(2020, 12, 10), D(2021, 6, 10)]


def test_fcd_long_back_degenerate_single_period():
    # the only grid date is dropped by long back -> one period issue->maturity
    p = schedule.build_schedule(bond(maturity_date=D(2020, 6, 10),
                                     first_coupon_date=D(2020, 3, 10),
                                     stub_back="long"))
    assert span(p) == [D(2020, 1, 15), D(2020, 6, 10)]


# ------------------------------------------------------------- invariants

@pytest.mark.parametrize("inst", [
    bond(),
    bond(issue_date=D(2020, 1, 16)),
    bond(issue_date=D(2020, 1, 16), stub_front="long"),
    bond(first_coupon_date=D(2020, 3, 10)),
    bond(first_coupon_date=D(2020, 3, 10), stub_back="long"),
    bond(issue_date=D(2021, 2, 28), maturity_date=D(2023, 2, 28),
         frequency=4, eom=True),
    bond(issue_date=D(2016, 2, 29), maturity_date=D(2024, 2, 29), frequency=4),
    bond(issue_date=D(2020, 1, 31), maturity_date=D(2024, 1, 31), frequency=1),
], ids=["on-grid", "short-front", "long-front", "fcd", "fcd-long-back",
        "eom", "leap-day", "annual"])
def test_strictly_increasing_and_chained(inst):
    p = schedule.build_schedule(inst)
    assert p, "schedule must be non-empty"
    assert p[0].accrual_start == inst.issue_date
    assert p[-1].accrual_end == inst.maturity_date
    for a, b in zip(p, p[1:]):
        assert a.accrual_start < a.accrual_end
        assert a.accrual_end == b.accrual_start
        assert a.accrual_end < b.accrual_end


@pytest.mark.parametrize("inst", [
    bond(),
    bond(first_coupon_date=D(2020, 3, 10), stub_back="long"),
    bond(issue_date=D(2021, 2, 28), maturity_date=D(2023, 2, 28),
         frequency=4, eom=True),
    bond(face=250.0, coupon_rate=-0.01, frequency=12,
         issue_date=D(2019, 11, 4), maturity_date=D(2021, 5, 31)),
])
def test_principal_sums_to_face(inst):
    p = schedule.build_schedule(inst)
    assert sum(x.principal for x in p) == inst.face
    assert p[-1].principal == inst.face
    assert all(x.principal == 0.0 for x in p[:-1])
    # remaining notional counts down from face to 0
    assert p[0].remaining_notional == inst.face
    assert p[-1].remaining_notional == 0.0
    for a, b in zip(p, p[1:]):
        assert a.remaining_notional - b.remaining_notional == b.principal


@pytest.mark.parametrize("inst,expected", [
    # weekend coupon pushed forward
    (bond(issue_date=D(2024, 1, 15), maturity_date=D(2024, 7, 13)),
     D(2024, 7, 15)),
    # test-calendar holiday coupon (Jan 1 + Jan 2 both holidays)
    (bond(issue_date=D(2023, 7, 1), maturity_date=D(2024, 1, 1),
          calendar="test"),
     D(2024, 1, 3)),
    # weekend coupon pulled back
    (bond(issue_date=D(2024, 1, 15), maturity_date=D(2024, 7, 13),
          bd_convention="Preceding"),
     D(2024, 7, 12)),
    # modified following: Sat 2024-11-30 -> Mon 2024-12-02 crosses the month
    # -> last business day of November; maturity is that Sat coupon itself
    (bond(issue_date=D(2024, 11, 3), maturity_date=D(2024, 11, 30),
          frequency=12, bd_convention="Modified Following"),
     D(2024, 11, 29)),
])
def test_payment_dates_business_days(inst, expected):
    p = schedule.build_schedule(inst)
    cal = get_calendar(inst.calendar)
    assert all(cal.is_business_day(x.payment_date) for x in p)
    assert p[-1].payment_date == expected
    # last payment date is the adjusted maturity
    assert p[-1].payment_date == cal.adjust(inst.maturity_date, inst.bd_convention)


def test_year_fractions_and_coupon_amount():
    p = schedule.build_schedule(bond())
    assert all(x.coupon_amount == 100.0 * 0.05 / 2 for x in p)
    # default day count is 30/360 (US): day-15 to day-15 spans are exactly half
    assert all(x.year_fraction == 0.5 for x in p)
    # ACT/360 counts actual days, computed in Python, not by hand
    pa = schedule.build_schedule(bond(day_count="ACT/360"))
    assert pa[0].year_fraction == (D(2020, 7, 15) - D(2020, 1, 15)).days / 360
    assert pa[1].year_fraction == (D(2021, 1, 15) - D(2020, 7, 15)).days / 360


def test_icma_schedule_year_fractions():
    # ACT/ACT ICMA needs a reference coupon period; the schedule layer supplies
    # it as each period's own accrual span, so every period -- stub or full --
    # yields exactly 1/f (CONVENTIONS section 1: "a full period therefore gives
    # 1/f"). Any registered day count must build a schedule (the PHASE 6a
    # corpus draws any registered day count).
    inst = bond(day_count="ACT/ACT ICMA", frequency=4)
    p = schedule.build_schedule(inst)
    assert p
    assert all(x.year_fraction == 1 / 4 for x in p)
    # off-grid issue -> the front stub period builds too, same 1/f
    stubbed = bond(issue_date=D(2020, 2, 1), day_count="ACT/ACT ICMA",
                   frequency=4, stub_front="short")
    ps = schedule.build_schedule(stubbed)
    assert ps[0].accrual_start == stubbed.issue_date
    assert all(x.year_fraction == 1 / 4 for x in ps)


def test_zero_coupon():
    p = schedule.build_schedule(bond(coupon_rate=0.0))
    assert all(x.coupon_amount == 0.0 for x in p)
    assert sum(x.principal for x in p) == 100.0


# -------------------------------------------------------- model validation

@pytest.mark.parametrize("kw", [
    dict(face=0.0),
    dict(face=-100.0),
    dict(coupon_rate="5%"),
    dict(frequency=3),
    dict(stub_front="medium"),
    dict(stub_back="extra"),
    dict(maturity_date=D(2020, 1, 15)),
    dict(maturity_date=D(2019, 1, 15)),
    dict(first_coupon_date=D(2020, 1, 14)),
    dict(first_coupon_date=D(2025, 1, 16)),
    dict(day_count="ACT/999"),
    dict(calendar="nope"),
    dict(bd_convention="Lagging"),
], ids=["face0", "face-neg", "cr-str", "freq3", "stubf", "stubb",
        "mat==issue", "mat<issue", "fcd<issue", "fcd>mat",
        "daycount", "calendar", "convention"])
def test_model_validation_rejects(kw):
    with pytest.raises(ValueError):
        bond(**kw)


# --------------------------------------------------------- QuantLib parity

def _ql_boundaries(issue, maturity, f, eom, fcd):
    """QuantLib Schedule dates under the direct mapping (NullCalendar, Unadjusted)."""
    ql = pytest.importorskip("QuantLib")
    qd = lambda d: ql.Date(d.day, d.month, d.year)  # noqa: E731
    step = 12 // f
    s = ql.Schedule(
        qd(issue), qd(maturity), ql.Period(step, ql.Months),
        ql.NullCalendar(), ql.Unadjusted, ql.Unadjusted,
        ql.DateGeneration.Forward if fcd is not None else ql.DateGeneration.Backward,
        eom,
        qd(fcd) if fcd is not None else ql.Date(),
    )
    return [d.to_date() for d in s.dates()]


_PARITY_CASES = []
for _issue, _mat in [(D(2015, 1, 15), D(2025, 1, 15)),
                     (D(2016, 2, 29), D(2024, 2, 29)),
                     (D(2015, 12, 1), D(2020, 6, 30)),
                     (D(2020, 4, 30), D(2028, 4, 30)),
                     (D(2019, 3, 31), D(2026, 9, 30)),
                     (D(2022, 7, 1), D(2030, 1, 15))]:
    for _f in (1, 2, 4, 12):
        for _eom in (False, True):
            _PARITY_CASES.append(((_issue, _mat), _f, _eom, None))
for _issue, _mat, _fcd, _fs, _eoms in [
    (D(2015, 1, 15), D(2025, 1, 15), D(2015, 3, 10), (2, 4), (False, True)),
    (D(2016, 5, 15), D(2024, 2, 29), D(2016, 5, 15), (4,), (False, True)),
    (D(2020, 6, 15), D(2028, 4, 30), D(2020, 6, 15), (2,), (False, True)),
    (D(2020, 4, 30), D(2028, 4, 30), D(2020, 4, 30), (2,), (False,)),
]:
    for _f in _fs:
        for _eom in _eoms:
            _PARITY_CASES.append(((_issue, _mat), _f, _eom, _fcd))


@pytest.mark.parametrize("case", _PARITY_CASES,
                         ids=[f"i{c[0][0].isoformat()}-{c[0][1].isoformat()}-f{c[1]}-e{int(c[2])}-{'fcd' if c[3] else 'bwd'}"
                              for c in _PARITY_CASES])
def test_quantlib_schedule_parity(case):
    (issue, maturity), f, eom, fcd = case
    inst = bond(issue_date=issue, maturity_date=maturity, frequency=f,
                eom=eom, first_coupon_date=fcd)
    ours = span(schedule.build_schedule(inst))
    qls = _ql_boundaries(issue, maturity, f, eom, fcd)
    assert ours == qls
