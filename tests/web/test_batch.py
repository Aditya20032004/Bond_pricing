"""POST /api/batch (WEBAPP.md sections 3, 5 and 8).

Happy path with an exact-equality mirror of cli.cmd_batch's per-item engine
loop, the top-level flag equivalents (--settle/--yield/--ex-coupon-days),
the 10,000-bond limit (422), NaN rejection, and byte-level determinism.
Nothing here writes files: bodies travel through the cached scope buffer
like every other endpoint.
"""
import argparse
import json

from yubi_bond.errors import YubiError
from yubi_bond.pricing import price
from yubi_bond.report import _batch_output_sha256
from yubi_bond.spec import CLIInputError, _build_instrument, _settlement, _yield_val

SECOND_BOND = {
    "id": "WEB-TEST-BATCH-2",
    "type": "fixed_rate",
    "face": 1000.0,
    "coupon_rate": 0.045,
    "issue_date": "2021-03-01",
    "maturity_date": "2029-03-01",
    "frequency": 4,
    "day_count": "30/360",
    "settlement_date": "2024-06-15",
    "yield": 0.052,
}
BROKEN = {"id": "WEB-TEST-BAD", "face": 100.0}  # missing coupon_rate & friends


def _engine_batch(bonds, settle=None, yield_=None):
    """Mirror of cmd_batch's per-item loop -- the route's exact arguments."""
    args = argparse.Namespace(settle=settle, yield_=yield_, ex_coupon_days=0)
    rows = []
    for i, spec in enumerate(bonds, 1):
        if not isinstance(spec, dict):
            rows.append({"index": i, "id": None, "status": "error",
                         "error": "bond spec must be a JSON object"})
            continue
        try:
            inst = _build_instrument(spec)
            settle_d = _settlement(spec, args)
            y = _yield_val(spec, args)
            pr = price(inst, settle_d, y, 0)
            rows.append({
                "index": i, "id": spec.get("id"), "status": "ok",
                "settlement": settle_d.isoformat(), "yield": y,
                "face": inst.face, "coupon_rate": inst.coupon_rate,
                "maturity": inst.maturity_date.isoformat(),
                "clean": pr.clean, "dirty": pr.dirty, "accrued": pr.accrued,
            })
        except (CLIInputError, YubiError, ValueError, ArithmeticError) as e:
            rows.append({"index": i, "id": spec.get("id"), "status": "error",
                         "error": str(e)})
    return rows


def test_batch_matches_engine_exactly(client, spec):
    bonds = [spec, SECOND_BOND, BROKEN]
    r = client.post("/api/batch", json={"bonds": bonds})
    assert r.status_code == 200
    body = r.json()
    expected = _engine_batch(bonds)
    assert body["rows"] == expected  # exact: every number and every reason
    summary = body["summary"]
    assert summary["count"] == 3
    assert summary["failures"] == 1
    # run.py's canonical batch serialization (section 3)
    assert summary["sha256"] == _batch_output_sha256(expected)
    err_row = body["rows"][2]
    assert err_row["status"] == "error" and err_row["error"]  # reason present


def test_batch_flag_equivalents(client, spec):
    bare = {k: v for k, v in spec.items()
            if k not in ("settlement_date", "yield")}
    r = client.post("/api/batch", json={
        "bonds": [bare], "settlement": "2024-06-15", "yield": 0.06,
    })
    assert r.status_code == 200
    assert r.json()["rows"] == _engine_batch(
        [bare], settle="2024-06-15", yield_=0.06)


def test_batch_missing_bonds_422(client):
    r = client.post("/api/batch", json={})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_batch_over_limit_422(client):
    bonds = [{"id": "x"}] * 10001  # one over MAX_BATCH_BONDS; rejected before pricing
    r = client.post("/api/batch", json={"bonds": bonds})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_batch_nan_body_422(client, spec):
    # httpx refuses to serialise NaN (allow_nan=False client-side); the
    # python-extended literal is sent as raw text -- exactly what a
    # hand-rolled client sends, and what section 5 forbids server-side.
    items = {k: v for k, v in spec.items() if k != "coupon_rate"}
    parts = ", ".join(f'"{k}": {json.dumps(v)}' for k, v in items.items())
    body = f'{{"bonds": [{{{parts}, "coupon_rate": NaN}}]}}'.encode()
    r = client.post("/api/batch", content=body,
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "NonFiniteError"


def test_batch_deterministic(client, spec):
    body = {"bonds": [spec, SECOND_BOND, BROKEN]}
    r1 = client.post("/api/batch", json=body)
    r2 = client.post("/api/batch", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content  # byte-identical (section 8)