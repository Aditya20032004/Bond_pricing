"""WEBAPP.md §12b: curve-price-batch z-spread analytics.

Rows gain `maturity_years` (ACT/365F from settlement to maturity, via the
day-count module) and `z_spread` (solve_z_spread against the row's
yield-priced dirty price; a failed solve -> z_spread null + reason + status
failed).  The response gains summary.z_spread / summary.price_diff, a
histogram (30 equal-width bins), series (id/maturity_years/z_spread for
ALL ok bonds in the corpus, not only the page) and buckets (fixed maturity
ranges).  Percentiles use linear interpolation (the numpy default); all
statistics are computed server-side.  Existing fields are unchanged.
"""
import argparse
import math

import numpy as np

from yubi_bond import daycount
from yubi_bond.corpus import generate
from yubi_bond.curves import ZeroCurve, curve_price, solve_z_spread
from yubi_bond.marketdata_rows import CurveNode
from yubi_bond.report import _batch_output_sha256
from yubi_bond.spec import _build_instrument, _settlement

NODES = [
    {"tenor_years": 1.0, "zero_rate": 0.03},
    {"tenor_years": 5.0, "zero_rate": 0.035},
    {"tenor_years": 10.0, "zero_rate": 0.04},
]

# Probe (scratch, this step): every bond of generate(60, 11) prices and its
# z-solve converges, so ok == count for the analytics fixtures.
N_ANALYTICS = 60       # above the default page limit of 50
SEED_ANALYTICS = 11

BUCKET_BOUNDS = [(0.0, 2.0), (2.0, 5.0), (5.0, 10.0), (10.0, 20.0), (20.0, None)]
TOL = 1e-12

ENGINE_ARGS = argparse.Namespace(settle=None, yield_=None, ex_coupon_days=0)


def _engine_nodes():
    return [CurveNode(tenor_years=n["tenor_years"], zero_rate=n["zero_rate"])
            for n in NODES]


def _post_corpus(client, n=N_ANALYTICS, seed=SEED_ANALYTICS, **extra):
    r = client.post("/api/curve-price-batch",
                    json={"nodes": NODES, "n": n, "seed": seed, **extra})
    assert r.status_code == 200
    return r.json()


def _close(a, b):
    assert math.isclose(a, b, rel_tol=0.0, abs_tol=TOL)


def test_row_z_spread_and_maturity_years_match_engine_exactly(client):
    """Each row's z_spread equals a direct solve_z_spread call (exact), and
    maturity_years equals ACT/365F settlement -> maturity via the day-count
    module (exact)."""
    corpus = generate(8, 11)
    body = _post_corpus(client, 8, 11)
    assert len(body["rows"]) == 8
    curve = ZeroCurve(_engine_nodes())
    dc = daycount.get("ACT/365F")
    for bond, row in zip(corpus, body["rows"]):
        assert row["status"] == "ok" and row["reason"] is None
        inst = _build_instrument(bond)
        settle = _settlement(bond, ENGINE_ARGS)
        zyr = solve_z_spread(inst, settle, curve, row["yield_dirty"],
                             interp="linear_zero")
        assert zyr.converged and zyr.value is not None
        assert row["z_spread"] == zyr.value           # exact equality
        expected_my = dc.year_fraction(settle, inst.maturity_date)
        assert row["maturity_years"] == expected_my   # exact equality


def test_summary_statistics_match_numpy(client):
    """summary.z_spread / summary.price_diff equal numpy's statistics at
    1e-12 (percentiles: linear interpolation, the numpy default)."""
    body = _post_corpus(client, limit=200)      # whole corpus on the page
    assert body["summary"]["failures"] == 0
    zs = body["series"]["z_spread"]
    assert len(zs) == N_ANALYTICS
    zsum = body["summary"]["z_spread"]
    assert zsum["count"] == N_ANALYTICS
    assert zsum["ok"] == N_ANALYTICS
    assert zsum["failed"] == 0
    for p, key in ((5, "p05"), (25, "p25"), (75, "p75"), (95, "p95")):
        _close(zsum[key], float(np.percentile(zs, p)))   # default: linear
    _close(zsum["mean"], float(np.mean(zs)))
    _close(zsum["median"], float(np.median(zs)))
    _close(zsum["std"], float(np.std(zs)))               # population std
    assert zsum["min"] == min(zs)
    assert zsum["max"] == max(zs)
    diffs = [row["diff"] for row in body["rows"]]
    dsum = body["summary"]["price_diff"]
    _close(dsum["mean"], float(np.mean(diffs)))
    _close(dsum["median"], float(np.median(diffs)))
    assert dsum["min"] == min(diffs)
    assert dsum["max"] == max(diffs)


