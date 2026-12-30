"""POST /api/yield (WEBAPP.md sections 2, 3 and 8).

The solved yield must equal solve_yield()'s value with EXACT equality; a
solver failure result maps to 409 (section 4: valid input, no solution).
"""
import argparse

from yubi_bond.solver import solve_yield
from yubi_bond.spec import (
    _build_instrument,
    _settlement,
    _target_price,
    _yield_convention,
    start_yield,
)


def _solve(spec):
    """Direct engine call mirroring the route's arguments exactly."""
    args = argparse.Namespace(settle=None, yield_=None, price=None, ex_coupon_days=0)
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    target = _target_price(spec, args)
    y0 = start_yield(spec)
    conv = _yield_convention(spec)
    return solve_yield(inst, settle, target, y0=y0, ex_coupon_days=0, yield_convention=conv), target, settle


def test_yield_matches_solver_exactly(client, spec):
    spec["price"] = 102.0
    r = client.post("/api/yield", json=spec)
    assert r.status_code == 200
    body = r.json()
    yr, target, settle = _solve(spec)
    assert body["yield"] == yr.value  # EXACT equality
    assert body["converged"] is True
    assert body["method"] == yr.method
    assert body["iterations"] == yr.iterations
    assert body["residual"] == yr.residual
    assert body["target_price"] == target
    assert body["settlement"] == settle.isoformat()
    assert body["bond_id"] == spec["id"]


def test_yield_409_when_solver_fails(client, spec):
    """Settling ON the maturity date: the price is flat there, yield indeterminate.

    Valid input, but the solver finds no solution -> section 4 maps that to
    409, and the message carries the solver's own reason.
    """
    spec["settlement_date"] = "2030-01-15"  # the maturity date itself
    spec["price"] = 100.0
    r = client.post("/api/yield", json=spec)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["type"] == "SolverError"
    # the message equals what the direct engine call reports
    yr, _target, _settle = _solve(spec)
    assert not yr.converged
    assert err["message"] == f"yield solve failed: {yr.reason}"


def test_yield_missing_target_422(client, spec):
    r = client.post("/api/yield", json=spec)  # no "price" key
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_yield_rate_unit_start_guess(client, spec):
    """Section 2: rate_unit also scales the 'yield' start guess."""
    spec["price"] = 102.0
    twin = dict(spec)
    # same instrument + same start guess (5 percent = 0.05 decimal) -> same solve
    pct = dict(spec, coupon_rate=5, **{"yield": 5, "rate_unit": "percent"})
    r_pct = client.post("/api/yield", json=pct)
    r_dec = client.post("/api/yield", json=twin)
    assert r_pct.status_code == 200 and r_dec.status_code == 200
    # same start guess -> same solve -> byte-identical responses
    assert r_pct.content == r_dec.content


def test_yield_deterministic_bytes(client, spec):
    spec["price"] = 102.0
    b1 = client.post("/api/yield", json=spec).content
    b2 = client.post("/api/yield", json=spec).content
    assert b1 == b2