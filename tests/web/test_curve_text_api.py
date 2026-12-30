"""WEBAPP.md §12a: curve endpoints accept `curve_text` + `curve_format`.

Every curve endpoint (discount-factors, curve-price, z-spread,
curve-price-batch) accepts EITHER `nodes` (existing) OR `curve_text` plus
`curve_format` (csv or json), parsed with parse_curve_text -- so rate_unit
tags are honoured server-side and parse errors carry row coordinates.
Both sources together or neither is 422.  The discount-factors response
also returns the parsed `nodes` (zero rates in decimal), and the text path
with no explicit `tenors` defaults to 100 evenly spaced points from 0 to
the last node tenor.
"""
import argparse

import pytest

from yubi_bond.corpus import generate
from yubi_bond.curves import ZeroCurve, curve_price, solve_z_spread
from yubi_bond.marketdata import parse_curve_text
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.pricing import price
from yubi_bond.spec import _build_instrument, _settlement, _yield_val

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]

# A mixed-unit curve shaped like data/sample/curve.csv: decimal rows and
# percent rows.  The percent rows carry the SAME zero rates as in
# ALL_DECIMAL_CSV, so both texts must produce identical discount factors.
MIXED_CSV = (
    "tenor_years,zero_rate,rate_unit\n"
    "1,0.03,decimal\n"
    "2,3.25,percent\n"
    "3,0.035,decimal\n"
    "5,4.5,percent\n"
)
ALL_DECIMAL_CSV = (
    "tenor_years,zero_rate,rate_unit\n"
    "1,0.03,decimal\n"
    "2,0.0325,decimal\n"
    "3,0.035,decimal\n"
    "5,0.045,decimal\n"
)

CURVE_ENDPOINTS = [
    "/api/curve-discount-factors",
    "/api/curve-price",
    "/api/z-spread",
    "/api/curve-price-batch",
]

# Mirrors the batch handler's own args namespace (settle/yield/ex-coupon).
ENGINE_ARGS = argparse.Namespace(settle=None, yield_=None, ex_coupon_days=0)


def _engine_nodes(nodes=NODES):
    return [CurveNode(tenor_years=n["tenor_years"], zero_rate=n["zero_rate"])
            for n in nodes]


def _parsed_mixed():
    return parse_curve_text(MIXED_CSV, "csv", "curve_text")


def _curve_bodies(spec, extra):
    """One body per curve endpoint with `extra` merged in."""
    return {
        "/api/curve-discount-factors": dict(extra),
        "/api/curve-price": {**spec, **extra},
        "/api/z-spread": {**spec, "target_dirty": 95.0, **extra},
        "/api/curve-price-batch": {"n": 3, "seed": 2, **extra},
    }


def test_mixed_unit_curve_text_matches_all_decimal(client):
    """The percent rows are scaled server-side: identical discount factors,
    and the response's `nodes` carry the parsed rates in decimal (§12a)."""
    r1 = client.post("/api/curve-discount-factors",
                     json={"curve_text": MIXED_CSV, "curve_format": "csv"})
    r2 = client.post("/api/curve-discount-factors",
                     json={"curve_text": ALL_DECIMAL_CSV, "curve_format": "csv"})
    assert r1.status_code == 200 and r2.status_code == 200
    p1 = r1.json()["points"]
    assert p1 == r2.json()["points"]          # exact: units honoured
    assert len(p1) == 100                     # default grid: 0..5, 100 points
    assert r1.json()["nodes"] == [
        {"tenor_years": 1.0, "zero_rate": 0.03},
        {"tenor_years": 2.0, "zero_rate": 0.0325},
        {"tenor_years": 3.0, "zero_rate": 0.035},
        {"tenor_years": 5.0, "zero_rate": 0.045},
    ]


