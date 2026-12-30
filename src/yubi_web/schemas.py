"""Request parsing and response payload builders (WEBAPP.md sections 2, 3).

Bodies are parsed here exactly once, strictly: a JSON object, with non-finite
literals rejected before any engine call (section 4: 422).  Responses are
plain dicts of JSON numbers/strings -- Decimals travel as strings per
CONVENTIONS -- serialized by json_response with allow_nan=False so NaN or
infinity can never be emitted (section 3).
"""
from __future__ import annotations

import json
import math
from typing import Any, NoReturn, Optional

from fastapi import Response

from yubi_bond.errors import NonFiniteError
from yubi_bond.report import _batch_output_sha256
from yubi_bond.spec import CLIInputError

#: Section 5 request limits; mirrored by GET /api/meta.
MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_BATCH_BONDS = 10000  # W2 endpoints
MAX_CORPUS_N = 20000  # W2 endpoints
REQUEST_LIMITS = {
    "max_body_bytes": MAX_BODY_BYTES,
    "max_batch_bonds": MAX_BATCH_BONDS,
    "max_corpus_n": MAX_CORPUS_N,
}


def _reject_nonfinite(name: str) -> NoReturn:
    raise NonFiniteError(f"non-finite number in request body: {name}")


def parse_body_bytes(raw: bytes) -> dict:
    """Strict JSON-object parse -- the only place request bodies are decoded.

    NaN / Infinity literals (python-extended JSON) are rejected here, before
    any engine call; anything that is not a JSON object is invalid input.
    """
    if not raw.strip():
        raise CLIInputError("request body must be a JSON object")
    try:
        data = json.loads(raw, parse_constant=_reject_nonfinite)
    except NonFiniteError:
        raise
    except ValueError as e:  # JSONDecodeError and decode errors
        raise CLIInputError(f"invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise CLIInputError("request body must be a JSON object")
    return data


def json_response(payload: Any, status_code: int = 200) -> Response:
    """Serialize deterministically (sorted keys) and refuse NaN/infinity."""
    body = json.dumps(payload, sort_keys=True, allow_nan=False)
    return Response(content=body, media_type="application/json", status_code=status_code)


# --------------------------------------------------------------------------- #
# Typed field readers for flat body keys (strict; 422 on anything else)
# --------------------------------------------------------------------------- #
def int_field(
    spec: dict, key: str, *, default: Any = None,
    minimum: Optional[int] = None, maximum: Optional[int] = None,
) -> int:
    """Integer body field; integral floats (JSON 2.0) accepted, bools/strings not.

    A missing key with no default is invalid input ("missing required field").
    """
    if key not in spec:
        if default is None:
            raise CLIInputError(f"missing required field: {key}")
        return default
    raw = spec[key]
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise CLIInputError(f"{key} must be an integer, got {spec[key]!r}")
    if minimum is not None and raw < minimum:
        raise CLIInputError(f"{key} must be >= {minimum}, got {raw}")
    if maximum is not None and raw > maximum:
        raise CLIInputError(f"{key} must be <= {maximum}, got {raw}")
    return raw


def float_field(spec: dict, key: str, *, default: Any = None) -> float:
    """Finite numeric body field; strings and bools are rejected."""
    if key not in spec:
        if default is None:
            raise CLIInputError(f"missing required field: {key}")
        return default
    raw = spec[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise CLIInputError(f"{key} must be a number, got {raw!r}")
    out = float(raw)
    if not math.isfinite(out):
        raise CLIInputError(f"{key} must be finite, got {raw!r}")
    return out


def bool_field(spec: dict, key: str, *, default: bool = True) -> bool:
    raw = spec.get(key, default)
    if not isinstance(raw, bool):
        raise CLIInputError(f"{key} must be a boolean, got {raw!r}")
    return raw


# --------------------------------------------------------------------------- #
# Response payload builders (engine results -> JSON shapes)
# --------------------------------------------------------------------------- #
def price_payload(spec: dict, inst, settle, y: float, pr, flows, splits) -> dict:
    """Section 3 /api/price shape: clean, dirty, accrued, w, flows + echo.

    H5a (WEBAPP.md section 15): every flow carries an additive `coupon` and
    `principal` split -- `splits` holds the (coupon, principal) pair of the
    schedule period that produced each flow, aligned by index with pr.flows.
    coupon + principal == amount bit-exactly; no formula is recomputed here.
    """
    return {
        "bond_id": spec.get("id"),
        "settlement": settle.isoformat(),
        "yield": y,
        "frequency": inst.frequency,
        "day_count": inst.day_count,
        "face": inst.face,
        "coupon_rate": inst.coupon_rate,
        "clean": pr.clean,
        "dirty": pr.dirty,
        "accrued": pr.accrued,
        "accrued_amount": str(pr.accrued_amount),
        "settlement_amount": str(pr.settlement_amount),
        "w": pr.w,
        "in_ex_coupon": flows.in_ex,
        "flows": [
            {"date": d.isoformat(), "amount": a, "exponent": n,
             "coupon": c, "principal": p}
            for (d, a, n), (c, p) in zip(pr.flows, splits)
        ],
    }


def risk_payload(rr) -> dict:
    """Section 3 risk block: exactly the six requested metrics."""
    return {
        "macaulay": rr.macaulay,
        "modified": rr.modified,
        "convexity": rr.convexity,
        "dv01": rr.dv01,
        "effective_duration": rr.effective_duration,
        "elasticity": rr.elasticity,
    }


def yield_payload(spec: dict, settle, target: float, yr) -> dict:
    """Section 3 /api/yield shape: solved yield in the requested convention."""
    return {
        "bond_id": spec.get("id"),
        "settlement": settle.isoformat(),
        "target_price": target,
        "yield": yr.value,
        "converged": bool(yr.converged),
        "method": yr.method,
        "iterations": yr.iterations,
        "residual": yr.residual,
    }


def schedule_payload(spec: dict, periods) -> dict:
    """Section 3 /api/schedule shape: periods straight off build_schedule."""
    return {
        "bond_id": spec.get("id"),
        "periods": [
            {
                "payment_date": p.payment_date.isoformat(),
                "accrual_start": p.accrual_start.isoformat(),
                "accrual_end": p.accrual_end.isoformat(),
                "coupon": p.coupon_amount,
                "principal": p.principal,
                "year_fraction": p.year_fraction,
                "remaining_notional": p.remaining_notional,
            }
            for p in periods
        ],
    }


def curve_rows(pairs) -> list:
    """Section 3 /api/price-yield-curve rows: {yield, dirty, clean}."""
    return [{"yield": y, "dirty": pr.dirty, "clean": pr.clean} for y, pr in pairs]


def price_surface_payload(yields, dates, years_to_maturity, clean, dirty,
                          failed) -> dict:
    """Section 13(b) /api/price-surface shape: axes + grids + failure count.

    Dates are ISO; every cell is the engine's price() result, or null where
    pricing failed (`failed` counts those cells)."""
    return {
        "yields": yields,
        "dates": [d.isoformat() for d in dates],
        "years_to_maturity": years_to_maturity,
        "clean": clean,
        "dirty": dirty,
        "failed": failed,
    }


def batch_payload(rows: list) -> dict:
    """Section 3 /api/batch shape: rows + summary (count, failures, sha256).

    The hash is run.py's canonical batch serialization
    (report._batch_output_sha256), so identical batches hash identically
    across processes -- the same contract make run and /api/corpus-run pin.
    """
    failures = sum(1 for r in rows if r.get("status") == "error")
    return {"rows": rows,
            "summary": {"count": len(rows), "failures": failures,
                        "sha256": _batch_output_sha256(rows)}}


def curve_price_payload(spec, inst, settle, interp, spread, res, flows,
                        terms) -> dict:
    """Section 3 /api/curve-price shape -- exactly cmd_curve_price's payload,
    plus section 13(c)'s curve_flows: the (date, t_years, amount, df, pv) terms
    curve_price sums -- one formula, sum(pv) == dirty."""
    return {
        "bond_id": spec.get("id"),
        "settlement": settle.isoformat(),
        "interp": interp,
        "spread": spread,
        "frequency": inst.frequency,
        "day_count": inst.day_count,
        "face": inst.face,
        "coupon_rate": inst.coupon_rate,
        "clean": res.clean,
        "dirty": res.dirty,
        "accrued": res.accrued,
        "accrued_amount": str(res.accrued_amount),
        "settlement_amount": str(res.settlement_amount),
        "in_ex_coupon": flows.in_ex,
        "flows": [
            {"date": d.isoformat(), "amount": a, "exponent": n}
            for d, a, n in res.flows
        ],
        "curve_flows": [
            {"date": d.isoformat(), "t_years": t, "amount": a, "df": df, "pv": pv}
            for d, t, a, df, pv in terms
        ],
    }


def z_spread_payload(spec, settle, target, interp, yr) -> dict:
    """Section 3 /api/z-spread shape -- exactly cmd_z_spread's payload."""
    return {
        "bond_id": spec.get("id"),
        "settlement": settle.isoformat(),
        "target_dirty": target,
        "interp": interp,
        "spread": yr.value,
        "converged": True,
        "method": yr.method,
        "iterations": yr.iterations,
        "residual": yr.residual,
    }


def ingest_payload(kind: str, fmt: str, source: str, rows: int) -> dict:
    """Section 3 /api/ingest/validate shape: kind/format/source + row count."""
    return {"kind": kind, "format": fmt, "source": source, "rows": rows}