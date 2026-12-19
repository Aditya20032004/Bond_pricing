"""Yield conventions (Phase 5c): registry, conversions, and integration.

The engine prices in the STREET yield y_s (compounded at frequency f).  A
convention converts a quoted annual yield to/from y_s via to_street /
from_street.  Built-ins: "street" (identity), "effective_annual",
"continuous".  Registry semantics follow src/yubi_bond/daycount.py
(register / unregister / get / list); per the Phase 5c decisions built-ins
cannot be unregistered and unknown names raise KeyError (the day-count
pattern's typed miss).  Domain and non-finite inputs raise PricingError.
"""
import math
from datetime import date

import pytest

from yubi_bond.errors import PricingError
from yubi_bond.model import Instrument
from yubi_bond.pricing import price
from yubi_bond.solver import solve_yield
from yubi_bond.yields import (
    YieldConvention,
    get,
    list_yield_conventions,
    register,
    unregister,
)

FREQUENCIES = (1, 2, 4, 12)
BUILTINS = {"street", "effective_annual", "continuous"}
# Includes negative yields (down to just above the effective_annual domain
# boundary y = -1), zero, and yields above 100%.
YIELD_GRID = [
    -0.99, -0.9, -0.5, -0.25, -0.1, -0.05, -0.01, -0.001,
    0.0, 0.001, 0.01, 0.05, 0.1, 0.25, 0.5, 0.9, 1.0, 2.0,
]

# Mid-period for every f on the 15->15 30/360 grid (probe-verified).
SETTLE = date(2024, 6, 10)


def _bond(f):
    return Instrument(
        face=100.0, coupon_rate=0.06,
        issue_date=date(2024, 1, 15), maturity_date=date(2027, 1, 15),
        frequency=f, day_count="30/360",
    )


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
def test_builtin_conventions_listed():
    assert set(list_yield_conventions()) == BUILTINS


def test_unknown_name_raises():
    with pytest.raises(KeyError):
        get("no_such_convention")


def test_builtin_cannot_be_unregistered():
    for name in sorted(BUILTINS):
        with pytest.raises(ValueError):
            unregister(name)
    # the failed attempts changed nothing
    assert set(list_yield_conventions()) == BUILTINS


@pytest.fixture
def scaled():
    """Register a custom convention and unregister it on teardown, so the
    global registry stays clean for other tests."""

    class Scaled(YieldConvention):
        name = "scaled_custom"

        def to_street(self, y, f):
            return 1.05 * y

        def from_street(self, y_s, f):
            return y_s / 1.05

    conv = Scaled()
    register(conv)
    yield conv
    unregister(conv.name)


def test_registry_custom(scaled):
    assert "scaled_custom" in list_yield_conventions()
    assert get("scaled_custom") is scaled

    class Nameless(YieldConvention):  # concrete, but no name set
        def to_street(self, y, f):
            return y

        def from_street(self, y_s, f):
            return y_s

    with pytest.raises(ValueError):
        register(Nameless())           # missing/empty name
    with pytest.raises(ValueError):
        register(object())             # not a YieldConvention


def test_registry_clean_after_custom():
    # runs after test_registry_custom's fixture teardown: registry is clean
    assert "scaled_custom" not in list_yield_conventions()


# --------------------------------------------------------------------------- #
# Conversions
# --------------------------------------------------------------------------- #
def test_street_convention_is_exact_identity():
    for f in FREQUENCIES:
        for y in YIELD_GRID:
            conv = get("street")
            assert conv.to_street(y, f) == y
            assert conv.from_street(y, f) == y


@pytest.mark.parametrize("name", sorted(BUILTINS))
@pytest.mark.parametrize("f", FREQUENCIES)
@pytest.mark.parametrize("y", YIELD_GRID)
def test_round_trip_to_from_street(name, f, y):
    conv = get(name)
    y_s = conv.to_street(y, f)
    back = conv.from_street(y_s, f)
    assert abs(back - y) <= 1e-12


