"""Tests for day-count conventions (hand-computed references; QuantLib parity
is a later phase). All expectations below are worked out by hand from the
final definitions."""
from datetime import date

import pytest
from hypothesis import given, strategies as st

from yubi_bond import daycount as dc

D = date


def yf(name: str, d1: date, d2: date, **ctx) -> float:
    return dc.get(name).year_fraction(d1, d2, **ctx)


# ---------------------------------------------------------------- ACT/360, ACT/365F
@pytest.mark.parametrize("name,denom", [("ACT/360", 360), ("ACT/365F", 365)])
def test_act_full_years(name, denom):
    assert yf(name, D(2020, 1, 1), D(2021, 1, 1)) == 366 / denom
    assert yf(name, D(2021, 1, 1), D(2022, 1, 1)) == 365 / denom


def test_act_single_day_and_same_day():
    assert yf("ACT/360", D(2020, 1, 1), D(2020, 1, 2)) == 1 / 360
    assert yf("ACT/365F", D(2020, 2, 28), D(2020, 2, 28)) == 0.0


def test_actual_days():
    assert dc.actual_days(D(2020, 1, 1), D(2021, 1, 1)) == 366
    assert dc.actual_days(D(2021, 1, 1), D(2020, 1, 1)) == -366
    assert dc.actual_days(D(2021, 1, 1), D(2022, 1, 1)) == 365


# ------------------------------------------------------------- 30/360 Bond Basis
def test_bond_jan31_to_feb1():
    # D1=31 -> 30; D2=1: (30*1 + (1-30)) / 360
    assert yf("30/360", D(2020, 1, 31), D(2020, 2, 1)) == 1 / 360


def test_bond_dec31_to_jan31():
    # D1=31->30; D2=31 with adj D1>=30 -> D2=30:
    # (360*1 + 30*(-11) + 0) / 360 = 30/360
    assert yf("30/360", D(2019, 12, 31), D(2020, 1, 31)) == 30 / 360


def test_bond_d2_31_kept_when_adj_d1_lt_30():
    # Dec 29 2019 -> Jan 31 2020: D2 stays 31:
    # (360*1 + 30*(-11) + (31-29)) / 360 = 32/360
    assert yf("30/360", D(2019, 12, 29), D(2020, 1, 31)) == 32 / 360


def test_bond_d1_30_to_d2_31_zero():
    # Jan 30 -> Jan 31 2020: both map to 30 => 0 day fraction
    assert yf("30/360", D(2020, 1, 30), D(2020, 1, 31)) == 0.0


def test_bond_full_year_360_days():
    assert yf("30/360", D(2019, 12, 31), D(2020, 12, 31)) == 1.0


# ----------------------------------------------------------------- 30E/360 Eurobond
def test_eurobond_d2_31_always_30():
    # D2=31 -> 30 regardless of D1:
    # Dec 29 2019 -> Jan 31 2020: (360 - 330 + 1)/360 = 31/360
    assert yf("30E/360", D(2019, 12, 29), D(2020, 1, 31)) == 31 / 360
    # Dec 31 2019 -> Jan 31 2020: (360 - 330 + 0)/360 = 30/360
    assert yf("30E/360", D(2019, 12, 31), D(2020, 1, 31)) == 30 / 360
    assert yf("30E/360", D(2020, 1, 31), D(2020, 2, 1)) == 1 / 360


def test_eurobond_differs_from_bond_on_dec29_to_jan31():
    assert yf("30E/360", D(2019, 12, 29), D(2020, 1, 31)) != yf(
        "30/360", D(2019, 12, 29), D(2020, 1, 31)
    )


# ----------------------------------------------------------- 30E/360 ISDA (termination)
def test_isda_requires_termination():
    with pytest.raises(ValueError):
        yf("30E/360 ISDA", D(2021, 2, 28), D(2021, 3, 1))


def test_isda_feb_last_day_as_d1_always_30():
    # D1 = Feb 28 2021 (last day of Feb): unconditionally -> 30
    assert yf("30E/360 ISDA", D(2021, 2, 28), D(2021, 3, 1), termination=D(2021, 6, 30)) == 1 / 360
    assert yf("30E/360 ISDA", D(2021, 2, 28), D(2021, 3, 1), termination=D(2021, 2, 28)) == 1 / 360


def test_isda_feb_last_day_as_d2_with_termination():
    # D2 = Feb 28 2021; termination == D2 => no D2 adjustment
    assert yf("30E/360 ISDA", D(2021, 2, 1), D(2021, 2, 28), termination=D(2021, 2, 28)) == 27 / 360
    # termination != D2 => D2 -> 30
    assert yf("30E/360 ISDA", D(2021, 2, 1), D(2021, 2, 28), termination=D(2021, 3, 31)) == 29 / 360


