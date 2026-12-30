"""Batch and corpus endpoints (WEBAPP.md section 3): /api/batch, /api/corpus-run.

Both mirror run.py's pipeline exactly -- the same engine functions, in the
same order, with the same arguments -- so responses are byte-deterministic
(section 5) and batch hashes use run.py's canonical serialization
(report._batch_output_sha256).  Plain `def` handlers: section 5 requires the
long-running endpoints to run in the threadpool.  No endpoint here writes
files or accepts a filesystem path (section 5).
"""
from __future__ import annotations

import argparse
import math

from fastapi import APIRouter, Request, Response

from yubi_bond import batch as _batch
from yubi_bond.corpus import DEFAULT_SEED, generate
from yubi_bond.errors import YubiError
from yubi_bond.pricing import price
from yubi_bond.report import _batch_output_sha256
from yubi_bond.run import (
    ROUNDTRIP_SAMPLE,
    _batch_results,
    _build,
    check_accrued_range,
    check_dirty_identity,
    check_determinism,
    check_monotone,
    check_roundtrip,
)
from yubi_bond.spec import CLIInputError, _build_instrument, _settlement, _yield_val

from . import schemas
from .schemas import int_field, json_response

router = APIRouter(prefix="/api")


def _body(request: Request) -> dict:
    """Strict-parse the cached request body (set by BodyLimitMiddleware)."""
    return schemas.parse_body_bytes(request.scope.get("yubi_body", b""))


def _price_item(spec: dict, args):
    """Price one CLI batch item exactly as cli.cmd_batch does.

    Returns ``(ok, error_message)``; ``ok`` carries the parsed instrument,
    settlement, yield and PriceResult.  Single code path shared by
    /api/batch and the section-11 corpus endpoints ("the same code path as
    /api/batch") -- nothing duplicated.
    """
    try:
        inst = _build_instrument(spec)
        settle = _settlement(spec, args)
        y = _yield_val(spec, args)
        pr = price(inst, settle, y, args.ex_coupon_days)
    except (CLIInputError, YubiError, ValueError, ArithmeticError) as e:
        return None, str(e)
    return {"inst": inst, "settle": settle, "y": y, "pr": pr}, None


@router.post("/batch")
def post_batch(request: Request) -> Response:
    """POST /api/batch: CLI batch item format, <= 10,000 bonds (section 3).

    Each item is priced exactly as cli.cmd_batch prices it -- same spec
    parser, same per-item error catch -- so ok rows and failure reasons are
    identical to the CLI's batch output.  summary.sha256 is run.py's
    canonical batch-output hash; the summary omits the CLI's elapsed-time
    field because section 5 forbids non-deterministic content in bodies.
    """
    body = _body(request)
    bonds = body.get("bonds")
    if not isinstance(bonds, list):
        raise CLIInputError("bonds must be a JSON array of bond specs")
    if len(bonds) > schemas.MAX_BATCH_BONDS:
        raise CLIInputError(
            f"batch exceeds limit: {len(bonds)} bonds > {schemas.MAX_BATCH_BONDS}")

    settle_flag = body.get("settlement")
    if settle_flag is not None and not isinstance(settle_flag, str):
        raise CLIInputError("settlement must be an ISO date string")
    yield_flag = body.get("yield")
    if yield_flag is not None:
        if isinstance(yield_flag, bool) or not isinstance(yield_flag, (int, float)):
            raise CLIInputError(f"yield must be a number, got {yield_flag!r}")
        yield_flag = float(yield_flag)
        if not math.isfinite(yield_flag):
            raise CLIInputError(f"yield must be finite, got {yield_flag!r}")
    args = argparse.Namespace(
        settle=settle_flag, yield_=yield_flag,
        ex_coupon_days=int_field(body, "ex_coupon_days", default=0),
    )

    rows: list = []
    for i, spec in enumerate(bonds, 1):
        if not isinstance(spec, dict):
            rows.append({"index": i, "id": None, "status": "error",
                         "error": "bond spec must be a JSON object"})
            continue
        ok, err = _price_item(spec, args)
        if ok is None:
            rows.append({"index": i, "id": spec.get("id"), "status": "error",
                         "error": err})
            continue
        inst, settle, pr = ok["inst"], ok["settle"], ok["pr"]
        rows.append({
            "index": i, "id": spec.get("id"), "status": "ok",
            "settlement": settle.isoformat(), "yield": ok["y"],
            "face": inst.face, "coupon_rate": inst.coupon_rate,
            "maturity": inst.maturity_date.isoformat(),
            "clean": pr.clean, "dirty": pr.dirty, "accrued": pr.accrued,
        })
    return json_response(schemas.batch_payload(rows))


@router.post("/corpus-run")
def post_corpus_run(request: Request) -> Response:
    """POST /api/corpus-run: make run's pipeline for an arbitrary (n, seed).

    generate -> batch price -> canonical batch SHA-256 -> the five run.py
    self-checks (section 3: n <= 20,000 default 1,000, seed default 12345).
    Failure lists are capped at 5 entries like run.py's console output;
    failure_count is the total.  all_passed false means an engine invariant
    broke -- it is surfaced, never hidden.
    """
    body = _body(request)
    n = int_field(body, "n", default=1000, minimum=1, maximum=schemas.MAX_CORPUS_N)
    seed = int_field(body, "seed", default=DEFAULT_SEED)

    corpus = generate(n, seed)
    insts, settles, ys = _build(corpus)
    results = _batch.batch_price(insts, settles, ys, 0)
    batch_rows = _batch_results(corpus, results)
    sha = _batch_output_sha256(batch_rows)

    checks = [
        ("dirty == clean + accrued", check_dirty_identity(corpus, results)),
        ("accrued within [0, coupon]",
         check_accrued_range(corpus, insts, settles, results)),
        ("price decreases at +1 bp", check_monotone(corpus, insts, settles, ys, results)),
        (f"yield round trip ({ROUNDTRIP_SAMPLE} sample)",
         check_roundtrip(corpus, insts, settles, ys, results)),
        ("identical runs, same hash", check_determinism(corpus, results, n, seed)),
    ]
    entries: list = []
    all_fails: list = []
    for name, fails in checks:
        all_fails.extend(fails)
        entries.append({
            "name": name,
            "passed": not fails,
            "failure_count": len(fails),
            "failures": [[bid, check, detail] for bid, check, detail in fails[:5]],
        })
    return json_response({
        "n": n,
        "seed": seed,
        "sha256": sha,
        "self_checks": entries,
        "all_passed": not all_fails,
    })