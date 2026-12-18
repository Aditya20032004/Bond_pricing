"""QuantLib parity for the US and TARGET settlement calendars (STEP 1b-2).

Compares ``yubi_bond.calendars`` is_business_day against QuantLib for every
date in 2002-01-01 .. 2060-12-31. QuantLib's Date range ends at 2199-12-31,
so the grid stops at 2060 (well inside our 2002-2200 coverage).

QuantLib markets used (chosen by introspection, see docs/FINDINGS.md):
    US     -> ql.UnitedStates(ql.UnitedStates.Settlement)
              "US settlement": federal-holiday list with weekend observation.
    TARGET -> ql.TARGET()
              eurosystem calendar: New Year, Good Friday, Easter Monday,
              May 1, Dec 25, Dec 26; no weekend observation.
"""
from datetime import date, timedelta

import pytest

ql = pytest.importorskip("QuantLib")

from yubi_bond import calendars as cal
from yubi_bond.errors import CalendarCoverageError

GRID_START = date(2002, 1, 1)
GRID_END = date(2060, 12, 31)

QL_CALENDARS = {
    "US": ql.UnitedStates(ql.UnitedStates.Settlement),
    "TARGET": ql.TARGET(),
}


def _grid_dates():
    d = GRID_START
    while d <= GRID_END:
        yield d
        d += timedelta(days=1)


@pytest.mark.parametrize("name", ["US", "TARGET"])
def test_is_business_day_parity(name):
    ours = cal.get_calendar(name)
    ql_cal = QL_CALENDARS[name]
    compared = 0
    mismatches = []
    for d in _grid_dates():
        if ours.is_business_day(d) != ql_cal.isBusinessDay(
            ql.Date(d.day, d.month, d.year)
        ):
            mismatches.append(d.isoformat())
        compared += 1
    print(f"{name}: compared {compared} dates, mismatches: {len(mismatches)}")
    assert compared == 21550  # grid size sanity (2002-01-01 .. 2060-12-31)
    assert not mismatches, (
        f"{name}: {len(mismatches)} mismatches vs QuantLib, "
        f"first: {mismatches[:5]}"
    )


def test_coverage_bounds():
    """2200-12-31 accepted; 2201-01-01 and 2001-12-31 raise."""
    us = cal.get_calendar("US")
    target = cal.get_calendar("TARGET")
    for c in (us, target):
        # last covered date: weekday, so the coverage check runs; no error
        c.is_business_day(date(2200, 12, 31))
        with pytest.raises(CalendarCoverageError):
            c.is_business_day(date(2201, 1, 1))
        with pytest.raises(CalendarCoverageError):
            c.is_business_day(date(2001, 12, 31))


def test_weekend_never_business_day():
    us = cal.get_calendar("US")
    target = cal.get_calendar("TARGET")
    weekend_count = 0
    for d in _grid_dates():
        if d.weekday() >= 5:
            assert not us.is_business_day(d)
            assert not target.is_business_day(d)
            weekend_count += 1
    print(f"weekend dates checked: {weekend_count}")
    assert weekend_count > 0