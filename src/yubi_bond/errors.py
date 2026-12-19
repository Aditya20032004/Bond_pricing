"""Typed exceptions for the yubi_bond library.

Pricing and solver code must never fail silently with a wrong number:
invalid inputs raise these typed errors, and a solver that cannot
converge returns an explicit failure result (see ``yubi_bond.solver``).
"""
from __future__ import annotations


class YubiError(Exception):
    """Base class for all yubi_bond errors."""


class ScheduleError(YubiError):
    """The schedule cannot be built for this instrument (bad dates/grid)."""


class CalendarCoverageError(YubiError):
    """A date falls outside a calendar's supported year range."""


class PricingError(YubiError):
    """Pricing is undefined for these inputs (bad settle date, non-finite or
    too-negative yield, settlement outside the tradeable window)."""


class SolverError(YubiError):
    """Invalid inputs to the yield solver (non-finite price/yield, etc.)."""


class MarketDataError(YubiError):
    """Base class for market-data ingestion errors (Phase 5d).

    Subclasses: SchemaError (structure/values), DuplicateKeyError (repeated
    keys), StaleDataError (quote older than allowed age vs the caller-supplied
    as-of date), NonFiniteError (NaN/inf in numeric fields).  Every message
    carries the file name and the row number (CSV, header counted as row 1)
    or the JSON path (rows[i]).  Inherits YubiError so the CLI reports them
    as one ``error: <message>`` line with exit code 2.
    """


class SchemaError(MarketDataError):
    """The file's structure or a value violates the ingestion schema."""


class DuplicateKeyError(MarketDataError):
    """A key that must be unique (bond_id, curve tenor) appears twice."""


class StaleDataError(MarketDataError):
    """A quote is older than max_age_days relative to the caller's as_of date."""


class NonFiniteError(MarketDataError):
    """A numeric field parsed to NaN/inf (including float overflow)."""
