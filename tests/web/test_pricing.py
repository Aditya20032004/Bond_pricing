"""POST /api/price (WEBAPP.md sections 2, 3 and 8).

Happy path + EXACT equality against direct engine calls (== on every number,
not approximations), the include_risk toggle, rate_unit handling (section 2),
and byte-level determinism.
"""
import argparse

from yubi_bond.pricing import price, settle_flows
from yubi_bond.risk import risk
from yubi_bond.schedule import build_schedule
from yubi_bond.spec import (
    _build_instrument,
    _settlement,
    _yield_convention,
    _yield_val,
)


def _engine_price(spec):
    """Direct engine call mirroring the route's arguments exactly."""
    args = argparse.Namespace(settle=None, yield_=None, price=None, ex_coupon_days=0)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    y = _yield_val(spec, args)
    conv = _yield_convention(spec)
    return (
        inst,
        settle,
        y,
        conv,
        price(inst, settle, y, 0, yield_convention=conv),
        settle_flows(inst, settle, 0),
    )


def test_price_matches_engine_exactly(client, spec):
    r = client.post("/api/price", json=spec)
    assert r.status_code == 200
    body = r.json()
    inst, settle, y, conv, pr, fl = _engine_price(spec)

    # scalars -- exact equality (WEBAPP.md section 8)
    assert body["clean"] == pr.clean
    assert body["dirty"] == pr.dirty
    assert body["accrued"] == pr.accrued
    assert body["w"] == pr.w
    assert body["yield"] == y
    assert body["frequency"] == inst.frequency
    assert body["day_count"] == inst.day_count
    assert body["face"] == inst.face
    assert body["coupon_rate"] == inst.coupon_rate
    assert body["settlement"] == settle.isoformat()
    assert body["bond_id"] == spec["id"]
    assert body["in_ex_coupon"] == fl.in_ex
    # Decimals travel as strings (CONVENTIONS: no binary-float repr)
    assert body["accrued_amount"] == str(pr.accrued_amount)
    assert body["settlement_amount"] == str(pr.settlement_amount)
    # flows, in order, exactly as the engine produced them -- H5a §15 adds the
    # additive coupon/principal split of the schedule period behind each flow
    periods = build_schedule(inst)
    i = next(k for k, p in enumerate(periods) if p.accrual_start == fl.prev)
    start = i + 1 if fl.in_ex else i
    assert body["flows"] == [
        {"date": d.isoformat(), "amount": a, "exponent": n,
         "coupon": periods[start + j].coupon_amount,
         "principal": periods[start + j].principal}
        for j, (d, a, n) in enumerate(pr.flows)
    ]


def test_price_flow_split_exact(client, spec):
    """H5a §15: coupon + principal == amount bit-exactly -- bullet and an
    amortizing bond.  The split is read off the schedule periods, so the sum
    must reproduce the engine's own float addition exactly (JSON round-trips
    floats losslessly, so this holds for every flow of both bonds)."""
    amort = dict(spec, id="WEB-TEST-AMORT", type="amortizing_equal",
                 maturity_date="2027-01-15")
    for s in (spec, amort):
        body = client.post("/api/price", json=s).json()
        flows = body["flows"]
        assert flows, "no flows returned"
        for f in flows:
            assert {"coupon", "principal"} <= set(f), f"missing split: {f}"
            assert f["coupon"] + f["principal"] == f["amount"], (
                f"split does not sum to amount: {f}"
            )
        # the split is additive: amounts themselves are untouched
        inst, settle, y, conv, pr, fl = _engine_price(s)
        assert [f["amount"] for f in flows] == [a for _, a, _ in pr.flows]


def test_price_risk_block_matches_engine(client, spec):
    body = client.post("/api/price", json=spec).json()  # include_risk defaults true
    inst, settle, y, conv, pr, fl = _engine_price(spec)
    rr = risk(inst, settle, y, 0)
    assert set(body["risk"]) == {
        "macaulay", "modified", "convexity", "dv01", "effective_duration", "elasticity",
    }
    for key in body["risk"]:
        assert body["risk"][key] == getattr(rr, key)  # exact equality


def test_price_include_risk_false(client, spec):
    spec["include_risk"] = False
    r = client.post("/api/price", json=spec)
    assert r.status_code == 200
    body = r.json()
    assert "risk" not in body
    # the rest of the payload is untouched by the toggle
    inst, settle, y, conv, pr, fl = _engine_price(spec)
    assert body["clean"] == pr.clean and body["dirty"] == pr.dirty


def test_price_rate_unit_percent_exact(client, spec):
    """Section 2: rate_unit percent scales every rate in the spec exactly."""
    twin = dict(spec)  # decimal baseline (coupon_rate/yield 0.05, no rate_unit)
    # rate_unit scales ALL rates, so the twin carries 5 percent for both
    pct = dict(spec, coupon_rate=5, **{"yield": 5, "rate_unit": "percent"})
    r_pct = client.post("/api/price", json=pct)
    r_dec = client.post("/api/price", json=twin)
    assert r_pct.status_code == 200 and r_dec.status_code == 200
    assert r_pct.json()["coupon_rate"] == 0.05
    # same instrument priced -> byte-identical responses
    assert r_pct.content == r_dec.content


def test_price_rate_unit_bps_exact(client, spec):
    twin = dict(spec)
    bps = dict(spec, coupon_rate=500, **{"yield": 500, "rate_unit": "bps"})
    r_bps = client.post("/api/price", json=bps)
    r_dec = client.post("/api/price", json=twin)
    assert r_bps.status_code == 200
    assert r_bps.json()["coupon_rate"] == 0.05
    assert r_bps.content == r_dec.content


def test_price_unknown_rate_unit_422(client, spec):
    spec["rate_unit"] = "percent-ish"
    r = client.post("/api/price", json=spec)
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_price_deterministic_bytes(client, spec):
    b1 = client.post("/api/price", json=spec).content
    b2 = client.post("/api/price", json=spec).content
    assert b1 == b2