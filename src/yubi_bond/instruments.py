"""Instrument-type registry (Phase 5c): name -> factory(**params) -> Instrument.

Built-ins:
    "fixed_rate"        bullet bond (the default; amortization "bullet")
    "zero_coupon"       bullet bond with coupon_rate forced to 0.0; a nonzero
                        coupon_rate in params is REJECTED (a zero-coupon label
                        with a live coupon would price wrong silently)
    "amortizing_equal"  amortization "equal" (equal principal repayment)
    "amortizing_custom" amortization "custom"; requires principal_fractions

The factories pin the amortization scheme; everything else passes through to
Instrument, whose validation is unchanged (bad fields still raise ValueError /
TypeError -> the CLI maps them to exit 2).  Registry semantics follow
src/yubi_bond/daycount.py: register / unregister / get / list; built-ins
cannot be unregistered and unknown names raise KeyError (the typed miss).
"""
from __future__ import annotations

from typing import Callable

from .model import Instrument

Factory = Callable[..., Instrument]

_INSTRUMENT_REGISTRY: dict[str, Factory] = {}

_BUILTINS = (
    "fixed_rate",
    "zero_coupon",
    "amortizing_equal",
    "amortizing_custom",
)


def _fixed_rate(**params) -> Instrument:
    """Bullet bond -- the default type; amortization pinned to "bullet"."""
    return Instrument(amortization="bullet", **params)


def _zero_coupon(**params) -> Instrument:
    """Bullet bond with coupon_rate forced to 0.0.

    A nonzero coupon_rate is rejected outright (Phase 5c decision) -- never
    silently zeroed, which would mislabel the instrument.
    """
    rate = params.pop("coupon_rate", 0.0)
    if rate != 0.0:
        raise ValueError(f"zero_coupon requires coupon_rate == 0.0, got {rate!r}")
    return Instrument(amortization="bullet", coupon_rate=0.0, **params)


def _amortizing_equal(**params) -> Instrument:
    """Equal-principal amortization; amortization pinned to "equal"."""
    return Instrument(amortization="equal", **params)


def _amortizing_custom(**params) -> Instrument:
    """Custom-fraction amortization; principal_fractions is required."""
    fractions = params.get("principal_fractions")
    if fractions is None or not isinstance(fractions, (list, tuple)):
        raise ValueError(
            "amortizing_custom requires principal_fractions "
            f"(list or tuple), got {fractions!r}"
        )
    if len(fractions) == 0:
        raise ValueError(
            "amortizing_custom requires a non-empty principal_fractions"
        )
    return Instrument(amortization="custom", **params)


# --------------------------------------------------------------------------- #
# Registry (same pattern as src/yubi_bond/daycount.py; see module docstring)
# --------------------------------------------------------------------------- #
def register(name: str, factory: Factory) -> None:
    """Add an instrument type.  Raises ValueError on an empty name, a
    non-callable factory, or a duplicate name.  Built-in names cannot be
    shadowed."""
    if not name:
        raise ValueError("an instrument type must have a non-empty name")
    if not callable(factory):
        raise ValueError(f"factory for {name!r} must be callable, got {factory!r}")
    if name in _INSTRUMENT_REGISTRY:
        raise ValueError(f"duplicate instrument type name {name!r}")
    _INSTRUMENT_REGISTRY[name] = factory


def unregister(name: str) -> None:
    """Remove a custom type by name.

    Built-in names CANNOT be unregistered (Phase 5c decision); removing an
    unknown name raises KeyError.
    """
    if name in _BUILTINS:
        raise ValueError(f"built-in instrument type {name!r} cannot be unregistered")
    del _INSTRUMENT_REGISTRY[name]  # KeyError for unknown names (day-count pattern)


def get(name: str) -> Factory:
    """Look up a factory by name; unknown raises KeyError (typed miss)."""
    try:
        return _INSTRUMENT_REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown instrument type {name!r}; "
            f"registered: {list_instrument_types()}"
        ) from None


def list_instrument_types() -> list[str]:
    """Names of all registered types, built-ins first."""
    return list(_BUILTINS) + sorted(
        n for n in _INSTRUMENT_REGISTRY if n not in _BUILTINS
    )


for _name, _factory in (
    ("fixed_rate", _fixed_rate),
    ("zero_coupon", _zero_coupon),
    ("amortizing_equal", _amortizing_equal),
    ("amortizing_custom", _amortizing_custom),
):
    register(_name, _factory)