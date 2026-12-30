"""Error contract (WEBAPP.md sections 4 and 8).

Every status code in section 4 is hit here (422, 413, 500; the 409 lives in
test_yield.py), every body matches the documented shape
{"error": {"type", "message"}}, and tracebacks never reach the client.
"""
import json
import logging

import pytest

pytest.importorskip("fastapi")  # keep `make test` green without web deps

from fastapi.testclient import TestClient

from yubi_web.app import create_app

JSON_HEADER = {"Content-Type": "application/json"}


def _assert_error(r, status, type_name=None):
    """The one error shape from section 4, checked exactly."""
    assert r.status_code == status
    body = r.json()
    assert set(body) == {"error"}
    err = body["error"]
    assert set(err) == {"type", "message"}
    assert isinstance(err["type"], str) and err["type"]
    assert isinstance(err["message"], str) and err["message"]
    if type_name is not None:
        assert err["type"] == type_name
    return err


def test_invalid_json_422(client):
    r = client.post("/api/price", content=b"{not json", headers=JSON_HEADER)
    _assert_error(r, 422, "CLIInputError")


def test_non_object_body_422(client):
    r = client.post("/api/price", content=b"[1, 2, 3]", headers=JSON_HEADER)
    _assert_error(r, 422, "CLIInputError")


def test_empty_body_422(client):
    r = client.post("/api/price", content=b"", headers=JSON_HEADER)
    _assert_error(r, 422, "CLIInputError")


def test_nan_in_body_422(client, spec):
    raw = json.dumps(dict(spec, coupon_rate=float("nan")))  # emits NaN literal
    assert "NaN" in raw  # sanity: python json emits the non-standard literal
    r = client.post("/api/price", content=raw.encode(), headers=JSON_HEADER)
    _assert_error(r, 422, "NonFiniteError")


def test_infinity_in_body_422(client, spec):
    raw = json.dumps(dict(spec, coupon_rate=float("inf")))  # emits Infinity literal
    assert "Infinity" in raw
    r = client.post("/api/price", content=raw.encode(), headers=JSON_HEADER)
    _assert_error(r, 422, "NonFiniteError")


def test_unknown_registry_names_422(client, spec):
    r = client.post("/api/price", json=dict(spec, day_count="ACT/XYZ"))
    _assert_error(r, 422, "CLIInputError")
    r = client.post("/api/price", json=dict(spec, type="bond-xyz"))
    _assert_error(r, 422, "CLIInputError")
    r = client.post("/api/price", json=dict(spec, yield_convention="street-ish"))
    _assert_error(r, 422, "CLIInputError")


def test_missing_field_422(client, spec):
    del spec["face"]
    r = client.post("/api/price", json=spec)
    err = _assert_error(r, 422, "CLIInputError")
    assert "face" in err["message"]


def test_oversized_body_413(client):
    raw = json.dumps({"id": "x" * (6 * 1024 * 1024)})  # ~6 MB > the 5 MB limit
    r = client.post("/api/price", content=raw.encode(), headers=JSON_HEADER)
    _assert_error(r, 413, "BodyTooLargeError")
    # section 5: security headers on EVERY response, errors included
    assert r.headers.get("content-security-policy") == "default-src 'self'"


def test_unexpected_exception_500(client, spec, monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("boom must never reach the client")

    monkeypatch.setattr("yubi_web.routes_pricing.price", boom)
    # raise_server_exceptions=False: the app's own handler answers with 500
    c = TestClient(create_app(), raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="yubi_web"):
        r = c.post("/api/price", json=spec)
    _assert_error(r, 500, "InternalError")
    assert "boom" not in r.text  # no leak to the client
    assert "RuntimeError" not in r.text
    # the traceback goes to the server log only
    logged = [rec for rec in caplog.records if rec.exc_info]
    assert any("boom" in str(rec.exc_info[1]) for rec in logged)


def test_unknown_path_404_contract_shape(client):
    r = client.get("/api/nope")
    _assert_error(r, 404, "HTTPException")