"""Raw reading and field validation for the market-data loaders (Phase 5d).

This module turns a .csv or .json file into validated Python values:

- read_rows(path) -> [(label, row), ...] where label is the error coordinate
  required by every MarketDataError message:
    CSV:  ``row N`` — 1-based file line number, header counted as row 1 (so
          the first data row is row 2).
    JSON: ``rows[i]`` — 0-based index into the top-level array of row objects.
- rows_from_text(content, fmt, source_name) gives the same rows for in-memory
  text (web uploads never touch the filesystem); read_source_text(p, fmt, name)
  reads a file to text so the loaders can feed those entry points.
- Field parsers (_text, _decimal, _rate, _iso_date, _bool, _int, ...) raise
  SchemaError / NonFiniteError with file name + label in every message.

JSON rows are parsed with an object_pairs_hook returning key/value pair
lists, so duplicate object keys are detected exactly per row (the default
hook would silently collapse them).  Row objects must be flat: a nested JSON
object arrives as a pair list and is rejected by the parsers.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, List, Tuple

from .errors import NonFiniteError, SchemaError

Row = Tuple[str, dict]

_UNITS = ("decimal", "percent", "bps")
_SCALE = {"decimal": Decimal(1), "percent": Decimal(100), "bps": Decimal(10000)}
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check_extension(path: Any) -> str:
    """Return "csv" or "json" for the file extension; anything else raises
    SchemaError naming the file."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix == ".json":
        return "json"
    raise SchemaError(
        f"{p.name}: unsupported file extension {p.suffix!r} (expected .csv or .json)"
    )


def read_rows(path: Any) -> List[Row]:
    """Read a CSV or JSON file (chosen by extension) into [(label, row), ...].

    Empty files raise SchemaError.  A file with a header but no data rows
    returns an empty list; the loaders decide what that means for them.
    """
    p = Path(path)
    fmt = check_extension(p)
    if fmt == "csv":
        return _read_csv(p)
    return _read_json(p)


def rows_from_text(content: str, fmt: str, source_name: str) -> List[Row]:
    """Rows from in-memory text (WEBAPP.md section 2): uploads never touch
    the filesystem.  Same labels and messages as read_rows() on a file with
    the same content; ``fmt`` is "csv" or "json"."""
    if fmt == "csv":
        lines = list(csv.reader(io.StringIO(content, newline="")))
        return _rows_from_csv_lines(lines, source_name)
    if fmt == "json":
        return _rows_from_json_text(content, source_name)
    raise SchemaError(
        f"{source_name}: unsupported format {fmt!r} (expected 'csv' or 'json')"
    )


def read_source_text(p: Path, fmt: str, name: str) -> str:
    """Read a source file to text for the parse_*_text entry points.

    CSV keeps newline='' (no translation — exactly what the old csv reader
    saw); JSON uses read_text as before.  OSError -> 'cannot read file'.
    """
    try:
        if fmt == "csv":
            with open(p, newline="", encoding="utf-8") as f:
                return f.read()
        return p.read_text(encoding="utf-8")
    except OSError as e:
        raise SchemaError(f"{name}: cannot read file: {e}") from e


def _read_csv(p: Path) -> List[Row]:
    name = p.name
    try:
        with open(p, newline="", encoding="utf-8") as f:
            lines = list(csv.reader(f))
    except OSError as e:
        raise SchemaError(f"{name}: cannot read file: {e}") from e
    return _rows_from_csv_lines(lines, name)


def _rows_from_csv_lines(lines: List[List[str]], name: str) -> List[Row]:
    if not lines or all(not row for row in lines):
        raise SchemaError(f"{name}: empty file")
    header = [h.strip() for h in lines[0]]
    seen: set = set()
    for h in header:
        if h in seen:
            raise SchemaError(f"{name}: row 1: duplicate column name {h!r}")
        seen.add(h)
    rows: List[Row] = []
    for idx, raw in enumerate(lines[1:]):
        if not any(cell.strip() for cell in raw):
            continue  # blank line: skipped; file-line numbering still holds
        if len(raw) != len(header):
            raise SchemaError(
                f"{name}: row {idx + 2}: expected {len(header)} columns, got {len(raw)}"
            )
        rows.append((f"row {idx + 2}", dict(zip(header, raw))))
    return rows


def _read_json(p: Path) -> List[Row]:
    name = p.name
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise SchemaError(f"{name}: cannot read file: {e}") from e
    return _rows_from_json_text(text, name)


def _rows_from_json_text(text: str, name: str) -> List[Row]:
    if not text.strip():
        raise SchemaError(f"{name}: empty file")
    try:
        root = json.loads(text, object_pairs_hook=lambda pairs: pairs)
    except json.JSONDecodeError as e:
        raise SchemaError(f"{name}: invalid JSON: {e}") from e
    if not isinstance(root, list):
        raise SchemaError(f"{name}: root must be a JSON array of row objects")
    if root and any(isinstance(p, tuple) for p in root):
        # the hook returned pair tuples: the root itself was a JSON object
        raise SchemaError(f"{name}: root must be a JSON array of row objects")
    rows: List[Row] = []
    for i, pairs in enumerate(root):
        if not isinstance(pairs, list) or any(
            not (isinstance(p, (list, tuple)) and len(p) == 2) for p in pairs
        ):
            raise SchemaError(f"{name}: rows[{i}] must be a JSON object")
        seen: set = set()
        for key, _ in pairs:
            if key in seen:
                raise SchemaError(f"{name}: rows[{i}]: duplicate JSON key {key!r}")
            seen.add(key)
        rows.append((f"rows[{i}]", dict(pairs)))
    return rows


