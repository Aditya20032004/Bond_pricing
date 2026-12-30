"""Contract tests for src/yubi_bond/spec.py (WEBAPP.md section 2).

The CLI spec parser family (_parse_date, _build_instrument, _settlement,
_yield_convention, _yield_val, _target_price, CLIInputError) moved UNCHANGED
from cli.py into spec.py; the CLI must keep importing and re-exporting them
so existing behavior is identical.
"""
from __future__ import annotations

import argparse
from datetime import date

import pytest

from yubi_bond import cli
from yubi_bond.instruments import list_instrument_types
from yubi_bond.spec import (
    CLIInputError,
    _build_instrument,
    _parse_date,
    _settlement,
    _target_price,
    _yield_convention,
    _yield_val,
)
from yubi_bond.yields import list_yield_conventions

BASE_SPEC = {
    "type": "fixed_rate",
    "face": 100.0,
    "coupon_rate": 0.05,
    "issue_date": "2025-01-15",
    "maturity_date": "2030-01-15",
    "frequency": 2,
    "day_count": "30/360",
    "calendar": "US",
}


def test_cli_reexports_the_moved_parser_names():
    # The CLI keeps working through re-exports; identity must be exact.
    assert cli.CLIInputError is CLIInputError
    assert cli._build_instrument is _build_instrument
    assert cli._parse_date is _parse_date
    assert cli._settlement is _settlement
    assert cli._yield_convention is _yield_convention
    assert cli._yield_val is _yield_val
    assert cli._target_price is _target_price


def test_parse_date_accepts_iso_string_and_date_object():
    assert _parse_date("2025-01-15") == date(2025, 1, 15)
    d = date(2024, 2, 29)
    assert _parse_date(d) is d


def test_parse_date_rejects_garbage_with_cli_input_error():
    with pytest.raises(CLIInputError) as excinfo:
        _parse_date("2025-13-01")
    assert "invalid date" in str(excinfo.value)


def test_build_instrument_builds_from_plain_spec():
    inst = _build_instrument(dict(BASE_SPEC))
    assert inst.face == 100.0
    assert inst.coupon_rate == 0.05
    assert inst.frequency == 2
    assert inst.issue_date == date(2025, 1, 15)
    assert inst.maturity_date == date(2030, 1, 15)
    assert inst.day_count == "30/360"
    assert inst.calendar == "US"


def test_build_instrument_defaults_match_cli_defaults():
    inst = _build_instrument({
        "face": 100.0,
        "coupon_rate": 0.05,
        "issue_date": "2025-01-15",
        "maturity_date": "2030-01-15",
    })
    assert inst.frequency == 4  # CLI default
    assert inst.day_count == "30/360"
    assert inst.calendar == "weekends-only"
    assert inst.bd_convention == "Following"
    assert inst.stub_front == "short"
    assert inst.stub_back == "short"


def test_build_instrument_unknown_type_lists_registered_types():
    with pytest.raises(CLIInputError) as excinfo:
        _build_instrument({**BASE_SPEC, "type": "bogus"})
    message = str(excinfo.value)
    assert "unknown instrument type" in message
    for name in list_instrument_types():
        assert name in message


def test_build_instrument_missing_required_field_names_it():
    spec = dict(BASE_SPEC)
    del spec["face"]
    with pytest.raises(CLIInputError) as excinfo:
        _build_instrument(spec)
    assert "missing required field" in str(excinfo.value)
    assert "face" in str(excinfo.value)


def test_settlement_prefers_args_then_spec_field():
    args = argparse.Namespace(settle="2027-06-15")
    spec = {**BASE_SPEC, "settlement_date": "2020-01-15"}
    assert _settlement(spec, args) == date(2027, 6, 15)
    assert _settlement(spec, argparse.Namespace()) == date(2020, 1, 15)


def test_settlement_missing_raises_with_guidance():
    with pytest.raises(CLIInputError) as excinfo:
        _settlement(dict(BASE_SPEC), argparse.Namespace())
    assert "settlement date required" in str(excinfo.value)


def test_yield_convention_unknown_lists_registered_conventions():
    with pytest.raises(CLIInputError) as excinfo:
        _yield_convention({**BASE_SPEC, "yield_convention": "bogus"})
    message = str(excinfo.value)
    assert "unknown yield convention" in message
    for name in list_yield_conventions():
        assert name in message


def test_yield_val_prefers_flag_then_spec_and_rejects_non_finite():
    args = argparse.Namespace(yield_=0.07)
    assert _yield_val({**BASE_SPEC, "yield": 0.05}, args) == 0.07
    assert _yield_val({**BASE_SPEC, "yield": 0.05}, argparse.Namespace()) == 0.05
    with pytest.raises(CLIInputError) as excinfo:
        _yield_val(dict(BASE_SPEC), argparse.Namespace(yield_=float("nan")))
    assert "must be finite" in str(excinfo.value)
    with pytest.raises(CLIInputError):
        _yield_val(dict(BASE_SPEC), argparse.Namespace())


def test_target_price_requires_finite_positive():
    args = argparse.Namespace(price=98.0)
    assert _target_price(dict(BASE_SPEC), args) == 98.0
    for bad in (-5.0, 0.0, float("nan"), float("inf")):
        with pytest.raises(CLIInputError):
            _target_price({**BASE_SPEC, "price": bad}, argparse.Namespace())
    with pytest.raises(CLIInputError) as excinfo:
        _target_price(dict(BASE_SPEC), argparse.Namespace())
    assert "target price required" in str(excinfo.value)