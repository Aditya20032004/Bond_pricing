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
