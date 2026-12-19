"""Day-count conventions.

Every convention maps two dates (datetime.date) to a float64 year fraction.
Extra context keyword inputs:

    termination : date                       required by 30E/360 ISDA
    frequency   : int in {1, 2, 4, 12}       required by ACT/ACT ICMA
    ref_start, ref_end : date                required by ACT/ACT ICMA

'actual_days' counts real calendar days, signed.
Conventions plug in through register(); adding one is a small subclass
(see README, "Extending the engine").
"""
from __future__ import annotations

import calendar as _cal
from datetime import date
from typing import Dict, Tuple

_FREQS = (1, 2, 4, 12)


def actual_days(d1: date, d2: date) -> int:
    """Signed actual calendar days from d1 to d2."""
    return (d2 - d1).days


def _days_in_month(year: int, month: int) -> int:
    return _cal.monthrange(year, month)[1]


def is_month_end(d: date) -> bool:
    return d.day == _days_in_month(d.year, d.month)


def is_last_day_february(d: date) -> bool:
    return d.month == 2 and d.day == _days_in_month(d.year, 2)


def _leap(year: int) -> bool:
    return _cal.isleap(year)


class DayCount:
    """Base class for day-count conventions."""

    name: str = ""

    def year_fraction(self, d1: date, d2: date, **ctx) -> float:
        raise NotImplementedError


_REGISTRY: Dict[str, DayCount] = {}

# Names registered at module load; these cannot be unregistered — same rule
# as the yield-convention and instrument-type registries (yields.py /
# instruments.py). String literals mirror the siblings' built-in name tuples.
_BUILTINS = (
    "ACT/360", "ACT/365F", "30/360", "30E/360",
    "30E/360 ISDA", "ACT/ACT ISDA", "ACT/ACT ICMA",
)


def register(dc: DayCount) -> None:
    if not isinstance(dc, DayCount) or not dc.name:
        raise ValueError("day count must be a DayCount subclass with a name")
    _REGISTRY[dc.name] = dc


def unregister(name: str) -> None:
    """Remove a custom day count by name.

    Built-in names CANNOT be unregistered (same rule as yields.py and
    instruments.py); removing an unknown name raises KeyError — the same
    typed miss as get().
    """
    if name in _BUILTINS:
        raise ValueError(f"built-in day count {name!r} cannot be unregistered")
    del _REGISTRY[name]  # KeyError for unknown names (typed miss, like get)


def get(name: str) -> DayCount:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown day count {name!r}; registered: {sorted(_REGISTRY)}"
        ) from None


def list_day_counts() -> list[str]:
    return sorted(_REGISTRY)


# ------------------------------------------------------------- ACT-based
class Act360(DayCount):
    name = "ACT/360"

    def year_fraction(self, d1, d2, **ctx) -> float:
        return actual_days(d1, d2) / 360.0


class Act365Fixed(DayCount):
    name = "ACT/365F"

    def year_fraction(self, d1, d2, **ctx) -> float:
        return actual_days(d1, d2) / 365.0


# ------------------------------------------------------ 30/360 family
class _Thirty360Base(DayCount):
    """yf = (360*(Y2-Y1) + 30*(M2-M1) + (D2-D1)) / 360 after day adjustments."""

    def _adjusted_days(self, d1: date, d2: date, ctx: dict) -> Tuple[int, int]:
        D1 = 30 if d1.day == 31 else d1.day
        D2 = self._adjust_d2(d1, d2, D1, d2.day, ctx)
        return D1, D2

    def _adjust_d2(
        self, d1: date, d2: date, D1: int, D2: int, ctx: dict
    ) -> int:
        return D2

    def year_fraction(self, d1: date, d2: date, **ctx) -> float:
        D1, D2 = self._adjusted_days(d1, d2, ctx)
        return (
            360 * (d2.year - d1.year)
            + 30 * (d2.month - d1.month)
            + (D2 - D1)
        ) / 360.0


