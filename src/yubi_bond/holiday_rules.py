"""Holiday-rule primitives for settlement calendars.

Pure functions over ``datetime.date``; standard library only, no data files.
The calendars in :mod:`yubi_bond.calendars` compose these into holiday
predicates; QuantLib parity is enforced by tests/test_calendar_parity.py.

Notes
-----
* ``easter_sunday`` implements Gauss's Gregorian computus algorithm. It
  reproduces QuantLib's TARGET Easter dates for every year 2002-2199
  (verified before implementation; see docs/FINDINGS.md).
* ``observe_weekend`` implements the US federal observed-day rule
  (5 U.S.C. 6103): a holiday on Saturday is observed on the preceding
  Friday, on Sunday on the following Monday. It crosses month/year
  boundaries via date arithmetic (e.g. Jan 1 on Saturday -> Dec 31).
"""
from __future__ import annotations

import calendar as _calendar
from datetime import date, timedelta

#: ``date.weekday()`` values: Monday=0 ... Sunday=6.
MONDAY = 0
THURSDAY = 3


def easter_sunday(year: int) -> date:
    """Easter Sunday of ``year`` (Gregorian computus, Gauss's algorithm)."""
    a = year % 19
    b = year % 4
    c = year % 7
    k = year // 100
    p = (13 + 8 * k) // 25
    q = k // 4
    m = (15 - p + k - q) % 30
    n = (4 + k - q) % 7
    d = (19 * a + m) % 30
    e = (2 * b + 4 * c + 6 * d + n) % 7
    march_easter = d + e + 22
    april_easter = d + e - 9
    if april_easter == 25 and d == 28 and e == 6 and a > 10:
        april_easter = 18
    if april_easter == 26 and d == 29 and e == 6:
        april_easter = 19
    if march_easter <= 31:
        return date(year, 3, march_easter)
    return date(year, 4, april_easter)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The ``n``-th ``weekday`` of ``month`` (``n`` >= 1).

    Raises ``ValueError`` if the month has no such occurrence (impossible
    for ``n <= 4`` in a 28-31-day month; kept as an explicit guard).
    """
    first = date(year, month, 1)
    day = 1 + (weekday - first.weekday()) % 7 + (n - 1) * 7
    if day > _calendar.monthrange(year, month)[1]:
        raise ValueError(f"{year}-{month:02d} has no {n}-th weekday {weekday}")
    return date(year, month, day)


def last_weekday(year: int, month: int, weekday: int) -> date:
    """The last ``weekday`` of ``month`` (always exists: months are >= 28 days)."""
    last_day = _calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def observe_weekend(day: date) -> date:
    """US federal observed-day rule.

    Saturday -> previous Friday, Sunday -> next Monday; weekdays unchanged.
    Crosses month/year boundaries naturally (Jan 1 Saturday -> Dec 31 of the
    previous year; Jan 1 Sunday -> Jan 2).
    """
    if day.weekday() == 5:  # Saturday
        return day - timedelta(days=1)
    if day.weekday() == 6:  # Sunday
        return day + timedelta(days=1)
    return day