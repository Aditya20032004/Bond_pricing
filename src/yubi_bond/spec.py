"""Bond-spec parser family moved out of cli.py (WEBAPP.md sections 1 and 2).

The CLI's spec parsing lives here so the web layer can reuse it verbatim:
same functions, same semantics, no second format.  ``tests/test_spec.py`` is
the behavioural contract (imported from the moved module, byte-identical
behavior).

Functions (moved UNCHANGED from cli.py):
    CLIInputError        invalid user input (exit code 2 in the CLI)
    _parse_date          date.fromisoformat with a one-line CLI error
    _build_instrument    spec dict -> Instrument via the type registry
    _settlement          --settle flag or spec 'settlement_date'
    _yield_convention    optional 'yield_convention' (default "street")
    _yield_val           --yield flag or spec 'yield', must be finite
    _target_price        --price flag or spec 'price', finite and > 0
    start_yield          optional spec 'yield' as the solver start guess

The CLI keeps importing and re-exporting these names from here, so its
behaviour is unchanged.

WEBAPP.md section 2 addition: the optional "rate_unit" field ("decimal",
"percent", "bps"; default "decimal") scales coupon_rate and yield with the
SAME exact Decimal scaling the market-data loaders use (marketdata_io._SCALE).
CLI flag paths (--yield, --price) are untouched: flags carry no unit.
"""
from __future__ import annotations

import argparse
import math
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .instruments import get as get_instrument_type, list_instrument_types
# same exact scaling as the market-data loaders (WEBAPP.md section 2)
from .marketdata_io import _SCALE
from .model import Instrument
from .yields import get as get_yield_convention, list_yield_conventions


class CLIInputError(Exception):
    """Invalid user input; maps to exit code 2."""


# --------------------------------------------------------------------------- #
# Error / input helpers
# --------------------------------------------------------------------------- #
def _parse_date(s: Any) -> date:
    if isinstance(s, date):
        return s
    try:
        return date.fromisoformat(str(s))
    except (ValueError, TypeError) as e:
        raise CLIInputError(f"invalid date {s!r}: {e}") from e


def _rate_value(raw: Any, unit: str, field: str) -> float:
    """Scale a rate by rate_unit with exact Decimal math (WEBAPP.md section 2).

    "decimal" passes through, "percent" divides by 100, "bps" by 10000 -- the
    same _SCALE table the market-data loaders use, so a 5 percent coupon typed
    as 5 with rate_unit "percent" becomes exactly Decimal("5")/100 = 0.05 and
    never a binary-float artifact.  Unknown units and non-numeric values are
    invalid input.
    """
    if unit not in _SCALE:
        raise CLIInputError(f"unknown rate_unit {unit!r}; registered: {sorted(_SCALE)}")
    try:
        value = Decimal(str(raw)) / _SCALE[unit]
    except (InvalidOperation, TypeError, ValueError) as e:
        raise CLIInputError(f"invalid {field} {raw!r}: {e}") from e
    out = float(value)
    if not math.isfinite(out):
        raise CLIInputError(f"{field} must be finite, got {raw!r}")
    return out


def _build_instrument(spec: dict) -> Instrument:
    """Build an Instrument from a JSON spec dict; bad fields -> CLIInputError.

    Optional "type" selects the instrument-type factory (default
    "fixed_rate"); the factory pins the amortization scheme and, for
    "zero_coupon", forces coupon_rate to 0.0 (rejecting a nonzero value).
    Optional "principal_fractions" feeds "amortizing_custom".
    """
    type_name = str(spec.get("type", "fixed_rate"))
    rate_unit = str(spec.get("rate_unit", "decimal"))
    try:
        factory = get_instrument_type(type_name)
    except KeyError:
        raise CLIInputError(
            f"unknown instrument type {type_name!r}; "
            f"registered: {list_instrument_types()}"
        ) from None
    try:
        params = {
            "face": float(spec["face"]),
            # rate_unit applies here and to 'yield' (WEBAPP.md section 2); a
            # missing coupon_rate still reports "missing required field" first.
            "coupon_rate": _rate_value(spec["coupon_rate"], rate_unit, "coupon_rate"),
            "issue_date": _parse_date(spec["issue_date"]),
            "maturity_date": _parse_date(spec["maturity_date"]),
            "frequency": int(spec.get("frequency", 4)),
            "stub_front": str(spec.get("stub_front", "short")),
            "stub_back": str(spec.get("stub_back", "short")),
            "eom": bool(spec.get("eom", False)),
            "first_coupon_date": (
                _parse_date(spec["first_coupon_date"])
                if spec.get("first_coupon_date")
                else None
            ),
            "day_count": str(spec.get("day_count", "30/360")),
            "calendar": str(spec.get("calendar", "weekends-only")),
            "bd_convention": str(spec.get("bd_convention", "Following")),
        }
        if spec.get("principal_fractions"):
            params["principal_fractions"] = tuple(
                float(x) for x in spec["principal_fractions"]
            )
        return factory(**params)
    except KeyError as e:
        raise CLIInputError(f"missing required field: {e}") from e
    except (ValueError, TypeError) as e:
        raise CLIInputError(f"invalid instrument spec: {e}") from e


def _settlement(spec: dict, args: argparse.Namespace) -> date:
    val = getattr(args, "settle", None)
    if val:
        return _parse_date(val)
    if "settlement_date" in spec:
        return _parse_date(spec["settlement_date"])
    raise CLIInputError(
        "settlement date required (use --settle or spec 'settlement_date')"
    )


def _yield_convention(spec: dict) -> str:
    """Optional spec field 'yield_convention' (default "street").

    Unknown names raise CLIInputError (exit 2) listing the registered
    conventions -- a registry miss is invalid input, not an internal error.
    """
    conv = str(spec.get("yield_convention", "street"))
    try:
        get_yield_convention(conv)
    except KeyError:
        raise CLIInputError(
            f"unknown yield convention {conv!r}; "
            f"registered: {list_yield_conventions()}"
        ) from None
    return conv


def _yield_val(spec: dict, args: argparse.Namespace) -> float:
    val = getattr(args, "yield_", None)
    if val is not None:
        y = float(val)  # CLI flag carries no unit
    elif "yield" in spec:
        y = _rate_value(spec["yield"], str(spec.get("rate_unit", "decimal")), "yield")
    else:
        raise CLIInputError("yield required (use --yield or spec 'yield')")
    if not math.isfinite(y):
        raise CLIInputError(f"yield must be finite, got {y!r}")
    return y


def start_yield(spec: dict) -> float:
    """Optional spec 'yield' as the solver start guess (WEBAPP.md section 3).

    rate_unit-aware like every other rate; absent means 0.0 (the CLI's
    default start).  The --yield flag never reaches here (flags carry no unit).
    """
    if "yield" not in spec:
        return 0.0
    return _rate_value(spec["yield"], str(spec.get("rate_unit", "decimal")), "yield")


def _target_price(spec: dict, args: argparse.Namespace) -> float:
    val = getattr(args, "price", None)
    if val is not None:
        t = float(val)
    elif "price" in spec:
        t = float(spec["price"])
    else:
        raise CLIInputError("target price required (use --price or spec 'price')")
    if not math.isfinite(t) or t <= 0.0:
        raise CLIInputError(
            f"target price must be finite and > 0, got {t!r}"
        )
    return t