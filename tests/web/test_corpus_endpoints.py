"""F1 addendum endpoints (WEBAPP.md section 11): /api/corpus-bonds,
/api/curve-price-batch, /api/sample-curve.

Every assertion pins the addendum plus the interpretation decisions recorded
in AI_AUDIT_LOG.md: rows are the CLI batch item format plus status fields;
corpus-bonds prices only the page through the /api/batch code path (exact
equality against direct engine calls); curve-price-batch summarizes the whole
corpus -- hash = run.py's canonical serialization over run.py-shaped rows
carrying the curve prices -- and returns the page; out-of-range limit/n,
invalid curve input and NaN literals all answer 422.
"""
import argparse
import json
from pathlib import Path

import pytest

from yubi_bond.corpus import generate
from yubi_bond.curves import ZeroCurve, curve_price
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.pricing import price
from yubi_bond.report import _batch_output_sha256
from yubi_bond.spec import _build_instrument, _settlement, _yield_val

REPO = Path(__file__).resolve().parents[2]
JSON_HEADER = {"Content-Type": "application/json"}

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]

#: The corpus bond fields a row must carry unchanged (CLI batch item format;
#: settlement and yield included so the row can go to any other endpoint).
BOND_FIELDS = ("id", "face", "coupon_rate", "issue_date", "maturity_date",
               "settlement_date", "frequency", "day_count", "amortization",
               "yield")


def _engine_args():
    return argparse.Namespace(settle=None, yield_=None, ex_coupon_days=0)


def _engine_price(bond):
    """Direct engine call on one corpus bond -- the /api/batch code path."""
    args = _engine_args()
    inst = _build_instrument(bond)
    settle = _settlement(bond, args)
    y = _yield_val(bond, args)
    return price(inst, settle, y, 0)


def _engine_curve(bond):
    """Direct (yield price, curve price) pair for one corpus bond."""
    args = _engine_args()
    inst = _build_instrument(bond)
    settle = _settlement(bond, args)
    y = _yield_val(bond, args)
    curve = ZeroCurve([CurveNode(tenor_years=n["tenor_years"],
                                 zero_rate=n["zero_rate"]) for n in NODES])
    return (price(inst, settle, y, 0),
            curve_price(inst, settle, curve, interp="linear_zero", spread=0.0))


def _assert_error(r, status, type_name):
    assert r.status_code == status
    body = r.json()
    assert body["error"]["type"] == type_name
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["message"]


# --------------------------------------------------------------- corpus-bonds

def test_corpus_bonds_matches_engine_exactly(client):
    r = client.post("/api/corpus-bonds", json={"n": 6, "seed": 99})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 6
    assert body["offset"] == 0 and body["limit"] == 50  # section-11 defaults
    rows = body["rows"]
    assert len(rows) == 6
    corpus = generate(6, 99)
    for row, bond in zip(rows, corpus):
        for field in BOND_FIELDS:
            assert row[field] == bond[field]  # the row IS the batch item
        assert row["status"] == "ok" and row["reason"] is None
        pr = _engine_price(bond)
        assert row["dirty"] == pr.dirty    # exact equality (section 8)
        assert row["clean"] == pr.clean
        assert row["accrued"] == pr.accrued


def test_corpus_bond_row_sends_unchanged_to_price(client):
    """Section 11: settlement+yield in the row let it go to any endpoint."""
    r = client.post("/api/corpus-bonds", json={"n": 3, "seed": 9})
    assert r.status_code == 200
    row = r.json()["rows"][0]
    p = client.post("/api/price", json=row)  # the row itself, unchanged
    assert p.status_code == 200
    body = p.json()
    assert body["dirty"] == row["dirty"]    # same instrument -> same value
    assert body["clean"] == row["clean"]
    assert body["accrued"] == row["accrued"]