def test_histogram_equal_width_bins_sum_to_ok_count(client):
    body = _post_corpus(client)
    hist = body["histogram"]
    edges, counts = hist["edges"], hist["counts"]
    assert len(edges) == 31 and len(counts) == 30
    ok = body["summary"]["z_spread"]["ok"]
    assert sum(counts) == ok
    zs = body["series"]["z_spread"]
    lo, hi = min(zs), max(zs)
    assert edges[0] == lo and edges[-1] == hi
    width = (hi - lo) / 30.0
    for w in (b - a for a, b in zip(edges, edges[1:])):
        _close(w, width)
    # Documented binning rule: [edges[i], edges[i+1]), last bin closed at max.
    expected = [0] * 30
    for v in zs:
        idx = 29
        for i in range(30):
            if v < edges[i + 1]:
                idx = i
                break
        expected[idx] += 1
    assert counts == expected


def test_series_covers_whole_corpus_beyond_the_page(client):
    corpus = generate(N_ANALYTICS, SEED_ANALYTICS)
    body = _post_corpus(client, limit=50)
    assert len(body["rows"]) == 50                    # the page...
    series = body["series"]
    assert series["id"] == [b["id"] for b in corpus]  # ...vs the whole corpus
    assert len(series["maturity_years"]) == N_ANALYTICS
    assert len(series["z_spread"]) == N_ANALYTICS
    assert all(z is not None for z in series["z_spread"])
    assert body["summary"]["z_spread"]["ok"] == N_ANALYTICS
    assert series["id"][-1] != body["rows"][-1]["id"]   # past the page


def test_buckets_sum_to_ok_count_and_match_series(client):
    body = _post_corpus(client)
    buckets = body["buckets"]
    assert len(buckets) == 5
    ok = body["summary"]["z_spread"]["ok"]
    assert sum(b["count"] for b in buckets) == ok
    series = body["series"]
    for bucket, (lo, hi) in zip(buckets, BUCKET_BOUNDS):
        members = [z for my, z in zip(series["maturity_years"], series["z_spread"])
                   if my >= lo and (hi is None or my < hi)]
        assert bucket["count"] == len(members)
        if members:
            _close(bucket["mean"], sum(members) / len(members))
            s = sorted(members)
            mid = len(s) // 2
            expected_med = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2.0
            _close(bucket["median"], expected_med)
            assert bucket["min"] == min(members)
            assert bucket["max"] == max(members)
        else:
            for key in ("mean", "median", "min", "max"):
                assert bucket[key] is None


def test_curve_price_batch_with_analytics_is_deterministic(client):
    body = {"nodes": NODES, "n": N_ANALYTICS, "seed": SEED_ANALYTICS}
    r1 = client.post("/api/curve-price-batch", json=body)
    r2 = client.post("/api/curve-price-batch", json=body)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.content == r2.content          # byte-identical bodies


def test_existing_summary_fields_unchanged(client):
    """count/failures/sha256 keep their §11 meaning and values (§12b:
    existing fields are unchanged)."""
    n, seed = 8, 11
    r = client.post("/api/curve-price-batch",
                    json={"nodes": NODES, "n": n, "seed": seed})
    assert r.status_code == 200
    summary = r.json()["summary"]
    assert summary["count"] == n             # whole corpus, not the page
    assert summary["failures"] == 0
    canonical = []
    curve = ZeroCurve(_engine_nodes())
    for bond in generate(n, seed):
        inst = _build_instrument(bond)
        settle = _settlement(bond, ENGINE_ARGS)
        cres = curve_price(inst, settle, curve, interp="linear_zero", spread=0.0)
        canonical.append({"id": bond["id"], "status": "priced",
                          "clean": cres.clean, "dirty": cres.dirty,
                          "accrued": cres.accrued})
    assert summary["sha256"] == _batch_output_sha256(canonical)