def test_effective_annual_domain_errors():
    conv = get("effective_annual")
    for f in FREQUENCIES:
        with pytest.raises(PricingError):
            conv.to_street(-1.0, f)        # boundary: valid only for y > -1
        with pytest.raises(PricingError):
            conv.to_street(-1.5, f)
        with pytest.raises(PricingError):
            conv.from_street(-1.0 * f, f)  # street yield == -f -> base 0
        with pytest.raises(PricingError):
            conv.from_street(-2.0 * f, f)


def test_continuous_domain_errors():
    conv = get("continuous")
    for f in FREQUENCIES:
        with pytest.raises(PricingError):
            conv.from_street(-1.0 * f, f)
        with pytest.raises(PricingError):
            conv.from_street(-2.0 * f, f)
    with pytest.raises(PricingError):
        conv.to_street(1e6, 1)             # exp overflow -> typed error, never inf


def test_nan_and_inf_raise_typed_errors():
    bad_values = (float("nan"), float("inf"), float("-inf"))
    for name in sorted(BUILTINS):
        conv = get(name)
        for f in FREQUENCIES:
            for bad in bad_values:
                with pytest.raises(PricingError):
                    conv.to_street(bad, f)
                with pytest.raises(PricingError):
                    conv.from_street(bad, f)


# --------------------------------------------------------------------------- #
# Integration with price / solve_yield
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("f", FREQUENCIES)
def test_equivalent_yields_price_identically(f):
    inst = _bond(f)
    for y_street in (0.06, -0.02):
        base = price(inst, SETTLE, y_street)
        for name in ("effective_annual", "continuous"):
            conv = get(name)
            # Equivalent computed through the convention's from_street, not by hand.
            y_equiv = conv.from_street(y_street, f)
            pr = price(inst, SETTLE, y_equiv, yield_convention=name)
            assert abs(pr.dirty - base.dirty) <= 1e-10
            assert abs(pr.clean - base.clean) <= 1e-10
            # Vacuity guard: quoting the same number WITHOUT the convention is
            # a different street yield and must price far outside tolerance.
            # (effective_annual is mathematically identical to street at f=1,
            # so the guard applies only when the equivalent actually differs.)
            if abs(y_equiv - y_street) > 1e-9:
                raw = price(inst, SETTLE, y_equiv).dirty
                assert abs(raw - base.dirty) > 1e-10


@pytest.mark.parametrize("name", ("effective_annual", "continuous"))
@pytest.mark.parametrize("f", FREQUENCIES)
def test_solve_yield_returns_requested_convention_and_reprices(name, f):
    inst = _bond(f)
    target = price(inst, SETTLE, 0.06).dirty
    res = solve_yield(inst, SETTLE, target, yield_convention=name)
    assert res.converged
    assert res.value is not None
    val = res.value
    # re-pricing through the same convention recovers the target price
    pr = price(inst, SETTLE, val, yield_convention=name)
    assert abs(pr.dirty - target) <= 1e-10
    # the reported yield is the street solution converted through the convention
    ref = solve_yield(inst, SETTLE, target)   # default: street in, street out
    assert math.isclose(val, get(name).from_street(ref.value, f), rel_tol=1e-12)


def test_solve_yield_failure_under_convention_stays_explicit():
    # settle == maturity -> price flat -> indeterminate (probe-verified);
    # the failure result carries value=None and must not be converted.
    inst = _bond(2)
    res = solve_yield(inst, date(2027, 1, 15), 100.0, yield_convention="continuous")
    assert not res.converged
    assert res.value is None


def test_extension_path_register_and_price_under_20_lines():
    """The documented extension path fits in under 20 lines (16 below)."""
    class ScaledDemo(YieldConvention):
        name = "scaled_demo"
        def to_street(self, y, f):
            return 1.05 * y
        def from_street(self, y_s, f):
            return y_s / 1.05
    register(ScaledDemo())
    try:
        inst = Instrument(face=100.0, coupon_rate=0.06, frequency=2,
                          issue_date=date(2024, 1, 15),
                          maturity_date=date(2027, 1, 15), day_count="30/360")
        got = price(inst, SETTLE, 0.05, yield_convention="scaled_demo").dirty
        want = price(inst, SETTLE, 0.05 * 1.05).dirty
        assert math.isclose(got, want, rel_tol=1e-12)
    finally:
        unregister("scaled_demo")