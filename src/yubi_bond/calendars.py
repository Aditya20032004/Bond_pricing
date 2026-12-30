"""Business-day adjustment and calendar registry.

A Calendar decides which weekdays are holidays; Saturdays and Sundays are
never business days. Adjustment conventions:

    Unadjusted         return the date as-is (even if a holiday)
    Following          next business day (strictly after, if not one)
    Preceding          previous business day (strictly before, if not one)
    Modified Following Following, but if the landing crosses into the next
                       month, fall back to the last business day of the
                       original month

Calendars plug in through register_calendar()/unregister_calendar(); the
engine never hardcodes holiday data beyond the clearly-labeled synthetic
calendars. Built-ins:
weekends-only and test (synthetic), US and TARGET (real market settlement
calendars, coverage 2002-2200; see docs/FINDINGS.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Dict

from .errors import CalendarCoverageError
from .holiday_rules import (
    MONDAY,
    THURSDAY,
    easter_sunday,
    last_weekday,
    nth_weekday,
    observe_weekend,
)

UNADJUSTED = "Unadjusted"
FOLLOWING = "Following"
PRECEDING = "Preceding"
MODIFIED_FOLLOWING = "Modified Following"
_CONVENTIONS = frozenset({UNADJUSTED, FOLLOWING, PRECEDING, MODIFIED_FOLLOWING})


@dataclass(frozen=True)
class Calendar:
    """Business calendar: weekends always off; holiday_fn adds holidays."""

    name: str
    holiday_fn: Callable[[date], bool]

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and not self.holiday_fn(d)

    def adjust(self, d: date, convention: str) -> date:
        if convention not in _CONVENTIONS:
            raise ValueError(f"unknown business-day convention: {convention!r}")
        if convention == UNADJUSTED:
            return d
        step = 1 if convention in (FOLLOWING, MODIFIED_FOLLOWING) else -1
        if self.is_business_day(d):
            return d
        cur = d
        while True:
            cur += timedelta(days=step)
            if self.is_business_day(cur):
                if (
                    convention == MODIFIED_FOLLOWING
                    and cur.month != d.month
                ):
                    back = d
                    while True:
                        back -= timedelta(days=1)
                        if self.is_business_day(back):
                            return back
                return cur


_REGISTRY: Dict[str, Calendar] = {}

# Names registered at module load (built-ins section below); these cannot be
# unregistered -- same rule as the day-count, yield-convention and
# instrument-type registries (daycount.py / yields.py / instruments.py).
# String literals mirror the Calendar names registered below.
_BUILTINS = ("weekends-only", "test", "US", "TARGET")


def register_calendar(cal: Calendar) -> None:
    if not isinstance(cal, Calendar):
        raise TypeError("register_calendar expects a Calendar instance")
    if not cal.name:
        raise ValueError("calendar name must be non-empty")
    _REGISTRY[cal.name] = cal


def unregister_calendar(name: str) -> None:
    """Remove a custom calendar by name.

    Built-in names CANNOT be unregistered (same rule as daycount.py,
    yields.py and instruments.py); removing an unknown name raises KeyError
    -- the same typed miss as get_calendar().
    """
    if name in _BUILTINS:
        raise ValueError(f"built-in calendar {name!r} cannot be unregistered")
    del _REGISTRY[name]  # KeyError for unknown names (typed miss, like get)


def get_calendar(name: str) -> Calendar:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown calendar {name!r}; registered: {sorted(_REGISTRY)}"
        ) from None


def list_calendars() -> list[str]:
    return sorted(_REGISTRY)


# ---------------------------------------------------------------- built-ins
def _no_holidays(d: date) -> bool:
    return False


WEEKENDS_ONLY = Calendar("weekends-only", _no_holidays)

_TEST_HOLIDAY_MD = frozenset({(1, 1), (1, 2), (7, 4), (12, 25)})


def _test_holiday(d: date) -> bool:
    """Synthetic calendar for tests: Jan 1, Jan 2, Jul 4, Dec 25, any year.

    Deterministic stand-in for real holiday data; not a real market calendar.
    """
    return (d.month, d.day) in _TEST_HOLIDAY_MD


TEST = Calendar("test", _test_holiday)

register_calendar(WEEKENDS_ONLY)
register_calendar(TEST)


# ------------------------------------------------------- real market calendars
# STEP 1b-2: US federal-holiday settlement calendar and TARGET (euro
# settlement) calendar, implemented from published rules. QuantLib parity is
# enforced by tests/test_calendar_parity.py against
# ql.UnitedStates(ql.UnitedStates.Settlement) and ql.TARGET().

#: Supported year range; dates outside raise CalendarCoverageError.
COVERAGE_FIRST_YEAR = 2002
COVERAGE_LAST_YEAR = 2200


def _require_coverage(d: date) -> None:
    """Raise CalendarCoverageError unless d.year is within the coverage range."""
    if not COVERAGE_FIRST_YEAR <= d.year <= COVERAGE_LAST_YEAR:
        raise CalendarCoverageError(
            f"date {d.isoformat()} is outside the calendar coverage range "
            f"{COVERAGE_FIRST_YEAR}-01-01 .. {COVERAGE_LAST_YEAR}-12-31"
        )


_US_HOLIDAY_CACHE: Dict[int, frozenset] = {}


def _us_anchor_dates(year: int) -> list:
    """Unobserved US federal-holiday anchor dates for ``year`` (5 U.S.C. 6103).

    The published year gates (1971/1978/1983) are all satisfied by the
    coverage range; Juneteenth is gated at 2022 (declared 2021, observed
    from 2022 -- the same gate QuantLib applies).
    """
    anchors = [
        date(year, 1, 1),                   # New Year's Day (observed)
        nth_weekday(year, 1, MONDAY, 3),    # Martin Luther King Jr. Day
        nth_weekday(year, 2, MONDAY, 3),    # Washington's Birthday
        last_weekday(year, 5, MONDAY),      # Memorial Day
        date(year, 7, 4),                   # Independence Day (observed)
        nth_weekday(year, 9, MONDAY, 1),    # Labor Day
        nth_weekday(year, 10, MONDAY, 2),   # Columbus Day
        date(year, 11, 11),                 # Veterans Day (observed)
        nth_weekday(year, 11, THURSDAY, 4), # Thanksgiving
        date(year, 12, 25),                 # Christmas (observed)
    ]
    if year >= 2022:
        anchors.append(date(year, 6, 19))   # Juneteenth (observed)
    return anchors


def _us_observed_dates(year: int) -> frozenset:
    """Observed US federal-holiday dates falling in ``year``.

    Built from anchors of ``year-1``, ``year`` and ``year+1``: the observed
    New Year's Day crosses the year boundary (Jan 1 on Saturday is observed
    on Dec 31 of the previous year; on Sunday, on Jan 2).
    """
    cached = _US_HOLIDAY_CACHE.get(year)
    if cached is None:
        cached = frozenset(
            observe_weekend(anchor)
            for y in (year - 1, year, year + 1)
            for anchor in _us_anchor_dates(y)
        )
        _US_HOLIDAY_CACHE[year] = cached
    return cached


def _us_is_holiday(d: date) -> bool:
    """True if ``d`` is a US federal holiday (weekend observation applied)."""
    _require_coverage(d)
    return d in _us_observed_dates(d.year)


def _target_is_holiday(d: date) -> bool:
    """True if ``d`` is a TARGET (eurosystem) holiday; no weekend observation."""
    _require_coverage(d)
    easter = easter_sunday(d.year)
    return d in frozenset({
        date(d.year, 1, 1),                 # New Year's Day
        easter - timedelta(days=2),         # Good Friday
        easter + timedelta(days=1),         # Easter Monday
        date(d.year, 5, 1),                 # Labour Day
        date(d.year, 12, 25),               # Christmas
        date(d.year, 12, 26),               # St. Stephen's Day
    })


US = Calendar("US", _us_is_holiday)
TARGET = Calendar("TARGET", _target_is_holiday)

register_calendar(US)
register_calendar(TARGET)