def test_isda_leap_feb29():
    # D1 = Feb 29 2020 (leap, last day of Feb) -> 30
    assert yf("30E/360 ISDA", D(2020, 2, 29), D(2020, 3, 1), termination=D(2020, 6, 30)) == 1 / 360
    # D2 = Feb 29 2020 with termination == D2 => kept as 29
    assert yf("30E/360 ISDA", D(2020, 2, 1), D(2020, 2, 29), termination=D(2020, 2, 29)) == 28 / 360


def test_isda_d2_31_unconditional_even_if_termination():
    # D2 = 31 -> 30 regardless of termination
    assert yf("30E/360 ISDA", D(2021, 1, 1), D(2021, 1, 31), termination=D(2021, 1, 31)) == 29 / 360


def test_isda_feb28_termination_nonleap():
    # Jan 31 2021 -> Feb 28 2021: D1 = 31 -> 30. D2 = Feb 28 is the last day
    # of February but IS the termination date, so D2 is NOT adjusted.
    # yf = (30*(2-1) + (28-30)) / 360 = 28/360.
    # Expected value obtained by running the module and cross-checking
    # against an independent pure-Python implementation of the published
    # ISDA rule (bit-identical); not hand-computed.
    assert yf("30E/360 ISDA", D(2021, 1, 31), D(2021, 2, 28), termination=D(2021, 2, 28)) == 28 / 360


def test_isda_feb29_termination_leap():
    # Jan 31 2020 -> Feb 29 2020 (leap year): D1 = 31 -> 30. D2 = Feb 29 is
    # the last day of February and IS the termination date -> kept as 29.
    # yf = (30*(2-1) + (29-30)) / 360 = 29/360.
    assert yf("30E/360 ISDA", D(2020, 1, 31), D(2020, 2, 29), termination=D(2020, 2, 29)) == 29 / 360


def test_isda_feb_last_day_not_termination():
    # Jan 31 2021 -> Feb 28 2021, termination Mar 31 2021: D2 is the last
    # day of February and is NOT the termination date -> D2 = 30.
    # yf = (30*(2-1) + (30-30)) / 360 = 30/360.
    assert yf("30E/360 ISDA", D(2021, 1, 31), D(2021, 2, 28), termination=D(2021, 3, 31)) == 30 / 360


# --------------------------------------------------------------- ACT/ACT ISDA
def test_isda_cross_year():
    # 1 day in 2020 (leap) + 30 days in 2021
    assert yf("ACT/ACT ISDA", D(2020, 12, 31), D(2021, 1, 31)) == 1 / 366 + 30 / 365


def test_isda_full_years():
    assert yf("ACT/ACT ISDA", D(2020, 1, 1), D(2021, 1, 1)) == 1.0
    assert yf("ACT/ACT ISDA", D(2021, 1, 1), D(2022, 1, 1)) == 1.0


def test_isda_within_leap_year():
    assert yf("ACT/ACT ISDA", D(2020, 1, 1), D(2020, 12, 31)) == 365 / 366


def test_isda_two_year_span():
    # 200 days of 2019 + 366 days of 2020 + 165 days of 2021
    assert yf("ACT/ACT ISDA", D(2019, 6, 15), D(2021, 6, 15)) == 200 / 365 + 366 / 366 + 165 / 365


def test_isda_boundary_day_belongs_to_start_year():
    # Jan 15 2015 -> Jan 15 2016: the first chunk runs to Jan 1 2016
    # (351 days = 365 - 14); the second chunk is 14 days of 2016.
    # (Day counts verified with date subtraction, not by hand.)
    assert yf("ACT/ACT ISDA", D(2015, 1, 15), D(2016, 1, 15)) == 351 / 365 + 14 / 366


def test_isda_backward_span_negates_forward():
    # d1 > d2: yf = -yf(d2, d1). Forward 2015-06-15 -> 2016-06-15 is
    # 200 days of 2015 + 166 days of leap 2016:
    assert yf("ACT/ACT ISDA", D(2016, 6, 15), D(2015, 6, 15)) == -(
        200 / 365 + 166 / 366
    )


# --------------------------------------------------------------- ACT/ACT ICMA
def test_icma_quarterly_ref_partial_period():
    # PARTIAL period case (required by CONVENTIONS §1.2): f=4, reference
    # period 90 days (2021, non-leap); the 45-day period is half of one
    # coupon period (90/4). yf = 45/(4*90) = 45/360 = 1/8 < 1/f.
    assert yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 15), frequency=4, ref_start=D(2021, 1, 1), ref_end=D(2021, 4, 1)) == 45 / 360
    assert yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 15), frequency=4, ref_start=D(2021, 1, 1), ref_end=D(2021, 4, 1)) == 1 / 8


def test_icma_leap_ref():
    # same shape but a leap-year reference period: 91 days, 45-day period
    assert yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 15), frequency=4, ref_start=D(2020, 1, 1), ref_end=D(2020, 4, 1)) == 45 / 364