def test_sample_curve_text_discount_factors_strictly_decreasing(client):
    """Regression for the chart bug: the sample's percent rows (3.25, 4.5)
    must be scaled server-side, so the DF curve is strictly decreasing --
    with literal percent values it zig-zagged up at tenors 2 and 5."""
    sample = client.get("/api/sample-curve").json()["content"]
    r = client.post("/api/curve-discount-factors",
                    json={"curve_text": sample, "curve_format": "csv"})
    assert r.status_code == 200
    points = r.json()["points"]
    assert len(points) == 100
    dfs = [p["discount_factor"] for p in points]
    assert all(a > b for a, b in zip(dfs, dfs[1:]))
    assert points[0]["tenor_years"] == 0.0
    assert points[0]["discount_factor"] == 1.0   # DF(0) = 1, exactly
    assert points[-1]["tenor_years"] == 5.0   # last node tenor


@pytest.mark.parametrize("endpoint", CURVE_ENDPOINTS)
def test_nodes_and_curve_text_together_422(client, spec, endpoint):
    extra = {"nodes": NODES, "curve_text": MIXED_CSV, "curve_format": "csv"}
    r = client.post(endpoint, json=_curve_bodies(spec, extra)[endpoint])
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "CLIInputError"
    assert "curve_text" in err["message"]


@pytest.mark.parametrize("endpoint", CURVE_ENDPOINTS)
def test_neither_source_422(client, spec, endpoint):
    r = client.post(endpoint, json=_curve_bodies(spec, {})[endpoint])
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "CLIInputError"
    assert "curve_text" in err["message"]


def test_curve_text_bad_format_422(client):
    r = client.post("/api/curve-discount-factors",
                    json={"curve_text": MIXED_CSV, "curve_format": "xml"})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_curve_text_without_format_422(client):
    r = client.post("/api/curve-discount-factors", json={"curve_text": MIXED_CSV})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_curve_text_parse_error_carries_row_coordinates(client):
    bad = ("tenor_years,zero_rate,rate_unit\n"
           "1,0.03,decimal\n"
           "2,abc,decimal\n")
    r = client.post("/api/curve-discount-factors",
                    json={"curve_text": bad, "curve_format": "csv"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "SchemaError"       # MarketDataError -> 422
    assert "row 3" in err["message"]          # header is row 1


def test_curve_price_via_curve_text_matches_engine(client, spec):
    body = {**spec, "curve_text": MIXED_CSV, "curve_format": "csv",
            "interp": "linear_zero", "spread": 0.01}
    r = client.post("/api/curve-price", json=body)
    assert r.status_code == 200
    inst = _build_instrument(spec)
    settle = _settlement(spec, ENGINE_ARGS)
    expected = curve_price(inst, settle, ZeroCurve(_parsed_mixed()),
                           interp="linear_zero", spread=0.01)
    payload = r.json()
    assert payload["dirty"] == expected.dirty     # exact equality
    assert payload["clean"] == expected.clean


def test_z_spread_via_curve_text_matches_engine(client, spec):
    curve = ZeroCurve(_parsed_mixed())
    inst = _build_instrument(spec)
    settle = _settlement(spec, ENGINE_ARGS)
    target = curve_price(inst, settle, curve,
                         interp="linear_zero", spread=0.0).dirty
    r = client.post("/api/z-spread",
                    json={**spec, "curve_text": MIXED_CSV,
                          "curve_format": "csv", "target_dirty": target})
    assert r.status_code == 200
    expected = solve_z_spread(inst, settle, curve, target,
                              interp="linear_zero")
    payload = r.json()
    assert payload["converged"] is True
    assert payload["spread"] == expected.value    # exact equality


def test_curve_price_batch_via_curve_text_prices_rows(client):
    r = client.post("/api/curve-price-batch",
                    json={"n": 3, "seed": 2, "curve_text": MIXED_CSV,
                          "curve_format": "csv"})
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert len(rows) == 3
    curve = ZeroCurve(_parsed_mixed())
    for bond, row in zip(generate(3, 2), rows):
        inst = _build_instrument(bond)
        settle = _settlement(bond, ENGINE_ARGS)
        y = _yield_val(bond, ENGINE_ARGS)
        cres = curve_price(inst, settle, curve, interp="linear_zero", spread=0.0)
        assert row["status"] == "ok"
        assert row["curve_dirty"] == cres.dirty           # exact equality
        assert row["yield_dirty"] == price(inst, settle, y, 0).dirty