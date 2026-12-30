"""Limits + security headers + no side effects (WEBAPP.md sections 5 and 8).

- oversized bodies are rejected with 413 before any parsing happens;
- every response carries the section-5 security headers;
- no endpoint writes files or mutates the engine registries;
- /docs and /redoc (CDN-served UIs) are not exposed -- section 1: no CDN.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SEC_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}


def _snapshot(*dirs):
    state = {}
    for d in dirs:
        if d.is_dir():
            for p in d.rglob("*"):
                state[str(p)] = p.stat().st_mtime_ns
    return state


def test_security_headers_on_every_response(client, spec):
    responses = [
        client.get("/api/health"),
        client.get("/api/meta"),
        client.post("/api/price", json=spec),
        client.post("/api/schedule", json=spec),
        client.post("/api/price", content=b"not json"),  # an error response too
    ]
    for r in responses:
        for name, value in SEC_HEADERS.items():
            assert r.headers.get(name) == value, f"{name} missing on {r.request.url}"


def test_oversized_body_rejected_without_parsing(client):
    raw = b'{"id": "' + b"x" * (6 * 1024 * 1024) + b'"}'
    r = client.post(
        "/api/price", content=raw, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413
    # rejected before parsing: the limit is named in the message
    assert str(5 * 1024 * 1024) in r.text


def test_endpoints_write_no_files(client, spec):
    watched = [REPO / "out", REPO / "data"]
    before = _snapshot(*watched)
    client.get("/api/health")
    client.get("/api/meta")
    client.post("/api/price", json=spec)
    client.post("/api/yield", json=dict(spec, price=102.0))
    client.post("/api/schedule", json=spec)
    client.post(
        "/api/price-yield-curve", json=dict(spec, lo=0.04, hi=0.06, points=3)
    )
    assert _snapshot(*watched) == before


def test_registries_not_mutated(client, spec):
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
    client.get("/api/meta")
    client.post("/api/price", json=spec)
    client.post("/api/yield", json=dict(spec, price=102.0))
    assert snapshot() == before


def test_no_cdn_docs_endpoints(client):
    # section 1: no CDN / external URL -- the Swagger UI and ReDoc are off
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    # the local OpenAPI schema stays available (section 8 static contract, W3)
    assert client.get("/openapi.json").status_code == 200