"""Market-data ingestion with strict validation (Phase 5d, stdlib only).

Three loaders, each accepting a CSV or JSON file chosen by extension:

- load_bonds(path) -> (bond_id, Instrument) pairs (Instrument has no id field;
  join_quotes needs the ids).  Built via the instrument-type registry; the
  optional ``amortization`` column is NOT passed to the factory (factories pin
  the scheme) — the built scheme must equal the column, catching mislabeled
  files instead of ignoring them.
- load_quotes(path, as_of, max_age_days) -> list of Quote.  as_of is PASSED IN
  by the caller; the loader never reads the clock.  Older than max_age_days vs
  as_of -> StaleDataError; dated after as_of -> SchemaError.  Exactly one of
  price / yield; yield carries its unit tag.
- load_curve(path) -> list of CurveNode.  >= 2 nodes, tenor_years > 0 strictly
  increasing; duplicate tenor -> DuplicateKeyError, other decrease -> SchemaError.

Every rate field must carry a unit tag in {"decimal", "percent", "bps"}
(missing/unknown -> SchemaError); conversion is exact Decimal scaling, never
binary-float arithmetic.  Empty values raise SchemaError for required fields;
optional columns express absence by being empty.  join_quotes: unknown bond_id
-> SchemaError (referential integrity); two quotes for one bond on the same
date -> DuplicateKeyError.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
    check_extension,
    read_rows,
)

# --------------------------------------------------------------------------- #
# Records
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


# --------------------------------------------------------------------------- #
# Loaders
# --------------------------------------------------------------------------- #
def load_bonds(path: Any) -> List[Tuple[str, Any]]:
    """Load static bond data; return (bond_id, Instrument) pairs.

    Duplicate bond_id raises DuplicateKeyError naming both rows.  Unknown
    instrument types raise SchemaError listing the registered types; any other
    registry rejection (bad frequency, face <= 0, zero_coupon with a nonzero
    coupon, ...) is wrapped into SchemaError with file name + row label.
    """
    name = Path(path).name
    rows = read_rows(path)
    if not rows:
        raise SchemaError(f"{name}: no data rows")
    is_csv = check_extension(path) == "csv"
    allowed = set(_BOND_REQUIRED) | set(_BOND_OPTIONAL)
    if is_csv:  # header-level structure check; the header is row 1
        _reject_unknown(name, "row 1", list(rows[0][1].keys()), allowed)
        _reject_missing(name, "row 1", list(rows[0][1].keys()), set(_BOND_REQUIRED))
    out: List[Tuple[str, Any]] = []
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


def load_quotes(path: Any, as_of: date, max_age_days: int = 5) -> List[Quote]:
    """Load quotes; every quote is checked against the caller-supplied as_of.

    The loader never reads the clock.  Quote dated after as_of -> SchemaError;
    age > max_age_days -> StaleDataError (age == max_age_days is fresh).
    """
    name = Path(path).name
    rows = read_rows(path)
    if not rows:
        raise SchemaError(f"{name}: no data rows")
    is_csv = check_extension(path) == "csv"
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


def load_curve(path: Any) -> List[CurveNode]:
    """Load a zero curve; at least 2 nodes, tenor_years > 0 and strictly
    increasing (duplicate tenor -> DuplicateKeyError; any other decrease ->
    SchemaError)."""
    name = Path(path).name
    rows = read_rows(path)
    if len(rows) < 2:
        raise SchemaError(f"{name}: curve requires at least 2 nodes, got {len(rows)}")
    is_csv = check_extension(path) == "csv"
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


# --------------------------------------------------------------------------- #
# Join
# --------------------------------------------------------------------------- #
def join_quotes(bonds: List[Tuple[str, Any]],
                quotes: List[Quote]) -> List[Tuple[Any, Quote]]:
    """Inner-join loaded bonds and quotes; return (Instrument, Quote) pairs in
    quote-file order.

    Stated error classes (Phase 5d brief): a quote whose bond_id is unknown ->
    SchemaError (referential integrity); a bond with two quotes on the same
    date -> DuplicateKeyError.  Bonds loaded by load_bonds cannot contain
    duplicate ids, so no check is repeated here.
    """
    by_id = {bond_id: inst for bond_id, inst in bonds}
    seen_dates: Dict[str, set] = {}
    pairs: List[Tuple[Any, Quote]] = []
    for q in quotes:
        inst = by_id.get(q.bond_id)
        if inst is None:
            raise SchemaError(
                f"quote for unknown bond_id {q.bond_id!r} (no such bond loaded)"
            )
        dates = seen_dates.setdefault(q.bond_id, set())
        if q.quote_date in dates:
            raise DuplicateKeyError(
                f"bond {q.bond_id!r} has two quotes dated {q.quote_date.isoformat()}"
            )
        dates.add(q.quote_date)
        pairs.append((inst, q))
    return pairs