def test_corpus_bonds_defaults(client):
    r = client.post("/api/corpus-bonds", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1000        # default n
    assert body["offset"] == 0 and body["limit"] == 50
    rows = body["rows"]
    assert len(rows) == 50              # default limit; only the page priced
    # default amortizing_share 0.0 -> bullet-only corpus
    assert all(row["amortization"] == "bullet" for row in rows)
    assert all(row["status"] == "ok" for row in rows)


def test_corpus_bonds_page_two_slices_large_page(client):
    req = {"n": 10, "seed": 5}
    big = client.post("/api/corpus-bonds", json={**req, "offset": 0, "limit": 10})
    page2 = client.post("/api/corpus-bonds", json={**req, "offset": 5, "limit": 5})
    assert big.status_code == page2.status_code == 200
    assert big.json()["rows"][5:10] == page2.json()["rows"]


def test_corpus_bonds_offset_beyond_total_empty_rows(client):
    r = client.post("/api/corpus-bonds", json={"n": 4, "seed": 2, "offset": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["rows"] == []
    assert body["total"] == 4


def test_corpus_bonds_amortizing_share_produces_amortizing_rows(client):
    r = client.post("/api/corpus-bonds",
                    json={"n": 12, "seed": 3, "amortizing_share": 1.0,
                          "offset": 0, "limit": 12})
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert len(rows) == 12
    assert all(row["amortization"] == "equal" for row in rows)
    assert all(row["status"] == "ok" for row in rows)
    # Pinned nuance: the spec path does not consume the corpus "amortization"
    # field (run.py's _build passes it to Instrument directly), so an
    # amortizing-labeled row prices exactly as a direct /api/batch call does.
    assert rows[0]["dirty"] == _engine_price(generate(12, 3, 1.0)[0]).dirty


def test_corpus_bonds_deterministic(client):
    body = {"n": 6, "seed": 7, "amortizing_share": 0.5, "offset": 1, "limit": 3}
    r1 = client.post("/api/corpus-bonds", json=body)
    r2 = client.post("/api/corpus-bonds", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical (section 5)


@pytest.mark.parametrize("body", [
    {"n": 20001},          # over the section-11 corpus cap
    {"n": 0},              # below minimum
    {"limit": 201},        # over the section-11 page cap
    {"limit": 0},
    {"offset": -1},
    {"amortizing_share": 1.5},
    {"amortizing_share": -0.1},
    {"seed": "abc"},
])
def test_corpus_bonds_invalid_params_422(client, body):
    r = client.post("/api/corpus-bonds", json=body)
    _assert_error(r, 422, "CLIInputError")


def test_corpus_bonds_nan_422(client):
    raw = json.dumps({"n": 4, "amortizing_share": float("nan")})
    assert "NaN" in raw  # sanity: python json emits the non-standard literal
    r = client.post("/api/corpus-bonds", content=raw.encode(),
                    headers=JSON_HEADER)
    _assert_error(r, 422, "NonFiniteError")


# ----------------------------------------------------------- curve-price-batch

def test_curve_price_batch_matches_engine_exactly(client):
    r = client.post("/api/curve-price-batch",
                    json={"n": 8, "seed": 11, "nodes": NODES,
                          "offset": 6, "limit": 2})
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert len(rows) == 2               # the page, not the corpus
    corpus = generate(8, 11)
    for row, bond in zip(rows, corpus[6:]):
        for field in BOND_FIELDS:
            assert row[field] == bond[field]
        assert row["status"] == "ok" and row["reason"] is None
        pr, cres = _engine_curve(bond)
        assert row["curve_dirty"] == cres.dirty    # exact equality (section 8)
        assert row["curve_clean"] == cres.clean
        assert row["accrued"] == cres.accrued
        assert row["yield_dirty"] == pr.dirty
        assert row["diff"] == cres.dirty - pr.dirty


def test_curve_price_batch_summary_covers_whole_corpus(client):
    n, seed = 8, 11
    r = client.post("/api/curve-price-batch",
                    json={"n": n, "seed": seed, "nodes": NODES})
    assert r.status_code == 200
    summary = r.json()["summary"]
    assert summary["count"] == n        # whole corpus, not the page
    assert summary["failures"] == 0
    # Canonical serialization: run.py-shaped rows carrying the curve prices.
    canonical = []
    for bond in generate(n, seed):
        _pr, cres = _engine_curve(bond)
        canonical.append({"id": bond["id"], "status": "priced",
                          "clean": cres.clean, "dirty": cres.dirty,
                          "accrued": cres.accrued})
    assert summary["sha256"] == _batch_output_sha256(canonical)


def test_curve_price_batch_deterministic(client):
    body = {"n": 5, "seed": 4, "nodes": NODES, "interp": "linear_zero",
            "spread": 0.01, "offset": 1, "limit": 2}
    r1 = client.post("/api/curve-price-batch", json=body)
    r2 = client.post("/api/curve-price-batch", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content     # byte-identical bodies
    # same corpus parameters -> same whole-corpus summary
    assert r1.json()["summary"] == r2.json()["summary"]


def test_curve_price_batch_page_two_slices_large_page(client):
    req = {"n": 8, "seed": 4, "nodes": NODES}
    big = client.post("/api/curve-price-batch", json={**req, "offset": 0, "limit": 8})
    page2 = client.post("/api/curve-price-batch", json={**req, "offset": 3, "limit": 3})
    assert big.status_code == page2.status_code == 200
    assert big.json()["rows"][3:6] == page2.json()["rows"]


def test_curve_price_batch_offset_beyond_total_empty_rows(client):
    r = client.post("/api/curve-price-batch",
                    json={"n": 3, "seed": 2, "nodes": NODES, "offset": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["rows"] == []
    assert body["summary"]["count"] == 3


def test_curve_price_batch_n_over_limit_422(client):
    r = client.post("/api/curve-price-batch",
                    json={"n": 5001, "nodes": NODES})  # over the section-11 cap
    _assert_error(r, 422, "CLIInputError")


def test_curve_price_batch_limit_over_200_422(client):
    r = client.post("/api/curve-price-batch",
                    json={"n": 3, "nodes": NODES, "limit": 201})
    _assert_error(r, 422, "CLIInputError")


def test_curve_price_batch_invalid_curve_422(client):
    # non-monotone tenors -> ZeroCurve's own guard -> PricingError
    r = client.post("/api/curve-price-batch", json={"n": 3, "nodes": [
        {"tenor_years": 2.0, "zero_rate": 0.03},
        {"tenor_years": 1.0, "zero_rate": 0.04}]})
    _assert_error(r, 422, "PricingError")
    # nodes not a list -> CLIInputError
    r = client.post("/api/curve-price-batch", json={"n": 3, "nodes": "nope"})
    _assert_error(r, 422, "CLIInputError")
    # unknown interp mode -> the engine's own guard, pre-checked before pricing
    r = client.post("/api/curve-price-batch",
                    json={"n": 3, "nodes": NODES, "interp": "cubic"})
    _assert_error(r, 422, "PricingError")


def test_curve_price_batch_nan_422(client):
    raw = json.dumps({"n": 4, "nodes": NODES, "spread": float("nan")})
    assert "NaN" in raw
    r = client.post("/api/curve-price-batch", content=raw.encode(),
                    headers=JSON_HEADER)
    _assert_error(r, 422, "NonFiniteError")


# --------------------------------------------------------------- sample-curve

def test_sample_curve_content_equals_file(client):
    r = client.get("/api/sample-curve")
    assert r.status_code == 200
    body = r.json()
    assert body["format"] == "csv"
    expected = (REPO / "data" / "sample" / "curve.csv").read_text(
        encoding="utf-8")
    assert body["content"] == expected


def test_sample_curve_deterministic(client):
    r1 = client.get("/api/sample-curve")
    r2 = client.get("/api/sample-curve")
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical