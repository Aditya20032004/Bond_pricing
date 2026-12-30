"""Fixtures for the web-layer contract tests (WEBAPP.md section 8).

Every test drives the app through fastapi.testclient.TestClient -- the same
client the W5 smoke run will use -- so request/response shapes are checked
exactly as a caller sees them.  The canonical spec below is valid against the
engine registries (day count, calendar, bd convention and instrument type are
all registered names); the equality tests reuse it for direct engine calls.
"""
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from yubi_web.app import create_app

#: Canonical bond spec: a 10y semiannual 5% fixed-rate bond settling mid-life.
CANONICAL_SPEC = {
    "id": "WEB-TEST-10Y",
    "type": "fixed_rate",
    "face": 100.0,
    "coupon_rate": 0.05,
    "issue_date": "2020-01-15",
    "maturity_date": "2030-01-15",
    "frequency": 2,
    "day_count": "30/360",
    "calendar": "weekends-only",
    "bd_convention": "Following",
    "settlement_date": "2024-06-15",
    "yield": 0.05,
}

JSON_HEADER = {"Content-Type": "application/json"}


@pytest.fixture()
def client() -> TestClient:
    """A fresh app + client per test (no shared state between tests)."""
    return TestClient(create_app())


@pytest.fixture()
def spec() -> dict:
    """A fresh copy of the canonical spec (tests mutate it freely)."""
    return dict(CANONICAL_SPEC)