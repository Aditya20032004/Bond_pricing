"""Row-level validation for the market-data loaders (WEBAPP.md section 2).

Schema constants, the validated row records (Quote, CurveNode — re-exported by
marketdata.py as the public API) and the per-row validators shared by the file
loaders and their text twins.  Every message carries the source name and the
row label (``row N`` / ``rows[i]``) exactly as the loaders have always reported
them; the split moves code, not behavior.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional

from .errors import DuplicateKeyError, SchemaError, StaleDataError
from .instruments import get as get_instrument_factory, list_instrument_types
from .marketdata_io import (
    Row,
    _bool,
    _decimal,
    _int,
    _iso_date,
    _rate,
    _reject_missing,
    _reject_unknown,
    _text,
    _to_float,
)


# --------------------------------------------------------------------------- #
# Records (public API re-exported by marketdata.py)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Quote:
    """One market quote.  File columns are ``price`` / ``yield``; the field is
    ``yield_`` because ``yield`` is a reserved word."""

    bond_id: str
    quote_date: date
    price: Optional[float] = None
    yield_: Optional[float] = None  # decimal-converted


@dataclass(frozen=True)
class CurveNode:
    """One zero-curve node; zero_rate is decimal-converted."""

    tenor_years: float
    zero_rate: float

# --------------------------------------------------------------------------- #
# Schema constants
# --------------------------------------------------------------------------- #
_BOND_REQUIRED = (
    "bond_id", "type", "face", "coupon_rate", "rate_unit", "frequency",
    "day_count", "issue_date", "maturity_date", "calendar",
    "business_day_convention", "eom",
)
_BOND_OPTIONAL = ("amortization",)
_QUOTE_REQUIRED = ("bond_id", "quote_date")
_QUOTE_ALLOWED = ("bond_id", "quote_date", "price", "yield", "yield_unit")
_CURVE_COLUMNS = ("tenor_years", "zero_rate", "rate_unit")


def _bond_pairs(rows: List[Row], name: str, is_csv: bool) -> List[Any]:
    allowed = set(_BOND_REQUIRED) | set(_BOND_OPTIONAL)
    if is_csv:  # header-level structure check; the header is row 1
        _reject_unknown(name, "row 1", list(rows[0][1].keys()), allowed)
        _reject_missing(name, "row 1", list(rows[0][1].keys()), set(_BOND_REQUIRED))
    out: List[Any] = []
    first_seen: Dict[str, str] = {}
    for label, row in rows:
        if not is_csv:
            _reject_unknown(name, label, list(row.keys()), allowed)
            _reject_missing(name, label, list(row.keys()), set(_BOND_REQUIRED))
        bond_id = _text(row.get("bond_id"), name, label, "bond_id")
        if bond_id in first_seen:
            raise DuplicateKeyError(
                f"{name}: {label}: duplicate bond_id {bond_id!r} "
                f"(first seen at {first_seen[bond_id]})"
            )
        first_seen[bond_id] = label
        type_name = _text(row.get("type"), name, label, "type")
        try:
            factory = get_instrument_factory(type_name)
        except KeyError:
            raise SchemaError(
                f"{name}: {label}: unknown instrument type {type_name!r}; "
                f"registered: {list_instrument_types()}"
            ) from None
        params = {
            "face": _to_float(_decimal(row.get("face"), name, label, "face"),
                              name, label, "face"),
            "coupon_rate": _rate(row.get("coupon_rate"), row.get("rate_unit"),
                                 name, label, "coupon_rate"),
            "issue_date": _iso_date(row.get("issue_date"), name, label, "issue_date"),
            "maturity_date": _iso_date(row.get("maturity_date"), name, label,
                                       "maturity_date"),
            "frequency": _int(row.get("frequency"), name, label, "frequency"),
            "day_count": _text(row.get("day_count"), name, label, "day_count"),
            "calendar": _text(row.get("calendar"), name, label, "calendar"),
            "bd_convention": _text(row.get("business_day_convention"), name, label,
                                   "business_day_convention"),
            "eom": _bool(row.get("eom"), name, label, "eom"),
        }
        try:
            inst = factory(**params)
        except (ValueError, TypeError) as e:
            raise SchemaError(f"{name}: {label}: invalid instrument spec: {e}") from e
        amort = row.get("amortization")
        if amort is not None and str(amort).strip():
            want = _text(amort, name, label, "amortization")
            if inst.amortization != want:
                raise SchemaError(
                    f"{name}: {label}: amortization {want!r} conflicts with type "
                    f"{type_name!r} (pinned scheme {inst.amortization!r})"
                )
        out.append((bond_id, inst))
    return out


def _quote_list(rows: List[Row], name: str, is_csv: bool,
                as_of: date, max_age_days: int) -> List[Quote]:
    if is_csv:
        _reject_unknown(name, "row 1", list(rows[0][1].keys()), set(_QUOTE_ALLOWED))
        _reject_missing(name, "row 1", list(rows[0][1].keys()), set(_QUOTE_REQUIRED))
    out: List[Quote] = []
    for label, row in rows:
        if not is_csv:
            _reject_unknown(name, label, list(row.keys()), set(_QUOTE_ALLOWED))
            _reject_missing(name, label, list(row.keys()), set(_QUOTE_REQUIRED))
        bond_id = _text(row.get("bond_id"), name, label, "bond_id")
        quote_date = _iso_date(row.get("quote_date"), name, label, "quote_date")
        if quote_date > as_of:
            raise SchemaError(
                f"{name}: {label}: quote date {quote_date.isoformat()} is after "
                f"as-of {as_of.isoformat()}"
            )
        age = (as_of - quote_date).days
        if age > max_age_days:
            raise StaleDataError(
                f"{name}: {label}: quote {quote_date.isoformat()} is {age} days old "
                f"(max {max_age_days} relative to as-of {as_of.isoformat()})"
            )
        price_raw, yield_raw, unit_raw = (row.get("price"), row.get("yield"),
                                          row.get("yield_unit"))
        has_price, has_yield, has_unit = (_has_value(price_raw),
                                          _has_value(yield_raw),
                                          _has_value(unit_raw))
        if has_price and has_yield:
            raise SchemaError(
                f"{name}: {label}: exactly one of price or yield is required, "
                f"both given"
            )
        if not has_price and not has_yield:
            raise SchemaError(
                f"{name}: {label}: exactly one of price or yield is required, "
                f"neither given"
            )
        if has_yield and not has_unit:
            raise SchemaError(
                f"{name}: {label}: yield requires yield_unit "
                f"(one of decimal/percent/bps)"
            )
        if has_unit and not has_yield:
            raise SchemaError(f"{name}: {label}: yield_unit given without yield")
        price = (_to_float(_decimal(price_raw, name, label, "price"),
                           name, label, "price") if has_price else None)
        yield_ = _rate(yield_raw, unit_raw, name, label, "yield") if has_yield else None
        out.append(Quote(bond_id=bond_id, quote_date=quote_date,
                         price=price, yield_=yield_))
    return out


def _has_value(raw: Any) -> bool:
    """True when an optional quote column carries data (CSV '' / JSON null or
    missing = absent)."""
    if raw is None:
        return False
    if isinstance(raw, str):
        return bool(raw.strip())
    return True


def _curve_nodes(rows: List[Row], name: str, is_csv: bool) -> List[CurveNode]:
    if is_csv:
        _reject_unknown(name, "row 1", list(rows[0][1].keys()), set(_CURVE_COLUMNS))
        _reject_missing(name, "row 1", list(rows[0][1].keys()), set(_CURVE_COLUMNS))
    out: List[CurveNode] = []
    seen: Dict[float, str] = {}
    prev: Optional[float] = None
    for label, row in rows:
        if not is_csv:
            _reject_unknown(name, label, list(row.keys()), set(_CURVE_COLUMNS))
            _reject_missing(name, label, list(row.keys()), set(_CURVE_COLUMNS))
        tenor = _to_float(_decimal(row.get("tenor_years"), name, label, "tenor_years"),
                          name, label, "tenor_years")
        if tenor <= 0:
            raise SchemaError(
                f"{name}: {label}: tenor_years must be > 0, got {tenor!r}"
            )
        if tenor in seen:
            raise DuplicateKeyError(
                f"{name}: {label}: duplicate tenor_years {tenor!r} "
                f"(first seen at {seen[tenor]})"
            )
        if prev is not None and tenor < prev:
            raise SchemaError(
                f"{name}: {label}: tenor_years must be strictly increasing "
                f"({tenor!r} follows {prev!r})"
            )
        seen[tenor] = label
        prev = tenor
        zero_rate = _rate(row.get("zero_rate"), row.get("rate_unit"),
                          name, label, "zero_rate")
        out.append(CurveNode(tenor_years=tenor, zero_rate=zero_rate))
    return out