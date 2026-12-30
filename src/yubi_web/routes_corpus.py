"""F1 addendum endpoints (WEBAPP.md section 11): /api/corpus-bonds,
/api/curve-price-batch, /api/sample-curve.

The corpus endpoints regenerate the seeded corpus statelessly -- nothing is
stored server-side -- and price only what the response needs: corpus-bonds
prices just the requested page through routes_batch._price_item (the exact
/api/batch code path); curve-price-batch prices the whole corpus because its
summary covers it, and returns the requested page.  Row shapes, the summary
hash interpretation and the pinned nuances are recorded in AI_AUDIT_LOG.md
and pinned by tests/web/test_corpus_endpoints.py.  Plain `def` handlers
(section 5 threadpool); no endpoint writes files or accepts a filesystem
path -- sample-curve reads a fixed repo path, never the request.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from fastapi import APIRouter, Request, Response

from yubi_bond import daycount
from yubi_bond.corpus import DEFAULT_SEED, generate
from yubi_bond.curves import (
    ZeroCurve,
    _check_interp,
    curve_price,
    solve_z_spread,
)
from yubi_bond.errors import PricingError, YubiError
from yubi_bond.report import _batch_output_sha256
from yubi_bond.spec import CLIInputError
from yubi_bond.yields import get as get_yield_convention

from . import corpus_stats, schemas
from .routes_batch import _price_item
from .routes_curves import _curve_source, _interp
from .schemas import float_field, int_field, json_response

router = APIRouter(prefix="/api")

#: Section-11 cap for the curve-batch corpus (n <= 5000).  Deliberately not
#: part of schemas.REQUEST_LIMITS: /api/meta pins the section-5 limit dict.
MAX_CURVE_CORPUS_N = 5000

#: Fixed repository path for the sample curve -- never taken from the request.
SAMPLE_CURVE_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "sample" / "curve.csv"
)


def _body(request: Request) -> dict:
    """Strict-parse the cached request body (set by BodyLimitMiddleware)."""
    return schemas.parse_body_bytes(request.scope.get("yubi_body", b""))


def _corpus_params(body: dict, max_n: int):
    """Section-11 corpus parameters: n, seed, amortizing_share, offset, limit.

    Every range is enforced here (422 on anything outside), so both corpus
    endpoints share one validation path; the caps are n <= max_n, offset >= 0
    and limit 1..200 per the addendum.
    """
    n = int_field(body, "n", default=1000, minimum=1, maximum=max_n)
    seed = int_field(body, "seed", default=DEFAULT_SEED)
    share = float_field(body, "amortizing_share", default=0.0)
    if not 0.0 <= share <= 1.0:
        raise CLIInputError(
            f"amortizing_share must be in [0, 1], got {share!r}")
    offset = int_field(body, "offset", default=0, minimum=0)
    limit = int_field(body, "limit", default=50, minimum=1, maximum=200)
    return n, seed, share, offset, limit


def _failed_curve_row(spec: dict, reason: str) -> dict:
    """Failed curve-batch row: the bond + nulled price fields + reason."""
    row = dict(spec)
    row.update({"status": "failed", "reason": reason,
                "curve_dirty": None, "curve_clean": None, "accrued": None,
                "yield_dirty": None, "diff": None,
                "maturity_years": None, "z_spread": None})
    return row


@router.post("/corpus-bonds")
def post_corpus_bonds(request: Request) -> Response:
    """POST /api/corpus-bonds: paged view of the regenerated seeded corpus.

    Stateless (section 11): generate() runs per request, nothing is stored.
    Each row is the bond in the CLI batch item format -- settlement_date and
    yield included, so the row can be sent unchanged to any other endpoint --
    plus status/reason and dirty/clean/accrued.  Only the requested page is
    priced, through _price_item: the same code path as /api/batch.  Note the
    pinned nuance: the spec path does not consume the corpus "amortization"
    field (run.py's _build passes it to Instrument directly), so an
    amortizing-labeled row prices exactly as a direct /api/batch call does.
    """
    body = _body(request)
    n, seed, share, offset, limit = _corpus_params(body, schemas.MAX_CORPUS_N)
    corpus = generate(n, seed, share)
    args = argparse.Namespace(settle=None, yield_=None, ex_coupon_days=0)
    rows: list = []
    for spec in corpus[offset:offset + limit]:  # only the page is priced
        row = dict(spec)
        ok, err = _price_item(spec, args)
        if ok is None:
            row.update({"status": "failed", "reason": err,
                        "dirty": None, "clean": None, "accrued": None})
        else:
            pr = ok["pr"]
            row.update({"status": "ok", "reason": None,
                        "dirty": pr.dirty, "clean": pr.clean,
                        "accrued": pr.accrued})
        rows.append(row)
    return json_response({"total": len(corpus), "offset": offset,
                          "limit": limit, "rows": rows})


@router.post("/curve-price-batch")
def post_curve_price_batch(request: Request) -> Response:
    """POST /api/curve-price-batch: corpus priced on a zero curve.

    Section 11: same corpus parameters as /api/corpus-bonds except n <= 5000,
    plus nodes/interp/spread.  The summary covers the WHOLE corpus -- count,
    failures and the SHA-256 of run.py's canonical serialization over
    run.py-shaped rows carrying the curve prices -- while rows are the
    requested page (curve_dirty, curve_clean, accrued, yield_dirty and their
    difference).  Curve-level request errors (bad nodes, unknown interp,
    spread <= -1) answer 422 before any pricing happens; per-bond failures
    become failed rows exactly like /api/batch.  `diff` is the plain
    difference of two engine outputs that section 11 asks for -- the only
    arithmetic in this module.

    Section 12(b): rows also carry maturity_years (ACT/365F settlement ->
    maturity, via the day-count module) and z_spread (solve_z_spread against
    the row's yield-priced dirty price; a failed solve -> z_spread null +
    reason + status "failed").  The response gains summary.z_spread /
    summary.price_diff, histogram (30 equal-width bins), series (ALL ok
    bonds, not just the page) and buckets -- statistics computed here and
    in corpus_stats, never in the frontend.

    Section 13(a): `series` gains parallel arrays aligned with the ok `id`s --
    ytm_eff (each ok bond's street yield through effective_annual.from_street),
    coupon_rate, day_count, type, face.  H4 adds frequency (the 3D scatter's
    colour-by select needs it per ok bond, parallel to the others).
    """
    body = _body(request)
    n, seed, share, offset, limit = _corpus_params(body, MAX_CURVE_CORPUS_N)
    curve = ZeroCurve(_curve_source(body))  # source validation -> 422 early
    interp = _interp(body)
    _check_interp(interp)            # unknown mode -> PricingError -> 422
    spread = float_field(body, "spread", default=0.0)
    if 1.0 + spread <= 0.0:          # mirrors curve_price's own precondition
        raise PricingError(
            f"spread {spread!r} not allowed: requires 1 + spread > 0")

    act365f = daycount.get("ACT/365F")  # §12b maturity_years day count
    corpus = generate(n, seed, share)
    args = argparse.Namespace(settle=None, yield_=None, ex_coupon_days=0)
    rows: list = []
    canonical: list = []
    series_extras: list = []  # 13a: per-ok-bond extras, parallel to `id`
    for spec in corpus:  # the summary covers the whole corpus
        ok, err = _price_item(spec, args)
        if ok is None:
            rows.append(_failed_curve_row(spec, err))
            canonical.append({"id": spec.get("id"), "status": "failed",
                              "clean": None, "dirty": None, "accrued": None})
            continue
        try:
            cres = curve_price(ok["inst"], ok["settle"], curve,
                               interp=interp, spread=spread)
        except (CLIInputError, YubiError, ValueError, ArithmeticError) as e:
            rows.append(_failed_curve_row(spec, str(e)))
            canonical.append({"id": spec.get("id"), "status": "failed",
                              "clean": None, "dirty": None, "accrued": None})
            continue
        yield_dirty = ok["pr"].dirty
        maturity_years = act365f.year_fraction(ok["settle"],
                                               ok["inst"].maturity_date)
        # §12b: z_spread solved against the row's yield-priced dirty price.
        # A failed solve is a per-bond condition, not a request failure:
        # status "failed" + reason; the row keeps its curve prices.
        try:
            zyr = solve_z_spread(ok["inst"], ok["settle"], curve, yield_dirty,
                                 interp=interp)
        except (CLIInputError, YubiError, ValueError, ArithmeticError) as e:
            z_value, z_reason = None, str(e)
        else:
            if zyr.converged and zyr.value is not None:
                z_value, z_reason = zyr.value, None
            else:
                z_value, z_reason = None, zyr.reason
        row = dict(spec)
        row.update({"status": "ok" if z_value is not None else "failed",
                    "reason": z_reason,
                    "curve_dirty": cres.dirty, "curve_clean": cres.clean,
                    "accrued": cres.accrued, "yield_dirty": yield_dirty,
                    "diff": cres.dirty - yield_dirty,
                    "maturity_years": maturity_years,
                    "z_spread": z_value})
        rows.append(row)
        if z_value is not None:  # 13a: series extras, aligned with ok rows
            series_extras.append({
                "ytm_eff": get_yield_convention("effective_annual").from_street(
                    ok["y"], ok["inst"].frequency),
                "coupon_rate": ok["inst"].coupon_rate,
                "day_count": ok["inst"].day_count,
                "type": str(spec.get("type", "fixed_rate")),
                "face": ok["inst"].face,
                "frequency": ok["inst"].frequency,  # H4: colour-by select
            })
        canonical.append({"id": spec.get("id"), "status": "priced",
                          "clean": cres.clean, "dirty": cres.dirty,
                          "accrued": cres.accrued})

    # §12b analytics over the WHOLE corpus -- statistics stay server-side;
    # the page below is one view of it.  ok <=> z_spread resolved.
    zs_values = [r["z_spread"] for r in rows if r["z_spread"] is not None]
    diff_values = [r["diff"] for r in rows if r["diff"] is not None]
    failures = sum(1 for r in rows if r["status"] == "failed")
    ok_rows = [r for r in rows if r["status"] == "ok"]
    return json_response({
        "summary": {"count": len(rows), "failures": failures,
                    "sha256": _batch_output_sha256(canonical),
                    "z_spread": {"count": len(rows), "ok": len(zs_values),
                                 "failed": len(rows) - len(zs_values),
                                 **corpus_stats.numeric_stats(zs_values)},
                    "price_diff": corpus_stats.diff_stats(diff_values)},
        "histogram": corpus_stats.histogram(zs_values),
        "series": {"id": [r["id"] for r in ok_rows],
                   "maturity_years": [r["maturity_years"] for r in ok_rows],
                   "z_spread": [r["z_spread"] for r in ok_rows],
                   "ytm_eff": [e["ytm_eff"] for e in series_extras],
                   "coupon_rate": [e["coupon_rate"] for e in series_extras],
                   "day_count": [e["day_count"] for e in series_extras],
                   "type": [e["type"] for e in series_extras],
                   "face": [e["face"] for e in series_extras],
                   "frequency": [e["frequency"] for e in series_extras]},
        "buckets": corpus_stats.buckets(
            [(r["maturity_years"], r["z_spread"]) for r in ok_rows]),
        "offset": offset, "limit": limit,
        "rows": rows[offset:offset + limit],
    })


@router.get("/sample-curve")
def get_sample_curve() -> Response:
    """GET /api/sample-curve: the repository's sample zero curve as text.

    Section 11: {format, content} with the text of data/sample/curve.csv,
    read from a fixed path inside the repository -- never from the request
    (section 5).  Read-only and deterministic: identical bytes on every call.
    """
    return json_response({
        "format": "csv",
        "content": SAMPLE_CURVE_PATH.read_text(encoding="utf-8"),
    })