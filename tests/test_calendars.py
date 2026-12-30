"""Tests for the calendar registry and business-day adjustment conventions."""
from datetime import date, timedelta

import pytest
from hypothesis import given, strategies as st

from yubi_bond import calendars as cal

D = date
WEEKENDS = "weekends-only"
TEST = "test"  # synthetic: Jan 1, Jan 2, Jul 4, Dec 25 (any year)


def bus(name: str) -> cal.Calendar:
    return cal.get_calendar(name)


# ------------------------------------------------------------------ business days
def test_weekend_detection():
    c = bus(WEEKENDS)
    assert c.is_business_day(D(2024, 1, 1))      # Monday
    assert not c.is_business_day(D(2024, 1, 6))  # Saturday
    assert not c.is_business_day(D(2024, 1, 7))  # Sunday


def test_synthetic_holidays():
    c = bus(TEST)
    assert c.is_business_day(D(2024, 1, 1)) is False  # Monday holiday
    assert c.is_business_day(D(2024, 7, 4)) is False  # Thursday holiday
    assert c.is_business_day(D(2024, 7, 5)) is True   # Friday
    assert c.is_business_day(D(2024, 7, 6)) is False  # Saturday (weekend)


# ------------------------------------------------------------------- conventions
def test_unadjusted_keeps_holiday():
    d = D(2024, 1, 1)  # holiday in TEST calendar
    assert bus(TEST).adjust(d, cal.UNADJUSTED) == d


def test_following():
    c = bus(WEEKENDS)
    # business days stay put
    assert c.adjust(D(2024, 1, 5), cal.FOLLOWING) == D(2024, 1, 5)  # Fri stays
    assert c.adjust(D(2024, 1, 3), cal.FOLLOWING) == D(2024, 1, 3)  # Wed stays
    # weekend rolls forward
    assert c.adjust(D(2024, 1, 6), cal.FOLLOWING) == D(2024, 1, 8)  # Sat -> Mon
    assert c.adjust(D(2024, 1, 7), cal.FOLLOWING) == D(2024, 1, 8)  # Sun -> Mon


def test_following_over_holiday_run():
    c = bus(TEST)
    # Jan 1 2024 (Mon, hol), Jan 2 2024 (Tue, hol) -> Jan 3 (Wed)
    assert c.adjust(D(2024, 1, 1), cal.FOLLOWING) == D(2024, 1, 3)


def test_preceding():
    c = bus(WEEKENDS)
    assert c.adjust(D(2024, 1, 7), cal.PRECEDING) == D(2024, 1, 5)  # Sun -> Fri
    # business days stay put
    assert c.adjust(D(2024, 1, 8), cal.PRECEDING) == D(2024, 1, 8)  # Mon stays
    assert c.adjust(D(2024, 1, 5), cal.PRECEDING) == D(2024, 1, 5)  # Fri stays


def test_preceding_over_holiday_run():
    c = bus(TEST)
    # Jan 2 2024 (Tue, holiday) -> Jan 1 (Mon, holiday) -> Dec 31/30 (weekend)
    # -> Dec 29 2023 (Fri)
    assert c.adjust(D(2024, 1, 2), cal.PRECEDING) == D(2023, 12, 29)


def test_modified_following_month_cross():
    # May 31 2024 is a Friday; Following lands June 3 (month cross)
    # => Modified Following falls back to May 31.
    c = bus(WEEKENDS)
    assert c.adjust(D(2024, 5, 31), cal.MODIFIED_FOLLOWING) == D(2024, 5, 31)
    # Without the cross, behaves like Following: Sat -> Mon same month
    assert c.adjust(D(2024, 6, 1), cal.MODIFIED_FOLLOWING) == D(2024, 6, 3)


def test_modified_following_cross_with_holidays():
    # Dec 31 2023 (Sun): Following runs Dec 31->Jan 1 hol->Jan 2 hol->Jan 3;
    # month cross => last business day of Dec 2023 = Dec 29 (Fri).
    c = bus(TEST)
    assert c.adjust(D(2023, 12, 31), cal.MODIFIED_FOLLOWING) == D(2023, 12, 29)


def test_unknown_convention():
    with pytest.raises(ValueError):
        bus(WEEKENDS).adjust(D(2024, 1, 1), "Somersault")


# ---------------------------------------------------------------------- registry
def test_registry_lists_builtins():
    assert {WEEKENDS, TEST} <= set(cal.list_calendars())


def test_registry_unknown():
    with pytest.raises(KeyError):
        cal.get_calendar("nope")


def test_registry_custom_calendar():
    extra = cal.Calendar("only-dec-25", lambda d: (d.month, d.day) == (12, 25))
    cal.register_calendar(extra)
    assert cal.get_calendar("only-dec-25").adjust(
        D(2024, 12, 25), cal.FOLLOWING
    ) == D(2024, 12, 26)  # Wed -> Thu
    with pytest.raises(TypeError):
        cal.register_calendar("not a calendar")


# ------------------------------------------------------------------- properties
any_date = st.dates(min_value=D(2000, 1, 1), max_value=D(2030, 12, 31))


@given(any_date)
def test_following_preceding_land_on_business_days(d):
    for name in (WEEKENDS, TEST):
        c = cal.get_calendar(name)
        fwd = c.adjust(d, cal.FOLLOWING)
        bwd = c.adjust(d, cal.PRECEDING)
        mfw = c.adjust(d, cal.MODIFIED_FOLLOWING)
        assert fwd >= d and bwd <= d
        assert c.is_business_day(fwd)
        assert c.is_business_day(bwd)
        assert c.is_business_day(mfw)


@given(any_date)
def test_modified_following_month_bound(d):
    c = cal.get_calendar(TEST)
    mfw = c.adjust(d, cal.MODIFIED_FOLLOWING)
    # lands in d's month or a later month (never before d)
    assert (mfw.year, mfw.month) >= (d.year, d.month)


# ------------------------------------------------- unregister_calendar (STEP C1)
BUILTIN_CALENDARS = ("weekends-only", "test", "US", "TARGET")


@pytest.fixture
def custom_calendar():
    """Register a custom calendar and unregister it on teardown, so the
    global registry stays clean for other tests."""

    custom = cal.Calendar("temp-custom", lambda d: False)
    cal.register_calendar(custom)
    yield custom
    cal.unregister_calendar(custom.name)


def test_registry_custom(custom_calendar):
    assert cal.get_calendar("temp-custom") is custom_calendar


def test_registry_clean_after_custom():
    # runs after test_registry_custom's fixture teardown: registry is clean
    assert "temp-custom" not in cal.list_calendars()


def test_builtin_cannot_be_unregistered():
    # same rule as the day-count / yield-convention / instrument registries
    for name in BUILTIN_CALENDARS:
        with pytest.raises(ValueError):
            cal.unregister_calendar(name)
    # the failed attempts changed nothing
    assert set(BUILTIN_CALENDARS) <= set(cal.list_calendars())


def test_custom_registration_can_be_unregistered():
    custom = cal.Calendar("manual-custom", lambda d: False)
    cal.register_calendar(custom)
    assert cal.get_calendar("manual-custom") is custom
    cal.unregister_calendar("manual-custom")  # custom removal still works
    assert "manual-custom" not in cal.list_calendars()
    with pytest.raises(KeyError):
        cal.get_calendar("manual-custom")


def test_unregister_unknown_name_raises_keyerror_like_get():
    with pytest.raises(KeyError) as unreg_miss:
        cal.unregister_calendar("no_such_calendar")
    with pytest.raises(KeyError) as get_miss:
        cal.get_calendar("no_such_calendar")
