"""Curve endpoints (WEBAPP.md sections 3 and 6.5): /api/curve-price,
/api/z-spread, /api/curve-discount-factors.

The first two mirror the CLI subcommands exactly: the same ZeroCurve built
from JSON nodes (decimal zero rates), the same interp/spread handling, and
payload shapes identical to cli.cmd_curve_price's and cli.cmd_z_spread's
--format json output.  Solver failure maps to 409 SolverError (section 4);
invalid input is 422.  /api/curve-discount-factors is the W4 addition that
lets the Curves view draw engine-computed discount factors (section 6.5)
without financial math in the frontend (section 0 rule 6).  Plain `def`
handlers (threadpool, section 5); no endpoint writes files or accepts a
filesystem path.

Section 12(a): every curve endpoint accepts EITHER `nodes` OR `curve_text` +
`curve_format` (csv/json), parsed with marketdata.parse_curve_text -- unit
tags honoured server-side, parse errors carrying row coordinates; both or
neither is 422.  The discount-factor response also returns the parsed
`nodes` (zero rates in decimal) and, on the text path with no explicit
`tenors`, defaults to 100 evenly spaced points from 0 to the last node tenor.
"""
from __future__ import annotations

import argparse
import math

from fastapi import APIRouter, Request, Response

from yubi_bond.curves import ZeroCurve, curve_flows, curve_price, solve_z_spread
from yubi_bond.errors import SolverError
from yubi_bond.marketdata import parse_curve_text
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.pricing import settle_flows
from yubi_bond.spec import CLIInputError, _build_instrument, _settlement

from . import schemas
from .schemas import float_field, json_response

router = APIRouter(prefix="/api")

CURVE_FORMATS = ("csv", "json")      # §12a: accepted curve_text formats
TEXT_SOURCE = "curve_text"           # parse_curve_text's source name
DEFAULT_DF_POINTS = 100              # §12a: default grid, 0..last node tenor


def _body(request: Request) -> dict:
    """Strict-parse the cached request body (set by BodyLimitMiddleware)."""
    return schemas.parse_body_bytes(request.scope.get("yubi_body", b""))


def _nodes(body: dict) -> list:
    """Curve nodes from JSON: {tenor_years, zero_rate}, strictly increasing.

    ZeroCurve validates count and monotonicity itself; its PricingError
    becomes 422 through the app's error handlers, same as the CLI.
    """
    raw = body.get("nodes")
    if not isinstance(raw, list):
        raise CLIInputError(
            "nodes must be a JSON array of {tenor_years, zero_rate} objects")
    nodes: list = []
    for i, node in enumerate(raw, 1):
        if not isinstance(node, dict):
            raise CLIInputError(f"curve node {i} must be a JSON object")
        try:
            nodes.append(CurveNode(
                tenor_years=float_field(node, "tenor_years"),
                zero_rate=float_field(node, "zero_rate"),
            ))
        except CLIInputError as e:
            raise CLIInputError(f"curve node {i}: {e}") from e
    return nodes


def _curve_source(body: dict) -> list:
    """Curve nodes from `nodes` OR `curve_text` + `curve_format` (§12a).

    Exactly one source -- both or neither is 422.  The text path runs
    through marketdata.parse_curve_text, the same loader the ingest endpoint
    and the file loaders use, so rate_unit tags are honoured server-side and
    parse errors carry row coordinates (MarketDataError -> 422).  A stray
    `curve_format` next to `nodes` is ignored: the nodes path keeps its
    existing contract.
    """
    has_nodes = "nodes" in body
    has_text = "curve_text" in body
    if has_nodes and has_text:
        raise CLIInputError(
            "provide either nodes or curve_text + curve_format, not both")
    if not has_nodes and not has_text:
        raise CLIInputError(
            "provide either nodes or curve_text + curve_format")
    if has_text:
        fmt = body.get("curve_format")
        if fmt not in CURVE_FORMATS:
            raise CLIInputError(
                f"curve_format must be 'csv' or 'json', got {fmt!r}")
        content = body["curve_text"]
        if not isinstance(content, str):
            raise CLIInputError(
                f"curve_text must be a JSON string, got {content!r}")
        return parse_curve_text(content, fmt, TEXT_SOURCE)
    return _nodes(body)


