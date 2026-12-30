"""Bond endpoints: /api/price, /api/yield, /api/schedule, /api/price-yield-curve,
/api/price-surface (section 13b).

Handlers are plain `def` (WEBAPP.md section 5): FastAPI runs them in a
threadpool, so heavy engine work never blocks the event loop.  Request bodies
are read from the scope -- BodyLimitMiddleware cached and size-checked them
before any parsing -- so no endpoint accepts a filesystem path and none
writes files.  Every number handed to the engine goes through the spec parser
in yubi_bond.spec (section 2: same JSON the CLI accepts, plus rate_unit).
"""
from __future__ import annotations

import argparse
from datetime import timedelta

from fastapi import APIRouter, Request, Response

from yubi_bond import daycount
from yubi_bond.errors import SolverError, YubiError
from yubi_bond.pricing import price, settle_flows
from yubi_bond.risk import risk
from yubi_bond.schedule import build_schedule
from yubi_bond.solver import solve_yield
from yubi_bond.spec import (
    CLIInputError,
    _build_instrument,
    _settlement,
    _target_price,
    _yield_convention,
    _yield_val,
    start_yield,
)

from . import schemas
from .schemas import bool_field, float_field, int_field, json_response

router = APIRouter(prefix="/api")


def _body(request: Request) -> dict:
    """Strict-parse the cached request body (set by BodyLimitMiddleware)."""
    return schemas.parse_body_bytes(request.scope.get("yubi_body", b""))


def _args(spec: dict) -> argparse.Namespace:
    """Flag-equivalents from the flat body: the CLI's Namespace, web-built.

    ex_coupon_days is the only flag-like field W1 needs; the rest of the
    request lives in the spec dict itself (settlement_date, yield, price...).
    """
    ex = int_field(spec, "ex_coupon_days", default=0)
    return argparse.Namespace(settle=None, yield_=None, price=None, ex_coupon_days=ex)


def _flow_splits(inst, flows):
    """H5a (WEBAPP.md section 15): (coupon, principal) per flow, read from the
    schedule period that produced each flow -- no new formula.

    Mirrors settle_flows' own period range: the first flow's period is the one
    whose accrual_start equals flows.prev (unique; schedule dates strictly
    increase), shifted by one when the previous coupon was excluded (in_ex).
    The engine emits exactly these period amounts, so coupon + principal ==
    amount bit-exactly for every flow.
    """
    periods = build_schedule(inst)
    i = next(k for k, p in enumerate(periods) if p.accrual_start == flows.prev)
    start = i + 1 if flows.in_ex else i
    return [(periods[start + j].coupon_amount, periods[start + j].principal)
            for j in range(len(flows.flows))]


@router.post("/price")
def post_price(request: Request) -> Response:
    """Bond + settlement + yield -> clean/dirty/accrued/w/flows (+ risk)."""
    spec = _body(request)
    args = _args(spec)
    include_risk = bool_field(spec, "include_risk", default=True)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    y = _yield_val(spec, args)
    conv = _yield_convention(spec)
    ex = args.ex_coupon_days
    pr = price(inst, settle, y, ex, yield_convention=conv)
    flows = settle_flows(inst, settle, ex)
    payload = schemas.price_payload(spec, inst, settle, y, pr, flows,
                                    _flow_splits(inst, flows))
    if include_risk:
        payload["risk"] = schemas.risk_payload(risk(inst, settle, y, ex))
    return json_response(payload)


@router.post("/yield")
def post_yield(request: Request) -> Response:
    """Bond + settlement + target price -> the solved yield (section 3).

    A solver failure result is valid input with no solution: section 4 maps
    it to 409 with the solver's own reason in the message.
    """
    spec = _body(request)
    args = _args(spec)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    target = _target_price(spec, args)
    ex = args.ex_coupon_days
    y0 = start_yield(spec)
    conv = _yield_convention(spec)
    yr = solve_yield(inst, settle, target, y0=y0, ex_coupon_days=ex, yield_convention=conv)
    if not yr.converged or yr.value is None:
        raise SolverError(f"yield solve failed: {yr.reason}")
    return json_response(schemas.yield_payload(spec, settle, target, yr))


