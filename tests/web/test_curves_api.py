"""POST /api/curve-price and POST /api/z-spread (WEBAPP.md sections 3 and 8).

Exact equality against direct curves.curve_price / curves.solve_z_spread
calls built from the same CurveNode objects, the CLI-mirrored payload
shapes, the solver-failure -> 409 mapping, and byte-level determinism.
Curve nodes are decimal zero rates (ZeroCurve's contract); tenors must be
strictly increasing -- the engine validates and answers 422 otherwise.
"""
import argparse
import json

from yubi_bond.curves import ZeroCurve, curve_price, solve_z_spread
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.pricing import settle_flows
from yubi_bond.spec import _build_instrument, _settlement

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]


def _engine_nodes(nodes):
    return [CurveNode(tenor_years=n["tenor_years"], zero_rate=n["zero_rate"])
            for n in nodes]


def _engine_curve_price(spec, nodes, interp, spread):
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    curve = ZeroCurve(_engine_nodes(nodes))
    res = curve_price(inst, settle, curve, interp=interp, spread=spread)
    return inst, settle, res, settle_flows(inst, settle)


def test_curve_price_matches_engine_exactly(client, spec):
    body_in = {**spec, "nodes": NODES, "interp": "linear_zero", "spread": 0.01}
    r = client.post("/api/curve-price", json=body_in)
    assert r.status_code == 200
    body = r.json()
    inst, settle, res, fl = _engine_curve_price(spec, NODES, "linear_zero", 0.01)
    # scalars -- exact equality (section 8)
    assert body["clean"] == res.clean
    assert body["dirty"] == res.dirty
    assert body["accrued"] == res.accrued
    assert body["accrued_amount"] == str(res.accrued_amount)
    assert body["settlement_amount"] == str(res.settlement_amount)
    assert body["in_ex_coupon"] == fl.in_ex
    assert body["flows"] == [
        {"date": d.isoformat(), "amount": a, "exponent": n} for d, a, n in res.flows
    ]
    assert body["interp"] == "linear_zero" and body["spread"] == 0.01
    assert body["settlement"] == settle.isoformat()
    assert body["bond_id"] == spec["id"]
    assert body["face"] == inst.face and body["coupon_rate"] == inst.coupon_rate
    assert body["frequency"] == inst.frequency
    assert body["day_count"] == inst.day_count


def test_curve_price_loglinear_matches_engine(client, spec):
    r = client.post("/api/curve-price", json={
        **spec, "nodes": NODES, "interp": "loglinear_df"})
    assert r.status_code == 200
    _, _, res, _ = _engine_curve_price(spec, NODES, "loglinear_df", 0.0)
    assert r.json()["dirty"] == res.dirty


def test_curve_price_bad_interp_422(client, spec):
    r = client.post("/api/curve-price", json={
        **spec, "nodes": NODES, "interp": "cubic"})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "PricingError"


def test_curve_price_empty_nodes_422(client, spec):
    r = client.post("/api/curve-price", json={**spec, "nodes": []})
    assert r.status_code == 422  # ZeroCurve: at least one node


def test_curve_price_nan_spread_422(client, spec):
    # raw NaN literal (httpx cannot serialise NaN); section 5 rejects it
    items = {k: v for k, v in spec.items() if k != "spread"}
    parts = ", ".join(f'"{k}": {json.dumps(v)}' for k, v in items.items())
    body = ('{"nodes": ' + json.dumps(NODES) + ', "spread": NaN, ' + parts + '}').encode()
    r = client.post("/api/curve-price", content=body,
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "NonFiniteError"


def test_z_spread_roundtrip_matches_engine(client, spec):
    # price off the curve at a known spread, then solve that spread back
    _, _, priced, _ = _engine_curve_price(spec, NODES, "linear_zero", 0.02)
    target = priced.dirty
    body_in = {**spec, "nodes": NODES, "interp": "linear_zero",
               "target_dirty": target}
    r = client.post("/api/z-spread", json=body_in)
    assert r.status_code == 200
    body = r.json()
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    yr = solve_z_spread(inst, settle, ZeroCurve(_engine_nodes(NODES)),
                        target, interp="linear_zero")
    assert body["spread"] == yr.value  # exact equality
    assert body["converged"] is True
    assert body["method"] == yr.method
    assert body["iterations"] == yr.iterations
    assert body["residual"] == yr.residual
    assert body["target_dirty"] == target
    assert abs(body["spread"] - 0.02) < 1e-9  # sanity: recovered the spread


def test_z_spread_unreachable_409(client, spec):
    # no spread with 1 + s > 0 prices a positive-flow bond at <= 0
    r = client.post("/api/z-spread", json={
        **spec, "nodes": NODES, "target_dirty": -1.0})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["type"] == "SolverError"
    assert "z-spread solve failed" in err["message"]


def test_z_spread_missing_target_422(client, spec):
    r = client.post("/api/z-spread", json={**spec, "nodes": NODES})
    assert r.status_code == 422


def test_curves_deterministic(client, spec):
    body = {**spec, "nodes": NODES, "interp": "linear_zero", "spread": 0.01}
    r1 = client.post("/api/curve-price", json=body)
    r2 = client.post("/api/curve-price", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical (section 8)