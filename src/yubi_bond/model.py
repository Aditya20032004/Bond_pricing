"""Minimal validated instrument data (schedule-relevant fields only).

See docs/CONVENTIONS.md section 2 (schedules) and section 8 (MVP scope).
Pricing fields (yield, price) are added in later phases; this dataclass is the
validated home for everything the schedule builder needs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Tuple

from .calendars import (
    FOLLOWING,
    MODIFIED_FOLLOWING,
    PRECEDING,
    UNADJUSTED,
    get_calendar,
)
from .daycount import get as get_daycount

_FREQS = (1, 2, 4, 12)
_STUBS = ("short", "long")
_CONVENTIONS = (UNADJUSTED, FOLLOWING, PRECEDING, MODIFIED_FOLLOWING)
_AMORTIZATIONS = ("bullet", "equal", "custom")


@dataclass(frozen=True)
class Instrument:
    """A bond instrument; all fields validated in __post_init__.

    Notes:
    - stub_front applies to the backward grid (first_coupon_date is None);
      stub_back applies to the forward grid (first_coupon_date given).
      The other stub field is ignored in the respective case.
    - first_coupon_date, when given, is the anchor of the coupon grid
      (C_k = fcd + k*step); it need not itself be a coupon date when it is
      not strictly after issue_date.
    - day_count and calendar must be registered names.
    """

    face: float
    coupon_rate: float
    issue_date: date
    maturity_date: date
    frequency: int = 4
    stub_front: str = "short"
    stub_back: str = "short"
    eom: bool = False
    first_coupon_date: Optional[date] = None
    day_count: str = "30/360"
    calendar: str = "weekends-only"
    bd_convention: str = "Following"
    amortization: str = "bullet"
    principal_fractions: Optional[Tuple[float, ...]] = None

    def __post_init__(self) -> None:
        if not isinstance(self.face, (int, float)) or not self.face > 0:
            raise ValueError(f"face must be a positive number, got {self.face!r}")
        if not isinstance(self.coupon_rate, (int, float)):
            raise ValueError(f"coupon_rate must be a number, got {self.coupon_rate!r}")
        if self.frequency not in _FREQS:
            raise ValueError(f"frequency must be one of {list(_FREQS)}, got {self.frequency!r}")
        if self.stub_front not in _STUBS:
            raise ValueError(f"stub_front must be one of {list(_STUBS)}, got {self.stub_front!r}")
        if self.stub_back not in _STUBS:
            raise ValueError(f"stub_back must be one of {list(_STUBS)}, got {self.stub_back!r}")
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be strictly after issue_date")
        if self.first_coupon_date is not None and not (
            self.issue_date <= self.first_coupon_date <= self.maturity_date
        ):
            raise ValueError(
                "first_coupon_date must lie in [issue_date, maturity_date]"
            )
        if self.bd_convention not in _CONVENTIONS:
            raise ValueError(f"unknown business-day convention: {self.bd_convention!r}")
        try:
            get_daycount(self.day_count)
        except KeyError as exc:
            raise ValueError(f"unknown day count {self.day_count!r}") from exc
        try:
            get_calendar(self.calendar)
        except KeyError as exc:
            raise ValueError(f"unknown calendar {self.calendar!r}") from exc
        if self.amortization not in _AMORTIZATIONS:
            raise ValueError(f"amortization must be one of {list(_AMORTIZATIONS)}, got {self.amortization!r}")
        if self.amortization == "custom":
            if self.principal_fractions is None:
                raise ValueError("principal_fractions required when amortization is 'custom'")
            if not isinstance(self.principal_fractions, tuple):
                raise ValueError(f"principal_fractions must be a tuple, got {type(self.principal_fractions).__name__}")
            for i, frac in enumerate(self.principal_fractions):
                if not isinstance(frac, (int, float)):
                    raise ValueError(f"principal_fractions[{i}] must be a number, got {frac!r}")
                if frac < 0:
                    raise ValueError(f"principal_fractions[{i}] must be >= 0, got {frac}")
            total = sum(self.principal_fractions)
            if abs(total - 1.0) > 1e-12:
                raise ValueError(f"principal_fractions must sum to 1.0 within 1e-12, got {total}")
        else:
            # Pinned Phase 2b decision: bullet and equal carry no fractions.
            if self.principal_fractions:
                raise ValueError(
                    "principal_fractions must be empty when amortization is not 'custom'"
                )
