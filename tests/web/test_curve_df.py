"""POST /api/curve-discount-factors (WEBAPP.md section 6.5 data source).

The W4 addition that lets the Curves view draw discount factors without any
financial math in the frontend (section 0 rule 6): exact equality against
ZeroCurve.df built from the same CurveNode objects, both interpolation modes,
the node formula DF(t) = (1 + z) ** (-t) computed in Python (never by hand),
the 422 mappings (empty nodes, bad interp, non-increasing tenors) and
byte-level determinism.
"""
from yubi_bond.curves import ZeroCurve
from yubi_bond.marketdata_rows import CurveNode

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]


def _engine_points(nodes, interp):
    curve = ZeroCurve([CurveNode(tenor_years=n["tenor_years"], zero_rate=n["zero_rate"])
                       for n in nodes])
    return [{"tenor_years": n["tenor_years"],
             "discount_factor": curve.df(n["tenor_years"], interp)}
            for n in nodes]


def test_discount_factors_match_engine(client):
    r = client.post("/api/curve-discount-factors",
                    json={"nodes": NODES, "interp": "linear_zero"})
    assert r.status_code == 200
    assert r.json()["points"] == _engine_points(NODES, "linear_zero")


def test_discount_factors_loglinear_at_nodes(client):
    # At node tenors both modes give the node formula (1 + z) ** (-t).
    r = client.post("/api/curve-discount-factors",
                    json={"nodes": NODES, "interp": "loglinear_df"})
    assert r.status_code == 200
    points = r.json()["points"]
    assert points == _engine_points(NODES, "loglinear_df")
    for node, point in zip(NODES, points):
        assert point["discount_factor"] == (1.0 + node["zero_rate"]) ** (-node["tenor_years"])


def test_discount_factors_default_interp(client):
    r = client.post("/api/curve-discount-factors", json={"nodes": NODES})
    assert r.status_code == 200
    assert r.json()["points"] == _engine_points(NODES, "linear_zero")


def test_discount_factors_empty_nodes_422(client):
    r = client.post("/api/curve-discount-factors", json={"nodes": []})
    assert r.status_code == 422  # ZeroCurve: at least one node
    assert r.json()["error"]["type"] == "PricingError"


def test_discount_factors_bad_interp_422(client):
    r = client.post("/api/curve-discount-factors",
                    json={"nodes": NODES, "interp": "cubic"})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "PricingError"


def test_discount_factors_non_increasing_tenors_422(client):
    bad = [{"tenor_years": 5.0, "zero_rate": 0.03},
           {"tenor_years": 1.0, "zero_rate": 0.04}]
    r = client.post("/api/curve-discount-factors", json={"nodes": bad})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "PricingError"
    assert "strictly increasing" in err["message"]


def test_discount_factors_deterministic(client):
    body = {"nodes": NODES, "interp": "linear_zero"}
    r1 = client.post("/api/curve-discount-factors", json=body)
    r2 = client.post("/api/curve-discount-factors", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical (section 8)