# --------------------------------------------------------------------------- #
# Field parsers — every message carries the file name and the row label.
# Class split (stated per the Phase 5d brief): text that does not parse as a
# number -> SchemaError; a value that parses but is non-finite (NaN, Infinity,
# or float overflow such as 1e400) -> NonFiniteError.
# --------------------------------------------------------------------------- #
def _reject_unknown(name: str, label: str, keys, allowed) -> None:
    extra = [k for k in keys if k not in allowed]
    if extra:
        raise SchemaError(
            f"{name}: {label}: unknown field(s) {extra}; allowed: {sorted(allowed)}"
        )


def _reject_missing(name: str, label: str, keys, required) -> None:
    miss = [k for k in required if k not in keys]
    if miss:
        raise SchemaError(f"{name}: {label}: missing required field(s) {miss}")


def _text(raw: Any, name: str, label: str, field: str) -> str:
    if raw is None:
        raise SchemaError(f"{name}: {label}: empty value for {field}")
    if not isinstance(raw, str):
        raise SchemaError(
            f"{name}: {label}: {field} must be text, got {type(raw).__name__}"
        )
    s = raw.strip()
    if not s:
        raise SchemaError(f"{name}: {label}: empty value for {field}")
    return s


def _decimal(raw: Any, name: str, label: str, field: str) -> Decimal:
    """Parse a numeric field to a finite Decimal (bad text -> SchemaError;
    NaN/Infinity -> NonFiniteError)."""
    if raw is None:
        raise SchemaError(f"{name}: {label}: empty value for {field}")
    if isinstance(raw, bool):
        raise SchemaError(f"{name}: {label}: {field} must be numeric, got a boolean")
    if isinstance(raw, (int, float)):
        d = Decimal(str(raw))
    elif isinstance(raw, str):
        s = raw.strip()
        if not s:
            raise SchemaError(f"{name}: {label}: empty value for {field}")
        try:
            d = Decimal(s)
        except InvalidOperation:
            raise SchemaError(
                f"{name}: {label}: {field} is non-numeric text {raw!r}"
            ) from None
    else:
        raise SchemaError(
            f"{name}: {label}: {field} must be numeric, got {type(raw).__name__}"
        )
    if not d.is_finite():
        raise NonFiniteError(f"{name}: {label}: {field} is non-finite ({raw!r})")
    return d


def _to_float(d: Decimal, name: str, label: str, field: str) -> float:
    v = float(d)
    if not math.isfinite(v):  # e.g. magnitude 1e400: finite Decimal, inf float
        raise NonFiniteError(
            f"{name}: {label}: {field} overflows to non-finite ({d!r})"
        )
    return v


def _unit(raw: Any, name: str, label: str, field: str) -> str:
    """Validate a rate-unit tag; missing or unknown -> SchemaError."""
    if not isinstance(raw, str):
        raise SchemaError(
            f"{name}: {label}: missing rate unit tag for {field} "
            f"(one of {list(_UNITS)})"
        )
    tag = raw.strip().lower()
    if not tag:
        raise SchemaError(
            f"{name}: {label}: missing rate unit tag for {field} "
            f"(one of {list(_UNITS)})"
        )
    if tag not in _UNITS:
        raise SchemaError(
            f"{name}: {label}: unknown rate unit {raw!r} for {field} "
            f"(one of {list(_UNITS)})"
        )
    return tag


def _rate(raw: Any, unit_raw: Any, name: str, label: str, field: str) -> float:
    """Convert a tagged rate to a decimal float by exact Decimal scaling."""
    tag = _unit(unit_raw, name, label, field)
    d = _decimal(raw, name, label, field)
    return _to_float(d / _SCALE[tag], name, label, field)


def _iso_date(raw: Any, name: str, label: str, field: str) -> date:
    s = _text(raw, name, label, field)
    if not _DATE_RE.fullmatch(s):
        raise SchemaError(
            f"{name}: {label}: {field} must be ISO YYYY-MM-DD, got {raw!r}"
        )
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise SchemaError(
            f"{name}: {label}: {field} is not a real calendar date ({raw!r})"
        ) from None


def _bool(raw: Any, name: str, label: str, field: str) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("true", "false"):
            return s == "true"
    raise SchemaError(f"{name}: {label}: {field} must be true/false, got {raw!r}")


def _int(raw: Any, name: str, label: str, field: str) -> int:
    if isinstance(raw, bool):
        raise SchemaError(f"{name}: {label}: {field} must be an integer")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if not raw.is_integer():
            raise SchemaError(
                f"{name}: {label}: {field} must be an integer, got {raw!r}"
            )
        return int(raw)
    s = _text(raw, name, label, field)
    try:
        return int(s)
    except ValueError:
        raise SchemaError(
            f"{name}: {label}: {field} must be an integer, got {raw!r}"
        ) from None