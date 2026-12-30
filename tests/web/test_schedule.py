"""POST /api/schedule (WEBAPP.md section 3 and 8).

Periods must mirror build_schedule() exactly -- dates as ISO strings, coupon /
principal / year_fraction / remaining_notional with exact float equality.
"""
from yubi_bond.schedule import build_schedule
from yubi_bond.spec import _build_instrument


def test_schedule_matches_engine_exactly(client, spec):
    r = client.post("/api/schedule", json=spec)
    assert r.status_code == 200
    body = r.json()
    periods = build_schedule(_build_instrument(spec))
    assert body["bond_id"] == spec["id"]
    assert len(body["periods"]) == len(periods)
    assert len(body["periods"]) > 0
    for got, p in zip(body["periods"], periods):
        assert got["payment_date"] == p.payment_date.isoformat()
        assert got["accrual_start"] == p.accrual_start.isoformat()
        assert got["accrual_end"] == p.accrual_end.isoformat()
        assert got["coupon"] == p.coupon_amount  # EXACT float equality
        assert got["principal"] == p.principal
        assert got["year_fraction"] == p.year_fraction
        assert got["remaining_notional"] == p.remaining_notional


def test_schedule_zero_coupon(client, spec):
    zero = dict(spec, type="zero_coupon", coupon_rate=0.0)
    body = client.post("/api/schedule", json=zero).json()
    periods = build_schedule(_build_instrument(zero))
    assert len(body["periods"]) == len(periods)
    for got, p in zip(body["periods"], periods):
        assert got["coupon"] == p.coupon_amount == 0.0


def test_schedule_deterministic_bytes(client, spec):
    b1 = client.post("/api/schedule", json=spec).content
    b2 = client.post("/api/schedule", json=spec).content
    assert b1 == b2