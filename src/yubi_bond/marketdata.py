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

Each loader has a text-based twin — parse_bonds_text, parse_quotes_text,
parse_curve_text (content, fmt, source_name) — so uploads never touch the
filesystem; the file loaders read the source and call them, so behavior and
messages are identical by construction.  parse_quotes_text also takes as_of
and max_age_days, the staleness reference its caller supplies.

Every rate field must carry a unit tag in {"decimal", "percent", "bps"}
(missing/unknown -> SchemaError); conversion is exact Decimal scaling, never
binary-float arithmetic.  Empty values raise SchemaError for required fields;
optional columns express absence by being empty.  join_quotes: unknown bond_id
-> SchemaError (referential integrity); two quotes for one bond on the same
date -> DuplicateKeyError.

Row schemas and validators live in marketdata_rows.py (code split, behavior
identical); raw reading and field parsers live in marketdata_io.py.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .errors import DuplicateKeyError, SchemaError
from .marketdata_io import check_extension, read_source_text, rows_from_text
from .marketdata_rows import (
    CurveNode,  # re-export: public API home is this module
    Quote,      # re-export
    _bond_pairs,
    _curve_nodes,
    _quote_list,
)

__all__ = [
    "CurveNode",
    "Quote",
    "join_quotes",
    "load_bonds",
    "load_curve",
    "load_quotes",
    "parse_bonds_text",
    "parse_curve_text",
    "parse_quotes_text",
]


# --------------------------------------------------------------------------- #
# Loaders (file) and their text twins (WEBAPP.md section 2)
# --------------------------------------------------------------------------- #
def load_bonds(path: Any) -> List[Tuple[str, Any]]:
    """Load static bond data; return (bond_id, Instrument) pairs.

    Duplicate bond_id raises DuplicateKeyError naming both rows.  Unknown
    instrument types raise SchemaError listing the registered types; any other
    registry rejection (bad frequency, face <= 0, zero_coupon with a nonzero
    coupon, ...) is wrapped into SchemaError with file name + row label.
    """
    p = Path(path)
    name = p.name
    fmt = check_extension(p)
    return parse_bonds_text(read_source_text(p, fmt, name), fmt, name)


def parse_bonds_text(content: str, fmt: str,
                     source_name: str) -> List[Tuple[str, Any]]:
    """load_bonds on in-memory text; identical validation and messages."""
    rows = rows_from_text(content, fmt, source_name)
    if not rows:
        raise SchemaError(f"{source_name}: no data rows")
    return _bond_pairs(rows, source_name, fmt == "csv")


def load_quotes(path: Any, as_of: date, max_age_days: int = 5) -> List[Quote]:
    """Load quotes; every quote is checked against the caller-supplied as_of.

    The loader never reads the clock.  Quote dated after as_of -> SchemaError;
    age > max_age_days -> StaleDataError (age == max_age_days is fresh).
    """
    p = Path(path)
    name = p.name
    fmt = check_extension(p)
    return parse_quotes_text(read_source_text(p, fmt, name), fmt, name,
                             as_of, max_age_days)


def parse_quotes_text(content: str, fmt: str, source_name: str,
                      as_of: date, max_age_days: int = 5) -> List[Quote]:
    """load_quotes on in-memory text; identical validation and messages.

    WEBAPP.md section 2 documents (content, fmt, source_name); quotes also need
    the caller-supplied as_of reference (the file loader receives it the same
    way), so it follows those three parameters.  The clock is never read.
    """
    rows = rows_from_text(content, fmt, source_name)
    if not rows:
        raise SchemaError(f"{source_name}: no data rows")
    return _quote_list(rows, source_name, fmt == "csv", as_of, max_age_days)


def load_curve(path: Any) -> List[CurveNode]:
    """Load a zero curve; at least 2 nodes, tenor_years > 0 and strictly
    increasing (duplicate tenor -> DuplicateKeyError; any other decrease ->
    SchemaError)."""
    p = Path(path)
    name = p.name
    fmt = check_extension(p)
    return parse_curve_text(read_source_text(p, fmt, name), fmt, name)


def parse_curve_text(content: str, fmt: str, source_name: str) -> List[CurveNode]:
    """load_curve on in-memory text; identical validation and messages."""
    rows = rows_from_text(content, fmt, source_name)
    if len(rows) < 2:
        raise SchemaError(
            f"{source_name}: curve requires at least 2 nodes, got {len(rows)}"
        )
    return _curve_nodes(rows, source_name, fmt == "csv")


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