"""Curve-price flow terms (WEBAPP.md section 13(c)).

One home for the per-flow machinery behind curve pricing: curve_price sums
these terms into dirty, and the API's curve_flows field reports them verbatim
-- the pv formula exists here once, so nothing is duplicated.  Split out of
curves.py to keep that module near its ~300-line rule before section 13(c)
grew it.  Standard library only; the curve parameter is duck-typed (anything
with .df(t, interp) and .curve_date), so there is no import cycle with
curves.py.
"""
from __future__ import annotations

from datetime import date
from typing import List, Tuple

from .daycount import get as get_daycount


def curve_items(fl, settle: date, curve, interp: str) -> List[Tuple]:
    """(date, amount, t_from_settlement, df) per flow.  DF is the ratio
    DF(t_cf)/DF(t_settle) on the curve axis; t for the spread exponent is the
    ACT/365F year fraction from settlement."""
    dc = get_daycount("ACT/365F")
    items = []
    if curve.curve_date is None:
        # Settlement anchors the curve axis: DF(t_settle) = DF(0) = 1.
        for d, amount, _n in fl.flows:
            t = dc.year_fraction(settle, d)
            items.append((d, amount, t, curve.df(t, interp)))
    else:
        df_set = curve.df(dc.year_fraction(curve.curve_date, settle), interp)
        for d, amount, _n in fl.flows:
            t = dc.year_fraction(settle, d)
            t_cf = dc.year_fraction(curve.curve_date, d)
            items.append((d, amount, t, curve.df(t_cf, interp) / df_set))
    return items


def flow_terms(items: List[Tuple], spread: float) -> List[Tuple]:
    """(date, t_years, amount, df, pv) per flow -- the section 13(c) shape.

    pv = amount * df * (1 + spread) ** (-t): the curve-price discount formula,
    in exactly one place.  curve_price sums these pvs into dirty, so the API's
    curve_flows and the price share one code path: sum(pv) == dirty.
    """
    return [(d, t, amount, df, amount * df * (1.0 + spread) ** (-t))
            for d, amount, t, df in items]