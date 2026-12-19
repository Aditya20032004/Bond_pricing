"""Yield conventions (Phase 5c): quoted-yield <-> street-yield conversions.

The engine prices in the STREET yield y_s: the annual yield compounded at
the coupon frequency f (CONVENTIONS §3; this is what price/solve_yield use
internally).  A YieldConvention converts a quoted annual yield to and from
y_s via ``to_street(y, f)`` / ``from_street(y_s, f)``.

Built-ins:
    "street"             y_s = y                         (identity)
    "effective_annual"   y_s = f * ((1 + y)**(1/f) - 1)  valid for y > -1
    "continuous"         y_s = f * (exp(y/f) - 1)

Registry semantics follow src/yubi_bond/daycount.py (register / unregister /
get / list); per the Phase 5c decisions built-ins cannot be unregistered and
unknown names raise KeyError (the day-count pattern's typed miss).  Domain
and non-finite inputs (NaN/inf) raise PricingError -- a bad quote must never
turn into a wrong number silently.

`frequency` is taken as given (it comes from a validated Instrument); the
decisions scope domain validation to the yield itself, so f is not re-checked
here.
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod

from .errors import PricingError


class YieldConvention(ABC):
    """Converts a quoted annual yield to/from the street periodic yield.

    Subclasses set ``name`` and implement ``to_street`` / ``from_street``.
    Both directions must be exact inverses within the documented tolerance
    (the suite pins round-trips at 1e-12), and non-finite input (NaN/inf) or
    out-of-domain input must raise PricingError.
    """

    name: str = ""

    @abstractmethod
    def to_street(self, y: float, f: int) -> float:
        """Quoted annual yield -> street yield at coupon frequency f."""

    @abstractmethod
    def from_street(self, y_s: float, f: int) -> float:
        """Street yield at coupon frequency f -> quoted annual yield."""


def _require_finite(value: float, label: str) -> None:
    """NaN / inf raise a typed error (Phase 5c decision)."""
    if not math.isfinite(value):
        raise PricingError(f"{label} must be finite, got {value!r}")


class Street(YieldConvention):
    """The street yield itself -- identity in both directions."""

    name = "street"

    def to_street(self, y: float, f: int) -> float:
        _require_finite(y, "yield")
        return y

    def from_street(self, y_s: float, f: int) -> float:
        _require_finite(y_s, "street yield")
        return y_s


class EffectiveAnnual(YieldConvention):
    """Annually compounded effective annual yield.

    y_s = f * ((1 + y)**(1/f) - 1), valid for y > -1 (the base 1 + y must be
    positive for the real root to exist).  Inverse: y = (1 + y_s/f)**f - 1,
    which exists iff 1 + y_s/f > 0.
    """

    name = "effective_annual"

    def to_street(self, y: float, f: int) -> float:
        _require_finite(y, "yield")
        if y <= -1.0:
            raise PricingError(f"effective_annual requires yield > -1, got {y!r}")
        return f * ((1.0 + y) ** (1.0 / f) - 1.0)

    def from_street(self, y_s: float, f: int) -> float:
        _require_finite(y_s, "street yield")
        base = 1.0 + y_s / f
        if base <= 0.0:
            raise PricingError(
                f"effective_annual requires street yield > -{f} "
                f"(1 + y_s/f must be > 0), got street yield {y_s!r}"
            )
        return base**f - 1.0


class Continuous(YieldConvention):
    """Continuously compounded annual yield.

    y_s = f * (exp(y/f) - 1).  Inverse: y = f * log(1 + y_s/f), which exists
    iff 1 + y_s/f > 0.  exp overflow is a float-domain failure -> PricingError,
    never a silent inf.
    """

    name = "continuous"

    def to_street(self, y: float, f: int) -> float:
        _require_finite(y, "yield")
        try:
            return f * (math.exp(y / f) - 1.0)
        except OverflowError as exc:
            raise PricingError(
                f"continuous: exp(y/f) overflows for yield {y!r} at f={f}"
            ) from exc

    def from_street(self, y_s: float, f: int) -> float:
        _require_finite(y_s, "street yield")
        base = 1.0 + y_s / f
        if base <= 0.0:
            raise PricingError(
                f"continuous requires street yield > -{f} "
                f"(1 + y_s/f must be > 0), got street yield {y_s!r}"
            )
        return f * math.log(base)


# --------------------------------------------------------------------------- #
# Registry (same pattern as src/yubi_bond/daycount.py; see module docstring)
# --------------------------------------------------------------------------- #
_YIELD_REGISTRY: dict[str, YieldConvention] = {}

_BUILTINS = ("street", "effective_annual", "continuous")


def register(conv: YieldConvention) -> None:
    """Add a convention.  Raises ValueError on an invalid object, a missing or
    empty name, or a duplicate name.  Built-in names cannot be shadowed."""
    if not isinstance(conv, YieldConvention):
        raise ValueError(f"not a YieldConvention: {conv!r}")
    if not conv.name:
        raise ValueError("a yield convention must define a non-empty 'name'")
    if conv.name in _YIELD_REGISTRY:
        raise ValueError(f"duplicate yield convention name {conv.name!r}")
    _YIELD_REGISTRY[conv.name] = conv


def unregister(name: str) -> None:
    """Remove a custom convention by name.

    Built-in names CANNOT be unregistered (Phase 5c decision); removing an
    unknown name raises KeyError.
    """
    if name in _BUILTINS:
        raise ValueError(
            f"built-in yield convention {name!r} cannot be unregistered"
        )
    del _YIELD_REGISTRY[name]  # KeyError for unknown names (day-count pattern)


def get(name: str) -> YieldConvention:
    """Look up a convention by name; unknown raises KeyError (typed miss)."""
    try:
        return _YIELD_REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown yield convention {name!r}; "
            f"registered: {list_yield_conventions()}"
        ) from None


def list_yield_conventions() -> list[str]:
    """Names of all registered conventions, built-ins first."""
    return list(_BUILTINS) + sorted(
        n for n in _YIELD_REGISTRY if n not in _BUILTINS
    )


for _conv in (Street(), EffectiveAnnual(), Continuous()):
    register(_conv)