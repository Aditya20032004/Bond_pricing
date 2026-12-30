"""GET /api/health (WEBAPP.md sections 3 and 8): liveness probe, exact body.

The W5 smoke run's first request is this endpoint; the body must be exactly
{"status": "ok"} -- no extras, no version info (that lives in /api/meta).
"""


def test_health_exact_body(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_health_deterministic_bytes(client):
    b1 = client.get("/api/health").content
    b2 = client.get("/api/health").content
    assert b1 == b2