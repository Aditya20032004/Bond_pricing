"""W5 hardening pins (WEBAPP.md sections 3, 5, 7 and 8).

Deltas beyond tests/web/test_limits_security.py (W1/W2), which already
pins the 413 rejection, the security headers on five API responses, the
out/ + data/ mtime stability for the W1 endpoints, registry stability for
meta/price/yield, and the absent /docs and /redoc:

- section-5 headers on EVERY response type: HTML, CSS, JS, JSON 200,
  JSON 422, unknown-API 404, unknown-static 404 (a GET to a POST-only
  route answers 404 JSON in this app -- there is no 405 path);
- the no-write / no-mutation guarantees extended to every W2 endpoint
  (batch, corpus-run, curve-price, z-spread, ingest/validate, bench);
- a source-level section-5 scan: no file writes, eval/exec/pickle/shell,
  or registry-mutation calls anywhere in src/yubi_web;
- section-7 make-target pins: `run` unchanged, `web` binds
  127.0.0.1:8000, `web-test` runs tests/web only.
"""
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

REPO = Path(__file__).resolve().parents[2]

SEC_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}

#: Zero-curve nodes, mirrors test_curves_api.NODES (decimal zero rates).
NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]

#: Two-bond CSV, mirrors test_ingest_api.BONDS_CSV (kind=bonds, csv).
BONDS_CSV = (
    "bond_id,type,face,coupon_rate,rate_unit,frequency,day_count,"
    "issue_date,maturity_date,calendar,business_day_convention,eom,amortization\n"
    "I-1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,"
    "Following,false,bullet\n"
    "I-2,fixed_rate,100,4.5,percent,4,30/360,2023-06-01,2028-06-01,US,"
    "Following,false,bullet\n"
)

#: Section-5 forbidden constructs in the web layer: file writes, dynamic
#: code, process spawning, and registry mutation.  json.dumps (schemas.py,
#: byte-identical error bodies) is serialization, not a file write.
FORBIDDEN_PATTERNS = [
    r"\bwrite_text\b", r"\bwrite_bytes\b", r"\bjson\.dump\(", r"\bmkdir\b",
    r"\bos\.remove\b", r"\bshutil\b", r"\beval\s*\(", r"\bexec\s*\(",
    r"\bpickle\b", r"\bsubprocess\b", r"\bos\.system\b", r"\bPopen\b",
    r"\bregister_calendar\s*\(", r"\bunregister\s*\(", r"\bregister\s*\(",
]


def _snapshot(*dirs):
    """Path -> mtime_ns map; any write touches it (mirrors the W1 helper)."""
    state = {}
    for d in dirs:
        if d.is_dir():
            for p in d.rglob("*"):
                state[str(p)] = p.stat().st_mtime_ns
    return state


def _exercise_every_endpoint(client, spec):
    """Hit every endpoint once; statuses are not the point -- side effects are.

    bench answers 404 not_run when out/bench.json is absent (fresh clone),
    and z-spread may answer 409 on an unbracketable target: both are fine
    here, since neither may write or mutate.
    """
    client.get("/api/health")
    client.get("/api/meta")
    client.post("/api/price", json=spec)
    client.post("/api/yield", json=dict(spec, price=102.0))
    client.post("/api/schedule", json=spec)
    client.post("/api/price-yield-curve",
                json=dict(spec, lo=0.04, hi=0.06, points=3))
    client.post("/api/batch", json={"bonds": [spec]})
    client.post("/api/corpus-run", json={"n": 5, "seed": 99})
    client.post("/api/curve-price",
                json={**spec, "nodes": NODES, "interp": "linear_zero",
                      "spread": 0.01})
    client.post("/api/z-spread",
                json={**spec, "nodes": NODES, "target_dirty": 95.0})
    client.post("/api/ingest/validate",
                json={"kind": "bonds", "format": "csv", "content": BONDS_CSV})
    client.get("/api/bench")


