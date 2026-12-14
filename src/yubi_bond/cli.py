"""CLI entry point: python -m yubi_bond.cli.

Reads a JSON bond spec from a file or stdin, prints pricing and risk
metrics.  Deterministic — no randomness, no network.

Usage:
    python -m yubi_bond.cli bond.json
    echo '{"...": ...}' | python -m yubi_bond.cli
"""
from __future__ import annotations

import json
import sys
from datetime import date

from .model import Instrument
from .pricing import price
from .risk import risk
from .solver import solve_yield


def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


def _build_instrument(spec: dict) -> Instrument:
    """Build an Instrument from a JSON spec dict."""
    return Instrument(
        face=float(spec["face"]),
        coupon_rate=float(spec["coupon_rate"]),
        issue_date=_parse_date(spec["issue_date"]),
        maturity_date=_parse_date(spec["maturity_date"]),
        frequency=int(spec.get("frequency", 4)),
        stub_front=spec.get("stub_front", "short"),
        stub_back=spec.get("stub_back", "short"),
        eom=bool(spec.get("eom", False)),
        first_coupon_date=(
            _parse_date(spec["first_coupon_date"])
            if spec.get("first_coupon_date")
            else None
        ),
        day_count=spec.get("day_count", "30/360"),
        calendar=spec.get("calendar", "weekends-only"),
        bd_convention=spec.get("bd_convention", "Following"),
    )


def main(argv: list[str] | None = None) -> int:
    """Entry point.  Returns exit code (0 = success)."""
    argv = argv or sys.argv[1:]

    # Read JSON from file or stdin
    if argv:
        with open(argv[0]) as f:
            spec = json.load(f)
    else:
        spec = json.load(sys.stdin)

    settle = _parse_date(spec["settlement_date"])
    yield_ = float(spec.get("yield", 0.05))
    ex_coupon_days = int(spec.get("ex_coupon_days", 0))

    inst = _build_instrument(spec)

    # Price
    pr = price(inst, settle, yield_, ex_coupon_days)
    print(f"Settlement:       {settle.isoformat()}")
    print(f"Yield:            {yield_:.10f}")
    print(f"Dirty price:      {pr.dirty:.10f}")
    print(f"Clean price:      {pr.clean:.10f}")
    print(f"Accrued:          {pr.accrued:.10f}")
    print(f"Accrued (rounded): {pr.accrued_amount}")
    print(f"Settlement amt:   {pr.settlement_amount}")

    # Risk
    rr = risk(inst, settle, yield_, ex_coupon_days)
    print(f"Macaulay:         {rr.macaulay:.10f}")
    print(f"Modified:         {rr.modified:.10f}")
    print(f"dP/dy:            {rr.dp_dy:.10f}")
    print(f"Convexity:        {rr.convexity:.10f}")
    print(f"DV01:             {rr.dv01:.10f}")
    print(f"Eff. duration:    {rr.effective_duration:.10f}")
    print(f"Elasticity:       {rr.elasticity:.10f}")

    # Yield solver (round-trip: solve for the clean price we just computed)
    if not spec.get("skip_solver", False):
        yr = solve_yield(inst, settle, pr.clean, y0=yield_, ex_coupon_days=ex_coupon_days)
        if yr.converged:
            print(f"Yield (solved):   {yr.value:.10f}  [{yr.method}, {yr.iterations} iters]")
        else:
            print(f"Yield (solved):   FAILED — {yr.reason}")

    return 0


if __name__ == "__main__":
    sys.exit(main())