@router.post("/schedule")
def post_schedule(request: Request) -> Response:
    """Bond -> amortization/coupon periods straight off build_schedule."""
    spec = _body(request)
    inst = _build_instrument(spec)
    periods = build_schedule(inst)
    return json_response(schemas.schedule_payload(spec, periods))


@router.post("/price-yield-curve")
def post_price_yield_curve(request: Request) -> Response:
    """Bond + settlement + yield range -> [{yield, dirty, clean}].

    The grid is lo + (hi - lo) * i / (points - 1), deterministic floats;
    points==1 prices only lo.  Each point is a direct price() call, so the
    numbers equal the engine exactly (section 8).
    """
    spec = _body(request)
    args = _args(spec)
    lo = float_field(spec, "lo")
    hi = float_field(spec, "hi")
    points = int_field(spec, "points", minimum=1, maximum=200)
    if lo > hi:
        raise CLIInputError(f"yield range requires lo <= hi, got lo={lo} hi={hi}")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    conv = _yield_convention(spec)
    ex = args.ex_coupon_days
    pairs = []
    for i in range(points):
        y = lo if points == 1 else lo + (hi - lo) * i / (points - 1)
        pairs.append((y, price(inst, settle, y, ex, yield_convention=conv)))
    return json_response(schemas.curve_rows(pairs))


@router.post("/price-surface")
def post_price_surface(request: Request) -> Response:
    """Bond + settlement + yield range + grid sizes -> the price surface (13b).

    Time axis: n_time dates evenly spaced by day count from settlement to the
    day before maturity; yield axis: n_yield values on lo + (hi - lo) * j /
    (n_yield - 1) -- the /api/price-yield-curve grid.  Settlement must be >=
    issue and < maturity; yield_lo < yield_hi; n_yield and n_time are 2..60.
    Every cell is a direct price() call at the documented defaults (street
    convention, no ex-coupon shift); cells that fail pricing are null and
    counted in `failed`.  Identical requests give byte-identical bodies.
    """
    spec = _body(request)
    args = _args(spec)
    lo = float_field(spec, "yield_lo")
    hi = float_field(spec, "yield_hi")
    if lo >= hi:
        raise CLIInputError(
            f"yield range requires lo < hi, got lo={lo} hi={hi}")
    n_yield = int_field(spec, "n_yield", minimum=2, maximum=60)
    n_time = int_field(spec, "n_time", minimum=2, maximum=60)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    if settle < inst.issue_date:
        raise CLIInputError(
            f"settlement {settle} is before issue {inst.issue_date}")
    if settle >= inst.maturity_date:
        raise CLIInputError(
            f"settlement {settle} is not before maturity {inst.maturity_date}")
    act365f = daycount.get("ACT/365F")
    span_days = (inst.maturity_date - settle).days - 1  # settle .. maturity-1d
    dates = [settle + timedelta(days=round(i * span_days / (n_time - 1)))
             for i in range(n_time)]
    yields = [lo + (hi - lo) * j / (n_yield - 1) for j in range(n_yield)]
    years_to_maturity = [act365f.year_fraction(d, inst.maturity_date)
                         for d in dates]
    clean: list = []
    dirty: list = []
    failed = 0
    for d in dates:
        c_row: list = []
        d_row: list = []
        for y in yields:
            try:
                pr = price(inst, d, y)
            except (CLIInputError, YubiError, ValueError, ArithmeticError):
                c_row.append(None)
                d_row.append(None)
                failed += 1
                continue
            c_row.append(pr.clean)
            d_row.append(pr.dirty)
        clean.append(c_row)
        dirty.append(d_row)
    return json_response(schemas.price_surface_payload(
        yields, dates, years_to_maturity, clean, dirty, failed))