"""POST /api/price-yield-curve (WEBAPP.md section 3 and 8).

The response is a JSON array of {yield, dirty, clean}; every value must equal
a direct price() call at the same grid yield with EXACT equality.
"""
import argparse

from yubi_bond.pricing import price
from yubi_bond.spec import _build_instrument, _settlement, _yield_convention


def _engine(spec):
    args = argparse.Namespace(settle=None, yield_=None, price=None, ex_coupon_days=0)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    conv = _yield_convention(spec)
    return inst, settle, conv


def test_curve_matches_engine_exactly(client, spec):
    req = dict(spec, lo=0.03, hi=0.07, points=5)
    r = client.post("/api/price-yield-curve", json=req)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list) and len(body) == 5

    inst, settle, conv = _engine(spec)
    for i, row in enumerate(body):
        y = 0.03 + (0.07 - 0.03) * i / 4  # same grid formula as the route
        assert row["yield"] == y  # EXACT grid value
        pr = price(inst, settle, y, 0, yield_convention=conv)
        assert row["dirty"] == pr.dirty  # EXACT equality
        assert row["clean"] == pr.clean


def test_curve_single_point(client, spec):
    req = dict(spec, lo=0.05, hi=0.05, points=1)
    body = client.post("/api/price-yield-curve", json=req).json()
    assert len(body) == 1
    assert body[0]["yield"] == 0.05
    inst, settle, conv = _engine(spec)
    pr = price(inst, settle, 0.05, 0, yield_convention=conv)
    assert body[0]["dirty"] == pr.dirty and body[0]["clean"] == pr.clean


def test_curve_rejects_bad_range(client, spec):
    # points out of bounds (section 3: points <= 200)
    r = client.post("/api/price-yield-curve", json=dict(spec, lo=0.03, hi=0.07, points=0))
    assert r.status_code == 422
    r = client.post("/api/price-yield-curve", json=dict(spec, lo=0.03, hi=0.07, points=201))
    assert r.status_code == 422
    # lo > hi
    r = client.post("/api/price-yield-curve", json=dict(spec, lo=0.07, hi=0.03, points=5))
    assert r.status_code == 422
    # missing lo
    r = client.post("/api/price-yield-curve", json=dict(spec, hi=0.07, points=5))
    assert r.status_code == 422


def test_curve_deterministic_bytes(client, spec):
    req = dict(spec, lo=0.03, hi=0.07, points=5)
    b1 = client.post("/api/price-yield-curve", json=req).content
    b2 = client.post("/api/price-yield-curve", json=req).content
    assert b1 == b2