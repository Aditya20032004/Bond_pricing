"""WEBAPP.md section 13 (chart data): POST /api/price-surface cells and axes,
curve_flows on POST /api/curve-price, and the /api/curve-price-batch series
arrays.

Every equality is exact where the engine is deterministic: surface cells are
the same price() calls; years_to_maturity is recomputed through the day-count
registry and ytm_eff through the yields registry -- independent repo modules,
no formulas copied into the test -- and identical requests give byte-identical
bodies.  Section 13(c): sum(curve_flows pv) == dirty within 1e-12, because the
endpoint reports the very terms curve_price sums.
"""
import argparse
from datetime import timedelta

import pytest

from yubi_bond import daycount
from yubi_bond.curves import ZeroCurve, curve_price
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.pricing import price
from yubi_bond.spec import _build_instrument, _settlement
from yubi_bond.yields import get as get_yield_convention

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]


def _engine_nodes(nodes):
    return [CurveNode(tenor_years=n["tenor_years"], zero_rate=n["zero_rate"])
            for n in nodes]


def _surface_body(spec, lo=0.01, hi=0.09, n_yield=5, n_time=7):
    return {**spec, "yield_lo": lo, "yield_hi": hi,
            "n_yield": n_yield, "n_time": n_time}


def test_surface_cells_match_direct_price_exact(client, spec):
    """20 sampled cells equal direct price() calls with exact equality."""
    body = _surface_body(spec)
    r = client.post("/api/price-surface", json=body)
    assert r.status_code == 200
    out = r.json()
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    n_yield, n_time = body["n_yield"], body["n_time"]
    # axes recomputed independently (day-count registry + the pinned grids)
    span = (inst.maturity_date - settle).days - 1
    dates = [settle + timedelta(days=round(i * span / (n_time - 1)))
             for i in range(n_time)]
    act365f = daycount.get("ACT/365F")
    assert out["dates"] == [d.isoformat() for d in dates]
    assert out["dates"][-1] == \
        (inst.maturity_date - timedelta(days=1)).isoformat()
    yields = [body["yield_lo"] + (body["yield_hi"] - body["yield_lo"]) * j
              / (n_yield - 1) for j in range(n_yield)]
    assert out["yields"] == yields  # exact float round-trip through JSON
    assert out["years_to_maturity"] == [
        act365f.year_fraction(d, inst.maturity_date) for d in dates]
    # every second time row x all yield columns = 4 x 5 = 20 cells
    sample = [(i, j) for i in (0, 2, 4, 6) for j in range(n_yield)]
    assert len(sample) == 20
    for i, j in sample:
        pr = price(inst, dates[i], yields[j])
        assert out["clean"][i][j] == pr.clean   # exact, not approx
        assert out["dirty"][i][j] == pr.dirty


def test_surface_array_shapes(client, spec):
    body = _surface_body(spec, n_yield=6, n_time=4)
    out = client.post("/api/price-surface", json=body).json()
    assert len(out["yields"]) == 6
    assert len(out["dates"]) == 4
    assert len(out["years_to_maturity"]) == 4
    assert len(out["clean"]) == 4 and all(len(row) == 6 for row in out["clean"])
    assert len(out["dirty"]) == 4 and all(len(row) == 6 for row in out["dirty"])
    # canonical spec settles mid-life: every cell prices, none null
    assert out["failed"] == 0
    assert all(v is not None
               for row in out["clean"] + out["dirty"] for v in row)


def test_surface_failed_cells_null_and_counted(client, spec):
    # f = 2 canonical: street pricing needs 1 + y/2 > 0, i.e. y > -2; all
    # three grid yields are below -> every cell is null and counted.
    body = _surface_body(spec, lo=-5.0, hi=-4.5, n_yield=3, n_time=3)
    out = client.post("/api/price-surface", json=body).json()
    assert out["failed"] == 9
    assert all(v is None for row in out["clean"] for v in row)
    assert all(v is None for row in out["dirty"] for v in row)