class Thirty360Bond(_Thirty360Base):
    """Bond Basis (US): D1=31 -> 30; D2=31 and adjusted D1 >= 30 -> D2=30."""

    name = "30/360"

    def _adjust_d2(self, d1, d2, D1, D2, ctx):
        if D2 == 31 and D1 >= 30:
            return 30
        return D2


class Thirty360Eurobond(_Thirty360Base):
    """30E/360 (Eurobond): D1=31 -> 30; D2=31 -> 30."""

    name = "30E/360"

    def _adjust_d2(self, d1, d2, D1, D2, ctx):
        return 30 if D2 == 31 else D2


class Thirty360ISDA(_Thirty360Base):
    """30E/360 ISDA.

    D1: 31 or last day of February -> 30 (unconditional).
    D2: 31 -> 30; last day of February and D2 is not the termination date
    -> 30. The termination date is an extra required input.
    """

    name = "30E/360 ISDA"

    def _adjusted_days(self, d1, d2, ctx):
        termination = ctx.get("termination")
        if not isinstance(termination, date):
            raise ValueError(
                "30E/360 ISDA requires ctx['termination'] (a date)"
            )
        D1 = 30 if (d1.day == 31 or is_last_day_february(d1)) else d1.day
        if d2.day == 31:
            D2 = 30
        elif is_last_day_february(d2) and d2 != termination:
            D2 = 30
        else:
            D2 = d2.day
        return D1, D2


# ------------------------------------------------------------- ACT/ACT
class ActActISDA(DayCount):
    """ACT/ACT ISDA — QuantLib's ActualActual::ISDA formula:

        yf = (y2 - y1 - 1)
             + days(d1 -> Jan 1 of y1+1) / D(y1)
             + days(Jan 1 of y2 -> d2) / D(y2)

    where D(y) = 366 for leap years, 365 otherwise, and day counts are
    integer calendar days from date subtraction. The first partial year
    runs to Jan 1 of the following year, so the Dec 31 -> Jan 1 day
    belongs to the start year. yf(d1, d1) = 0.0; for d1 > d2,
    yf(d1, d2) = -yf(d2, d1).
    """

    name = "ACT/ACT ISDA"

    def year_fraction(self, d1: date, d2: date, **ctx) -> float:
        if d1 == d2:
            return 0.0
        if d1 > d2:
            return -self.year_fraction(d2, d1)
        y1, y2 = d1.year, d2.year
        dib1 = 366.0 if _leap(y1) else 365.0
        dib2 = 366.0 if _leap(y2) else 365.0
        total = float(y2 - y1 - 1)
        total += (date(y1 + 1, 1, 1) - d1).days / dib1
        total += (d2 - date(y2, 1, 1)).days / dib2
        return total


class ActActICMA(DayCount):
    """ACT/ACT ICMA: yf = days / (f * R); R = actual days of the reference
    coupon period (ref_start -> ref_end); f = frequency."""

    name = "ACT/ACT ICMA"

    def year_fraction(self, d1: date, d2: date, **ctx) -> float:
        f = ctx.get("frequency")
        if f not in _FREQS:
            raise ValueError(
                f"ACT/ACT ICMA requires frequency in {list(_FREQS)}, got {f!r}"
            )
        ref_start, ref_end = ctx.get("ref_start"), ctx.get("ref_end")
        if not (isinstance(ref_start, date) and isinstance(ref_end, date)):
            raise ValueError(
                "ACT/ACT ICMA requires ctx['ref_start'] and ctx['ref_end'] (dates)"
            )
        R = actual_days(ref_start, ref_end)
        if R <= 0:
            raise ValueError("ICMA reference period must span positive days")
        return actual_days(d1, d2) / (f * R)


# ------------------------------------------------------------- built-ins
register(Act360())
register(Act365Fixed())
register(Thirty360Bond())
register(Thirty360Eurobond())
register(Thirty360ISDA())
register(ActActISDA())
register(ActActICMA())
