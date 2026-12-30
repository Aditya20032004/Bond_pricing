"""Data endpoints (WEBAPP.md sections 3 and 5): /api/ingest/validate, /api/bench.

Ingest runs the marketdata parsers on uploaded TEXT -- section 5: no
endpoint accepts a filesystem path and none writes files, so content travels
in the request body and answers are row counts or the typed error carrying
source and row coordinates.  Bench serves out/bench.json read-only; it never
runs a benchmark (section 3).  Plain `def` handlers; deterministic bodies.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Request, Response

from yubi_bond.marketdata import (
    parse_bonds_text,
    parse_curve_text,
    parse_quotes_text,
)
from yubi_bond.spec import CLIInputError, _parse_date

from . import schemas
from .schemas import int_field, json_response

router = APIRouter(prefix="/api")

#: Repo-root out/bench.json (`make bench` writes it via run.py's benchmark).
#: Module-level so tests can point it elsewhere; the endpoint only reads it.
BENCH_PATH = Path(__file__).resolve().parents[2] / "out" / "bench.json"


def _body(request: Request) -> dict:
    """Strict-parse the cached request body (set by BodyLimitMiddleware)."""
    return schemas.parse_body_bytes(request.scope.get("yubi_body", b""))


@router.post("/ingest/validate")
def post_ingest_validate(request: Request) -> Response:
    """POST /api/ingest/validate: parse uploaded text, report row counts.

    kind is bonds/quotes/curve, format csv/json (section 3).  Quotes carry
    as_of and max_age_days exactly like `yubi_bond ingest --quotes`; a quote
    dated after as_of or older than max_age_days is a typed marketdata error
    (422) with the source name in its message.
    """
    body = _body(request)
    kind = body.get("kind")
    if kind not in ("bonds", "quotes", "curve"):
        raise CLIInputError(
            f"unknown ingest kind {kind!r}; expected 'bonds', 'quotes' or 'curve'")
    fmt = body.get("format")
    content = body.get("content")
    if not isinstance(content, str):
        raise CLIInputError("content must be a JSON string (uploads are text only)")
    source = body.get("source")
    if source is not None and not isinstance(source, str):
        raise CLIInputError("source must be a string")
    source = source or f"{kind}.{fmt}"

    as_of_raw = body.get("as_of")
    as_of = _parse_date(as_of_raw) if as_of_raw is not None else None
    max_age_days = int_field(body, "max_age_days", default=5)
    if kind == "quotes":
        if as_of is None:
            raise CLIInputError("as_of (YYYY-MM-DD) is required when kind is 'quotes'")
        rows = parse_quotes_text(content, fmt, source, as_of, max_age_days)
    elif kind == "bonds":
        rows = parse_bonds_text(content, fmt, source)
    else:
        rows = parse_curve_text(content, fmt, source)
    return json_response(schemas.ingest_payload(kind, fmt, source, len(rows)))


@router.get("/bench")
def get_bench() -> Response:
    """GET /api/bench: serve out/bench.json as-is; 404 not_run when absent.

    Read-only (section 3): never runs a benchmark, never writes files.  A
    corrupted bench.json surfaces as the generic 500 -- server-side state,
    not caller fault.
    """
    if not BENCH_PATH.is_file():
        return json_response(
            {"error": {"type": "not_run",
                       "message": f"{BENCH_PATH.name} not found: benchmarks "
                                  f"have not been run"}},
            status_code=404,
        )
    return json_response(json.loads(BENCH_PATH.read_text(encoding="utf-8")))