@pytest.mark.parametrize("override", [
    {"n_yield": 61},                                     # above the 2..60 cap
    {"n_time": 61},
    {"yield_lo": 0.05, "yield_hi": 0.01},                # lo >= hi
    {"yield_lo": 0.05, "yield_hi": 0.05},
    {"settlement_date": "2019-12-15"},                   # before issue 2020-01-15
])
def test_surface_422_inputs(client, spec, override):
    base = {**spec, "yield_lo": 0.01, "yield_hi": 0.09,
            "n_yield": 5, "n_time": 5}
    r = client.post("/api/price-surface", json={**base, **override})
    assert r.status_code == 422


def test_curve_flows_pv_sums_to_dirty(client, spec):
    body = {**spec, "nodes": NODES, "interp": "linear_zero", "spread": 0.01}
    out = client.post("/api/curve-price", json=body).json()
    args = argparse.Namespace(settle=None)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    curve = ZeroCurve(_engine_nodes(NODES))
    res = curve_price(inst, settle, curve, interp="linear_zero", spread=0.01)
    # existing fields unchanged: exact against a direct engine call
    assert out["dirty"] == res.dirty
    assert out["clean"] == res.clean
    flows = out["curve_flows"]
    assert flows  # non-vacuous
    assert all(set(f) == {"date", "t_years", "amount", "df", "pv"} for f in flows)
    assert abs(sum(f["pv"] for f in flows) - res.dirty) <= 1e-12
    # df comes from the curve itself, not a copied formula
    assert all(f["df"] == curve.df(f["t_years"], "linear_zero") for f in flows)
    # same flows as the price: dates align with the payload's flows field
    assert [f["date"] for f in flows] == [f["date"] for f in out["flows"]]


def test_series_arrays_parallel(client):
    body = {"n": 12, "seed": 99, "nodes": NODES, "limit": 200}
    r = client.post("/api/curve-price-batch", json=body)
    assert r.status_code == 200
    out = r.json()
    series = out["series"]
    n_ok = len(series["id"])
    assert n_ok == out["summary"]["z_spread"]["ok"]  # parallel to ok rows
    assert n_ok > 0  # non-vacuous
    for key in ("maturity_years", "z_spread", "ytm_eff", "coupon_rate",
                "day_count", "type", "face", "frequency"):
        assert key in series, f"series missing {key}"
        assert len(series[key]) == n_ok               # same length as id (13a)
    conv = get_yield_convention("effective_annual")
    k = 0
    for row in out["rows"]:  # offset=0, limit=200 >= n: the whole corpus
        if row["status"] != "ok":
            continue
        assert series["ytm_eff"][k] == conv.from_street(
            row["yield"], row["frequency"])            # registry conversion
        assert series["coupon_rate"][k] == row["coupon_rate"]
        assert series["day_count"][k] == row["day_count"]
        assert series["type"][k] == str(row.get("type", "fixed_rate"))
        assert series["face"][k] == row["face"]
        assert series["frequency"][k] == row["frequency"]  # H4 alignment
        k += 1
    assert k == n_ok  # alignment: extras walked exactly the ok rows


def test_chart_data_deterministic(client, spec):
    s_body = _surface_body(spec)
    a = client.post("/api/price-surface", json=s_body)
    b = client.post("/api/price-surface", json=s_body)
    assert a.status_code == b.status_code == 200
    assert a.content == b.content                     # byte-identical
    c_body = {**spec, "nodes": NODES, "interp": "linear_zero", "spread": 0.01}
    c1 = client.post("/api/curve-price", json=c_body)
    c2 = client.post("/api/curve-price", json=c_body)
    assert c1.status_code == c2.status_code == 200
    assert c1.content == c2.content
    d_body = {"n": 8, "seed": 7, "nodes": NODES}
    d1 = client.post("/api/curve-price-batch", json=d_body)
    d2 = client.post("/api/curve-price-batch", json=d_body)
    assert d1.status_code == d2.status_code == 200
    assert d1.content == d2.content