def test_security_headers_on_every_response_type(client):
    """Section 5: the three headers ride on every response, every type."""
    responses = [
        ("html index", client.get("/"), 200),
        ("css", client.get("/app.css"), 200),
        ("js", client.get("/js/api.js"), 200),
        ("json 200", client.get("/api/health"), 200),
        ("json error 422", client.post("/api/price", content=b"not json"), 422),
        ("api 404", client.get("/api/definitely-not-a-route"), 404),
        ("static 404", client.get("/definitely-not-a-file.html"), 404),
        # GET on a POST-only route: this app answers 404 JSON, not 405.
        ("method mismatch", client.get("/api/price"), 404),
    ]
    for name, r, expected_status in responses:
        assert r.status_code == expected_status, f"{name}: status mismatch"
        for header, value in SEC_HEADERS.items():
            assert r.headers.get(header) == value, (
                f"{header} missing on {name} ({r.request.url})"
            )


def test_no_endpoint_writes_files(client, spec):
    """Section 5: out/ and data/ are untouched by every endpoint."""
    watched = [REPO / "out", REPO / "data"]
    before = _snapshot(*watched)
    _exercise_every_endpoint(client, spec)
    assert _snapshot(*watched) == before


def test_registries_not_mutated_by_any_endpoint(client, spec):
    """Section 3: registries are read-only via the API -- no endpoint
    registers or removes anything (every endpoint, not just W1's)."""
    from yubi_bond.calendars import list_calendars
    from yubi_bond.daycount import list_day_counts
    from yubi_bond.instruments import list_instrument_types
    from yubi_bond.model import _CONVENTIONS, _FREQS
    from yubi_bond.yields import list_yield_conventions

    def snapshot():
        return (
            list_day_counts(),
            list_calendars(),
            list_yield_conventions(),
            list_instrument_types(),
            list(_CONVENTIONS),
            list(_FREQS),
        )

    before = snapshot()
    _exercise_every_endpoint(client, spec)
    assert snapshot() == before


def test_web_layer_source_has_no_side_effects():
    """Static section-5 pin: the web layer source contains no write calls,
    no eval/exec/pickle/shell, and no registry-mutation calls."""
    hits = []
    for path in sorted((REPO / "src" / "yubi_web").glob("*.py")):
        text = path.read_text()
        for pattern in FORBIDDEN_PATTERNS:
            if re.search(pattern, text):
                hits.append(f"{path.name}: {pattern}")
    assert not hits, f"forbidden constructs in the web layer: {hits}"


def test_make_targets_match_webapp_section7():
    """Section 7: `run` is untouched; `web` serves on 127.0.0.1:8000;
    `web-test` runs tests/web only."""
    text = (REPO / "Makefile").read_text()

    # run: the corpus pipeline, exactly as before the web layer existed.
    assert re.search(
        r"^run: venv deps\n\t\$\(PY\) -m yubi_bond\.run$", text, re.M
    ), "`make run` recipe changed"
    match = re.search(r"^run:(?:[^\n]*\n(?:\t[^\n]*\n?)*)", text, re.M)
    assert match is not None, "`run` target block not found"
    run_block = match.group(0)
    assert "uvicorn" not in run_block and "web-deps" not in run_block, (
        "run target picked up web dependencies"
    )

    # web: uvicorn on loopback port 8000 (section 7 pins host and port).
    assert re.search(
        r"^web: venv deps web-deps\n"
        r"\t\$\(PY\) -m uvicorn yubi_web\.app:app --host 127\.0\.0\.1 "
        r"--port 8000$",
        text, re.M,
    ), "`make web` recipe changed"

    # web-test: the web suite only (deps include web-deps so fastapi/uvicorn
    # are present for the subprocess smoke test).
    assert re.search(
        r"^web-test: venv deps web-deps\n"
        r"\t\$\(PY\) -m pytest tests/web -q$", text, re.M
    ), "`make web-test` recipe changed"