def test_icma_semiannual_ref_full_period():
    # FULL period case (required by CONVENTIONS §1.2): the period is exactly
    # the reference coupon period, so yf = R/(f*R) = 1/f.
    # f=2, reference 2020-06-30 -> 2020-12-31 = 184 days; period = the same
    # 184 days. yf = 184/(2*184) = 184/368 = 1/2 = 1/f.
    f = 2
    v = yf("ACT/ACT ICMA", D(2020, 6, 30), D(2020, 12, 31), frequency=f, ref_start=D(2020, 6, 30), ref_end=D(2020, 12, 31))
    assert v == 184 / (2 * 184)
    assert v == 1 / f


def test_icma_requires_context():
    with pytest.raises(ValueError):
        yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 1))
    with pytest.raises(ValueError):
        yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 1), frequency=2)
    with pytest.raises(ValueError):
        yf("ACT/ACT ICMA", D(2020, 1, 1), D(2020, 2, 1), frequency=3)


# ------------------------------------------------------------------ registry
def test_registry_names():
    expected = {
        "ACT/360", "ACT/365F", "30/360", "30E/360",
        "30E/360 ISDA", "ACT/ACT ISDA", "ACT/ACT ICMA",
    }
    assert set(dc.list_day_counts()) == expected


def test_registry_unknown_name():
    with pytest.raises(KeyError):
        dc.get("ACT/364")


@pytest.fixture
def act364():
    """Register a custom ACT/364 day count and unregister it on teardown,
    so the global registry stays clean for other tests."""

    class Act364(dc.DayCount):
        name = "ACT/364"

        def year_fraction(self, d1, d2, **ctx):
            return dc.actual_days(d1, d2) / 364.0

    custom = Act364()
    dc.register(custom)
    yield custom
    dc.unregister(custom.name)


def test_registry_custom(act364):
    assert act364.year_fraction(D(2021, 1, 1), D(2022, 1, 1)) == 365 / 364
    with pytest.raises(ValueError):
        dc.register(dc.DayCount())
    assert dc.get("ACT/364") is act364


def test_registry_clean_after_custom():
    # runs after test_registry_custom's fixture teardown: registry is clean
    assert "ACT/364" not in dc.list_day_counts()


def test_builtin_cannot_be_unregistered():
    # same rule as the yields.py / instruments.py registries
    builtins = (
        "ACT/360", "ACT/365F", "30/360", "30E/360",
        "30E/360 ISDA", "ACT/ACT ISDA", "ACT/ACT ICMA",
    )
    for name in builtins:
        with pytest.raises(ValueError):
            dc.unregister(name)
    # the failed attempts changed nothing
    assert set(dc.list_day_counts()) == set(builtins)


def test_custom_registration_can_be_unregistered():
    class Act364Custom(dc.DayCount):
        name = "ACT/364-X"

        def year_fraction(self, d1, d2, **ctx):
            return dc.actual_days(d1, d2) / 364.0

    custom = Act364Custom()
    dc.register(custom)
    assert dc.get("ACT/364-X") is custom
    dc.unregister("ACT/364-X")  # custom removal still works
    assert "ACT/364-X" not in dc.list_day_counts()
    with pytest.raises(KeyError):
        dc.get("ACT/364-X")


def test_unregister_unknown_name_raises_keyerror_like_get():
    with pytest.raises(KeyError) as unreg_miss:
        dc.unregister("no_such_day_count")
    with pytest.raises(KeyError) as get_miss:
        dc.get("no_such_day_count")
    assert type(unreg_miss.value) is type(get_miss.value)


# ------------------------------------------------------------------ properties
dates = st.dates(min_value=D(2000, 1, 1), max_value=D(2030, 12, 31))


@given(dates, dates)
def test_nonnegative_for_chronological_pairs(d1, d2):
    a, b = (d1, d2) if d1 <= d2 else (d2, d1)
    if a == b:
        assert yf("ACT/360", a, b) == 0.0
        return
    days = dc.actual_days(a, b)
    for name in ("ACT/360", "ACT/365F", "ACT/ACT ISDA"):
        v = yf(name, a, b)
        assert 0.0 <= v <= days / 350.0, (name, a, b, v)
    for name in ("30/360", "30E/360", "30E/360 ISDA"):
        v = yf(name, a, b, termination=D(2035, 12, 31))
        # 30/360 family deviates from actual/360 by at most ~31 days
        assert 0.0 <= v <= (days + 31) / 360.0, (name, a, b, v)


@given(st.integers(min_value=2000, max_value=2030))
def test_isda_full_calendar_year_is_one(year):
    assert yf("ACT/ACT ISDA", D(year, 1, 1), D(year + 1, 1, 1)) == 1.0


def test_determinism_bit_identical():
    args = (D(2019, 12, 31), D(2021, 1, 31))
    for name in ("ACT/360", "ACT/365F", "30/360", "30E/360", "ACT/ACT ISDA"):
        first = yf(name, *args)
        second = yf(name, *args)
        assert first == second