def _df_tenors(body: dict, curve: ZeroCurve) -> list:
    """Evaluation tenors for the discount-factor points (§12a).

    Resolution order, pinned by the existing W4 tests and the addendum:
    explicit `tenors` when given; otherwise the node tenors -- on the
    `nodes` path the nodes ARE the grid (the pinned W4 behaviour);
    otherwise, the curve_text path with no explicit grid, 100 evenly spaced
    points from 0 to the last node tenor (numpy.linspace semantics: the
    endpoint is exact).
    """
    if "tenors" in body:
        raw = body["tenors"]
        if not isinstance(raw, list):
            raise CLIInputError("tenors must be a JSON array of numbers")
        tenors: list = []
        for i, item in enumerate(raw, 1):
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise CLIInputError(f"tenor {i} must be a number, got {item!r}")
            value = float(item)
            if not math.isfinite(value) or value < 0.0:
                raise CLIInputError(
                    f"tenor {i} must be finite and >= 0, got {value!r}")
            tenors.append(value)
        return tenors
    if "nodes" in body:
        return [node.tenor_years for node in curve.nodes]
    last = curve.nodes[-1].tenor_years
    step = last / (DEFAULT_DF_POINTS - 1)
    grid = [step * i for i in range(DEFAULT_DF_POINTS)]
    grid[-1] = last
    return grid


def _interp(body: dict) -> str:
    interp = body.get("interp", "linear_zero")
    if not isinstance(interp, str):
        raise CLIInputError(f"interp must be a string, got {interp!r}")
    return interp


@router.post("/curve-price")
def post_curve_price(request: Request) -> Response:
    """POST /api/curve-price: bond spec + nodes + interp + spread (section 3).

    Settlement comes from the spec body (settlement_date), like /api/price;
    there is no separate flag.  The response is cmd_curve_price's payload:
    price-shaped scalars plus flows and echo fields.  Section 13(c):
    `curve_flows` reports the per-flow terms curve_price sums -- sum(pv) == dirty.
    """
    body = _body(request)
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(body)
    settle = _settlement(body, args)
    interp = _interp(body)
    spread = float_field(body, "spread", default=0.0)
    curve = ZeroCurve(_curve_source(body))
    res = curve_price(inst, settle, curve, interp=interp, spread=spread)
    flows = settle_flows(inst, settle)
    terms = curve_flows(inst, settle, curve, interp=interp, spread=spread)
    return json_response(
        schemas.curve_price_payload(body, inst, settle, interp, spread, res,
                                    flows, terms))


@router.post("/z-spread")
def post_z_spread(request: Request) -> Response:
    """POST /api/z-spread: solve the additive spread hitting target_dirty.

    A non-finite or missing target is 422 (float_field); a valid target the
    solver cannot reach is 409 SolverError (section 4), exactly like the CLI.
    """
    body = _body(request)
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(body)
    settle = _settlement(body, args)
    target = float_field(body, "target_dirty")
    interp = _interp(body)
    yr = solve_z_spread(inst, settle, ZeroCurve(_curve_source(body)), target,
                        interp=interp)
    if not yr.converged or yr.value is None:
        raise SolverError(f"z-spread solve failed: {yr.reason}")
    return json_response(
        schemas.z_spread_payload(body, settle, target, interp, yr))


@router.post("/curve-discount-factors")
def post_curve_discount_factors(request: Request) -> Response:
    """POST /api/curve-discount-factors: engine-computed DFs (§6.5, §12a).

    Section 6.5 needs a discount-factor chart and section 0 rule 6 forbids
    financial math in the frontend, so the engine exposes them here (W4
    addition, AI_AUDIT_LOG.md).  Values are ZeroCurve.df(t, interp) at the
    evaluation tenors -- exact engine output, no recomputation anywhere
    else.  The curve source is `nodes` or `curve_text` + `curve_format`
    (§12a); evaluation tenors resolve per §12a: explicit `tenors`, else the
    node tenors (the nodes path's pinned W4 behaviour), else -- on the text
    path -- 100 evenly spaced points from 0 to the last node tenor.  The
    response also returns the parsed `nodes` (zero rates in decimal).
    Invalid source, text, tenors or interp map to 422 through the same
    handlers as /api/curve-price; deterministic bytes on every call.
    """
    body = _body(request)
    interp = _interp(body)
    curve = ZeroCurve(_curve_source(body))
    points = [
        {"tenor_years": t, "discount_factor": curve.df(t, interp)}
        for t in _df_tenors(body, curve)
    ]
    return json_response({
        "points": points,
        "nodes": [{"tenor_years": node.tenor_years,
                   "zero_rate": node.zero_rate} for node in curve.nodes],
    })