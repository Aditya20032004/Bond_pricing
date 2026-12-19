"""Instrument-type registry (Phase 5c).

Built-ins map names to factory(**params) -> Instrument with the amortization
scheme pinned; zero_coupon forces coupon_rate to 0.0 and rejects a nonzero
coupon; amortizing_custom requires principal_fractions.  Registry semantics
follow src/yubi_bond/daycount.py (register / unregister / get / list);
built-ins cannot be unregistered and unknown names raise KeyError.
"""
from datetime import date

import pytest

from yubi_bond.instruments import (
    get,
    list_instrument_types,
    register,
    unregister,
)
from yubi_bond.model import Instrument

BUILTINS = {"fixed_rate", "zero_coupon", "amortizing_equal", "amortizing_custom"}
_DATES = dict(issue_date=date(2024, 1, 15), maturity_date=date(2027, 1, 15))


def test_builtin_types_listed():
    assert set(list_instrument_types()) == BUILTINS


def test_unknown_type_raises():
    with pytest.raises(KeyError):
        get("swaption")


def test_fixed_rate_builds_bullet():
    inst = get("fixed_rate")(face=100.0, coupon_rate=0.06, frequency=2, **_DATES)
    assert isinstance(inst, Instrument)
    assert inst.amortization == "bullet"
    assert inst.coupon_rate == 0.06


def test_zero_coupon_forces_zero_and_rejects_nonzero():
    # explicit zero coupon builds a bullet bond
    inst = get("zero_coupon")(face=100.0, coupon_rate=0.0, frequency=2, **_DATES)
    assert isinstance(inst, Instrument)
    assert inst.coupon_rate == 0.0
    assert inst.amortization == "bullet"
    # omitted coupon_rate defaults to the forced 0.0
    inst2 = get("zero_coupon")(face=100.0, frequency=2, **_DATES)
    assert inst2.coupon_rate == 0.0
    # a nonzero coupon_rate is rejected outright (never silently zeroed)
    with pytest.raises(ValueError):
        get("zero_coupon")(face=100.0, coupon_rate=0.05, frequency=2, **_DATES)


def test_amortizing_equal_builds_equal_scheme():
    inst = get("amortizing_equal")(face=100.0, coupon_rate=0.06, frequency=2, **_DATES)
    assert inst.amortization == "equal"


def test_amortizing_custom_requires_fractions():
    base = dict(face=100.0, coupon_rate=0.06, frequency=2, **_DATES)
    with pytest.raises(ValueError):
        get("amortizing_custom")(**base)                         # missing
    with pytest.raises(ValueError):
        get("amortizing_custom")(principal_fractions=(), **base)  # empty
    inst = get("amortizing_custom")(principal_fractions=(0.5, 0.5), **base)
    assert inst.amortization == "custom"
    assert inst.principal_fractions == (0.5, 0.5)


def test_builtin_cannot_be_unregistered():
    for name in sorted(BUILTINS):
        with pytest.raises(ValueError):
            unregister(name)
    # the failed attempts changed nothing
    assert set(list_instrument_types()) == BUILTINS


@pytest.fixture
def par_step():
    """Register a custom type and unregister it on teardown, so the global
    registry stays clean for other tests."""

    def par_step_factory(**params):
        return Instrument(amortization="bullet", **params)

    register("par_step", par_step_factory)
    yield par_step_factory
    unregister("par_step")


def test_registry_custom(par_step):
    assert "par_step" in list_instrument_types()
    assert get("par_step") is par_step
    with pytest.raises(ValueError):
        register("", lambda **params: None)      # empty name
    with pytest.raises(ValueError):
        register("not_callable", 42)             # factory must be callable


def test_registry_clean_after_custom():
    # runs after test_registry_custom's fixture teardown: registry is clean
    assert "par_step" not in list_instrument_types()