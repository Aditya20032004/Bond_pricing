"""Business-day adjustment and calendar registry.

A Calendar decides which weekdays are holidays; Saturdays and Sundays are
never business days. Adjustment conventions:

    Unadjusted         return the date as-is (even if a holiday)
    Following          next business day (strictly after, if not one)
    Preceding          previous business day (strictly before, if not one)
    Modified Following Following, but if the landing crosses into the next
                       month, fall back to the last business day of the
                       original month

Calendars plug in through register_calendar(); the engine never hardcodes
holiday data beyond the clearly-labeled synthetic 'test' calendar.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Dict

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


def register_calendar(cal: Calendar) -> None:
    if not isinstance(cal, Calendar):
        raise TypeError("register_calendar expects a Calendar instance")
    if not cal.name:
        raise ValueError("calendar name must be non-empty")
    _REGISTRY[cal.name] = cal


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
