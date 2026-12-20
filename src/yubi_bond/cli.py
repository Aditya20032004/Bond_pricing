"""Command-line interface for yubi_bond (PHASE 5b).

Subcommands: price, yield, schedule, risk, batch, curve-price, z-spread, ingest.
Options: --format {table,json}, --settle, --yield, --price, --ex-coupon-days.
Curve subcommands (PHASE 3b, additive): --curve, --settlement, --interp,
--spread, --target-dirty.  The engine core price path is untouched.
Typed errors print ONE clear line to stderr (no traceback).
Exit codes: 0 success, 1 solver failure, 2 invalid input.
Standard library only (argparse, json, math, time, datetime, decimal).

Usage:
    python -m yubi_bond.cli price bond.json
    python -m yubi_bond.cli price bond.json --format json
    python -m yubi_bond.cli yield bond.json --price 100 --settle 2022-08-30
    python -m yubi_bond.cli schedule bond.json
    python -m yubi_bond.cli risk bond.json --yield 0.05
    python -m yubi_bond.cli batch batch.json --format json
    python -m yubi_bond.cli curve-price bond.json --curve data/sample/curve.csv --settlement 2025-07-15
    python -m yubi_bond.cli z-spread bond.json --curve data/sample/curve.csv --settlement 2025-07-15 --target-dirty 98.42
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date
from typing import Any, Optional

from .curves import INTERP_MODES, ZeroCurve, curve_price, solve_z_spread
from .errors import PricingError, ScheduleError, SolverError, YubiError
from .instruments import get as get_instrument_type, list_instrument_types
from .marketdata import join_quotes, load_bonds, load_curve, load_quotes
from .model import Instrument
from .pricing import price, settle_flows
from .risk import risk
from .schedule import build_schedule
from .solver import solve_yield
from .yields import get as get_yield_convention, list_yield_conventions


class CLIInputError(Exception):
    """Invalid user input; maps to exit code 2."""


# --------------------------------------------------------------------------- #
# Error / input helpers
# --------------------------------------------------------------------------- #
def _err(msg: str) -> None:
    """Print one clear error line to stderr (no traceback)."""
    print(f"error: {msg}", file=sys.stderr)


def _parse_date(s: Any) -> date:
    if isinstance(s, date):
        return s
    try:
        return date.fromisoformat(str(s))
    except (ValueError, TypeError) as e:
        raise CLIInputError(f"invalid date {s!r}: {e}") from e


def _build_instrument(spec: dict) -> Instrument:
    """Build an Instrument from a JSON spec dict; bad fields -> CLIInputError.

    Optional "type" selects the instrument-type factory (default
    "fixed_rate"); the factory pins the amortization scheme and, for
    "zero_coupon", forces coupon_rate to 0.0 (rejecting a nonzero value).
    Optional "principal_fractions" feeds "amortizing_custom".
    """
    type_name = str(spec.get("type", "fixed_rate"))
    try:
        factory = get_instrument_type(type_name)
    except KeyError:
        raise CLIInputError(
            f"unknown instrument type {type_name!r}; "
            f"registered: {list_instrument_types()}"
        ) from None
    try:
        params = {
            "face": float(spec["face"]),
            "coupon_rate": float(spec["coupon_rate"]),
            "issue_date": _parse_date(spec["issue_date"]),
            "maturity_date": _parse_date(spec["maturity_date"]),
            "frequency": int(spec.get("frequency", 4)),
            "stub_front": str(spec.get("stub_front", "short")),
            "stub_back": str(spec.get("stub_back", "short")),
            "eom": bool(spec.get("eom", False)),
            "first_coupon_date": (
                _parse_date(spec["first_coupon_date"])
                if spec.get("first_coupon_date")
                else None
            ),
            "day_count": str(spec.get("day_count", "30/360")),
            "calendar": str(spec.get("calendar", "weekends-only")),
            "bd_convention": str(spec.get("bd_convention", "Following")),
        }
        if spec.get("principal_fractions"):
            params["principal_fractions"] = tuple(
                float(x) for x in spec["principal_fractions"]
            )
        return factory(**params)
    except KeyError as e:
        raise CLIInputError(f"missing required field: {e}") from e
    except (ValueError, TypeError) as e:
        raise CLIInputError(f"invalid instrument spec: {e}") from e


def _load_json(path: Optional[str]) -> Any:
    if path is None or path == "-":
        text = sys.stdin.read()
    else:
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            raise CLIInputError(f"cannot read {path!r}: {e}") from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise CLIInputError(f"invalid JSON: {e}") from e


def _require_dict(data: Any, what: str) -> dict:
    if not isinstance(data, dict):
        raise CLIInputError(f"{what} must be a JSON object")
    return data


def _settlement(spec: dict, args: argparse.Namespace) -> date:
    val = getattr(args, "settle", None)
    if val:
        return _parse_date(val)
    if "settlement_date" in spec:
        return _parse_date(spec["settlement_date"])
    raise CLIInputError(
        "settlement date required (use --settle or spec 'settlement_date')"
    )


def _yield_convention(spec: dict) -> str:
    """Optional spec field 'yield_convention' (default "street").

    Unknown names raise CLIInputError (exit 2) listing the registered
    conventions -- a registry miss is invalid input, not an internal error.
    """
    conv = str(spec.get("yield_convention", "street"))
    try:
        get_yield_convention(conv)
    except KeyError:
        raise CLIInputError(
            f"unknown yield convention {conv!r}; "
            f"registered: {list_yield_conventions()}"
        ) from None
    return conv


def _yield_val(spec: dict, args: argparse.Namespace) -> float:
    val = getattr(args, "yield_", None)
    if val is not None:
        y = float(val)
    elif "yield" in spec:
        y = float(spec["yield"])
    else:
        raise CLIInputError("yield required (use --yield or spec 'yield')")
    if not math.isfinite(y):
        raise CLIInputError(f"yield must be finite, got {y!r}")
    return y


def _target_price(spec: dict, args: argparse.Namespace) -> float:
    val = getattr(args, "price", None)
    if val is not None:
        t = float(val)
    elif "price" in spec:
        t = float(spec["price"])
    else:
        raise CLIInputError("target price required (use --price or spec 'price')")
    if not math.isfinite(t) or t <= 0.0:
        raise CLIInputError(
            f"target price must be finite and > 0, got {t!r}"
        )
    return t


def _ex_coupon_days(args: argparse.Namespace) -> int:
    return int(getattr(args, "ex_coupon_days", 0) or 0)


# --------------------------------------------------------------------------- #
# Fixed-width table renderer (readable cash-flow / schedule / batch tables)
# --------------------------------------------------------------------------- #
def _fixed_table(headers: list[str], rows: list[list[Any]],
                 aligns: Optional[list[str]] = None) -> str:
    ncol = len(headers)
    aligns = aligns or ["<"] * ncol
    widths = [len(str(h)) for h in headers]
    for r in rows:
        for j in range(ncol):
            widths[j] = max(widths[j], len(str(r[j])))

    def fmt(cells: list[Any]) -> str:
        parts = []
        for j in range(ncol):
            s = str(cells[j])
            parts.append(s.ljust(widths[j]) if aligns[j] == "<" else s.rjust(widths[j]))
        return "  ".join(parts)

    lines = [fmt(headers), fmt(["-" * w for w in widths])]
    for r in rows:
        lines.append(fmt(r))
    return "\n".join(lines)


def _flows_table(fl) -> str:
    rows = []
    for i, (d, amt, n) in enumerate(fl.flows, 1):
        rows.append([i, d.isoformat(), f"{amt:.6f}", f"{n:.6f}"])
    return _fixed_table(
        ["#", "Payment Date", "Amount", "Exp n"],
        rows, aligns=["<", "<", ">", ">"],
    )


def _schedule_table(periods) -> str:
    rows = []
    for i, p in enumerate(periods, 1):
        total = p.coupon_amount + p.principal
        rows.append([
            i, p.payment_date.isoformat(), f"{p.coupon_amount:.6f}",
            f"{p.principal:.6f}", f"{total:.6f}", f"{p.year_fraction:.6f}",
            f"{p.remaining_notional:.6f}",
        ])
    return _fixed_table(
        ["#", "Payment Date", "Coupon", "Principal", "Total", "YF", "Notional"],
        rows, aligns=["<", "<", ">", ">", ">", ">", ">"],
    )


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #
def cmd_price(args: argparse.Namespace) -> int:
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    y = _yield_val(spec, args)
    ex = _ex_coupon_days(args)
    conv = _yield_convention(spec)
    pr = price(inst, settle, y, ex, yield_convention=conv)
    fl = settle_flows(inst, settle, ex)
    if args.format == "json":
        payload = {
            "bond_id": spec.get("id"),
            "settlement": settle.isoformat(),
            "yield": y,
            "frequency": inst.frequency,
            "day_count": inst.day_count,
            "face": inst.face,
            "coupon_rate": inst.coupon_rate,
            "clean": pr.clean,
            "dirty": pr.dirty,
            "accrued": pr.accrued,
            "accrued_amount": str(pr.accrued_amount),
            "settlement_amount": str(pr.settlement_amount),
            "in_ex_coupon": fl.in_ex,
            "flows": [
                {"date": d.isoformat(), "amount": a, "exponent": n}
                for d, a, n in pr.flows
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        bid = spec.get("id") or "(unnamed)"
        print(f"Bond: {bid}")
        print(f"Face {inst.face:.2f}  Coupon {inst.coupon_rate * 100:.3f}%  "
              f"Freq {inst.frequency}  {inst.day_count}")
        print(f"Settlement {settle.isoformat()}  Yield {y * 100:.3f}%")
        print()
        print("Cash flows:")
        print(_flows_table(fl))
        print()
        print(f"Clean price:    {pr.clean:.6f}")
        print(f"Dirty price:    {pr.dirty:.6f}")
        print(f"Accrued:        {pr.accrued:.6f}")
        print(f"Accrued (0.01): {pr.accrued_amount}")
        print(f"Settlement amt: {pr.settlement_amount}")
    return 0


def cmd_yield(args: argparse.Namespace) -> int:
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    target = _target_price(spec, args)
    ex = _ex_coupon_days(args)
    y0 = float(spec["yield"]) if "yield" in spec else 0.0
    if not math.isfinite(y0):
        raise CLIInputError(f"start yield must be finite, got {y0!r}")
    conv = _yield_convention(spec)
    yr = solve_yield(inst, settle, target, y0=y0, ex_coupon_days=ex,
                      yield_convention=conv)
    if not yr.converged or yr.value is None:
        _err(f"yield solve failed: {yr.reason}")
        return 1
    value = yr.value  # converged => not None
    if args.format == "json":
        print(json.dumps({
            "bond_id": spec.get("id"),
            "settlement": settle.isoformat(),
            "target_price": target,
            "yield": value,
            "converged": True,
            "method": yr.method,
            "iterations": yr.iterations,
            "residual": yr.residual,
        }, indent=2, sort_keys=True))
    else:
        print(f"Solved yield: {value * 100:.6f}%  "
              f"[{yr.method}, {yr.iterations} iters, residual {yr.residual:.2e}]")
    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    periods = build_schedule(inst)
    if args.format == "json":
        print(json.dumps({
            "bond_id": spec.get("id"),
            "periods": [
                {
                    "payment_date": p.payment_date.isoformat(),
                    "accrual_start": p.accrual_start.isoformat(),
                    "accrual_end": p.accrual_end.isoformat(),
                    "coupon": p.coupon_amount,
                    "principal": p.principal,
                    "year_fraction": p.year_fraction,
                    "remaining_notional": p.remaining_notional,
                }
                for p in periods
            ],
        }, indent=2, sort_keys=True))
    else:
        print(f"Bond: {spec.get('id') or '(unnamed)'}")
        print(_schedule_table(periods))
    return 0


def cmd_risk(args: argparse.Namespace) -> int:
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    y = _yield_val(spec, args)
    ex = _ex_coupon_days(args)
    rr = risk(inst, settle, y, ex)
    if args.format == "json":
        print(json.dumps({
            "bond_id": spec.get("id"),
            "settlement": settle.isoformat(),
            "yield": y,
            "dirty": rr.dirty,
            "macaulay": rr.macaulay,
            "modified": rr.modified,
            "convexity": rr.convexity,
            "dv01": rr.dv01,
            "effective_duration": rr.effective_duration,
            "elasticity": rr.elasticity,
        }, indent=2, sort_keys=True))
    else:
        print(f"Bond: {spec.get('id') or '(unnamed)'}")
        print(f"Settlement {settle.isoformat()}  Yield {y * 100:.3f}%")
        print()
        print(_fixed_table(
            ["Metric", "Value"],
            [
                ["Dirty price", f"{rr.dirty:.6f}"],
                ["Macaulay (years)", f"{rr.macaulay:.6f}"],
                ["Modified duration", f"{rr.modified:.6f}"],
                ["dP/dy", f"{rr.dp_dy:.6f}"],
                ["Convexity", f"{rr.convexity:.6f}"],
                ["DV01", f"{rr.dv01:.6f}"],
                ["Effective duration", f"{rr.effective_duration:.6f}"],
                ["Elasticity", f"{rr.elasticity:.6f}"],
            ],
            aligns=["<", ">"],
        ))
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    data = _load_json(args.file)
    if not isinstance(data, list):
        raise CLIInputError("batch file must be a JSON array of bond specs")
    t0 = time.perf_counter()
    results: list[dict] = []
    failures = 0
    for i, spec in enumerate(data, 1):
        if not isinstance(spec, dict):
            failures += 1
            results.append({"index": i, "id": None, "status": "error",
                            "error": "bond spec must be a JSON object"})
            continue
        try:
            inst = _build_instrument(spec)
            settle = _settlement(spec, args)
            y = _yield_val(spec, args)
            ex = _ex_coupon_days(args)
            pr = price(inst, settle, y, ex)
            results.append({
                "index": i, "id": spec.get("id"), "status": "ok",
                "settlement": settle.isoformat(), "yield": y,
                "face": inst.face, "coupon_rate": inst.coupon_rate,
                "maturity": inst.maturity_date.isoformat(),
                "clean": pr.clean, "dirty": pr.dirty, "accrued": pr.accrued,
            })
        except (CLIInputError, YubiError, ValueError, ArithmeticError) as e:
            failures += 1
            results.append({"index": i, "id": spec.get("id"), "status": "error",
                            "error": str(e)})
    elapsed = time.perf_counter() - t0
    if args.format == "json":
        print(json.dumps({
            "count": len(data), "failures": failures,
            "total_time_s": elapsed, "results": results,
        }, indent=2, sort_keys=True))
    else:
        rows = []
        for r in results:
            if r["status"] == "ok":
                rows.append([
                    r["index"], r.get("id") or "", f"{r['face']:.2f}",
                    f"{r['coupon_rate'] * 100:.3f}%", r["maturity"],
                    f"{r['yield'] * 100:.3f}%", f"{r['dirty']:.6f}",
                    f"{r['clean']:.6f}", "ok",
                ])
            else:
                rows.append([r["index"], r.get("id") or "", "", "", "", "",
                             "", "", "error: " + r["error"]])
        print(_fixed_table(
            ["#", "ID", "Face", "Coupon", "Maturity", "Yield", "Dirty",
             "Clean", "Status"],
            rows, aligns=["<", "<", ">", ">", "<", ">", ">", ">", "<"],
        ))
        print()
        print(f"Count: {len(data)}   Failures: {failures}   "
              f"Total time: {elapsed:.4f} s")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """PHASE 5d: validate market-data files; one summary line (row count) per file.

    Exit 0 on success.  Any MarketDataError propagates to main(), which prints
    one "error: <message>" line and exits 2 (MarketDataError subclasses YubiError).
    """
    given = {k: getattr(args, k) for k in ("bonds", "quotes", "curve")}
    given = {k: v for k, v in given.items() if v}
    if not given:
        raise CLIInputError(
            "nothing to ingest: pass at least one of --bonds/--quotes/--curve"
        )
    as_of = _parse_date(args.as_of) if args.as_of is not None else None
    bonds = None
    if "bonds" in given:
        bonds = load_bonds(given["bonds"])
        print(f"bonds: {given['bonds']} -> {len(bonds)} rows")
    quotes = None
    if "quotes" in given:
        if as_of is None:
            raise CLIInputError("--as-of YYYY-MM-DD is required when --quotes is given")
        quotes = load_quotes(given["quotes"], as_of, args.max_age_days)
        print(f"quotes: {given['quotes']} -> {len(quotes)} rows")
    if "curve" in given:
        curve = load_curve(given["curve"])
        print(f"curve: {given['curve']} -> {len(curve)} rows")
    if bonds is not None and quotes is not None:
        join_quotes(bonds, quotes)  # referential validation only; summary is per file
    return 0


# --------------------------------------------------------------------------- #
# Parser / dispatch
# --------------------------------------------------------------------------- #
def cmd_curve_price(args: argparse.Namespace) -> int:
    """Price a bond off a zero curve (PHASE 3b; additive, engine untouched)."""
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    curve = ZeroCurve(load_curve(args.curve))
    res = curve_price(inst, settle, curve, interp=args.interp, spread=args.spread)
    fl = settle_flows(inst, settle)
    if args.format == "json":
        payload = {
            "bond_id": spec.get("id"),
            "settlement": settle.isoformat(),
            "interp": args.interp,
            "spread": args.spread,
            "frequency": inst.frequency,
            "day_count": inst.day_count,
            "face": inst.face,
            "coupon_rate": inst.coupon_rate,
            "clean": res.clean,
            "dirty": res.dirty,
            "accrued": res.accrued,
            "accrued_amount": str(res.accrued_amount),
            "settlement_amount": str(res.settlement_amount),
            "in_ex_coupon": fl.in_ex,
            "flows": [
                {"date": d.isoformat(), "amount": a, "exponent": n}
                for d, a, n in res.flows
            ],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        bid = spec.get("id") or "(unnamed)"
        print(f"Bond: {bid}")
        print(f"Face {inst.face:.2f}  Coupon {inst.coupon_rate * 100:.3f}%  "
              f"Freq {inst.frequency}  {inst.day_count}")
        print(f"Settlement {settle.isoformat()}  Interp {args.interp}  "
              f"Spread {args.spread * 100:.3f}%")
        print()
        print("Cash flows:")
        print(_flows_table(fl))
        print()
        print(f"Clean price:    {res.clean:.6f}")
        print(f"Dirty price:    {res.dirty:.6f}")
        print(f"Accrued:        {res.accrued:.6f}")
        print(f"Accrued (0.01): {res.accrued_amount}")
        print(f"Settlement amt: {res.settlement_amount}")
    return 0


def cmd_z_spread(args: argparse.Namespace) -> int:
    """Solve the zero-curve spread for a target dirty price (PHASE 3b)."""
    spec = _require_dict(_load_json(args.file), "bond spec")
    inst = _build_instrument(spec)
    settle = _settlement(spec, args)
    if not math.isfinite(args.target_dirty):
        raise CLIInputError(f"target dirty price must be finite, got {args.target_dirty!r}")
    curve = ZeroCurve(load_curve(args.curve))
    yr = solve_z_spread(inst, settle, curve, args.target_dirty, interp=args.interp)
    if not yr.converged or yr.value is None:
        _err(f"z-spread solve failed: {yr.reason}")
        return 1
    value = yr.value  # converged => not None
    if args.format == "json":
        print(json.dumps({
            "bond_id": spec.get("id"),
            "settlement": settle.isoformat(),
            "target_dirty": args.target_dirty,
            "interp": args.interp,
            "spread": value,
            "converged": True,
            "method": yr.method,
            "iterations": yr.iterations,
            "residual": yr.residual,
        }, indent=2, sort_keys=True))
    else:
        print(f"Solved z-spread: {value * 100:.6f}%  "
              f"[{yr.method}, {yr.iterations} iters, residual {yr.residual:.2e}]")
    return 0


class _CLIParser(argparse.ArgumentParser):
    """ArgumentParser that reports errors as one clear line (exit 2)."""

    def error(self, message: str):  # noqa: D102
        raise CLIInputError(message)


def _add_common(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--format", choices=["table", "json"], default="table",
                     dest="format", help="output format (default: table)")
    sub.add_argument("--settle", dest="settle", default=None,
                     help="settlement date override (YYYY-MM-DD)")
    sub.add_argument("--yield", dest="yield_", type=float, default=None,
                     help="annual yield as a decimal (e.g. 0.05)")
    sub.add_argument("--price", dest="price", type=float, default=None,
                     help="target dirty price for the yield solve")
    sub.add_argument("--ex-coupon-days", dest="ex_coupon_days", type=int,
                     default=0, help="ex-coupon window in days")
    sub.add_argument("file", nargs="?", default=None,
                     help="bond spec JSON file, or '-' for stdin")


def _add_curve_common(sub: argparse.ArgumentParser) -> None:
    """Shared arguments for the PHASE 3b curve subcommands."""
    sub.add_argument("--format", choices=["table", "json"], default="table",
                     dest="format", help="output format (default: table)")
    sub.add_argument("--curve", dest="curve", required=True,
                     help="zero-curve file (.csv or .json)")
    sub.add_argument("--settlement", dest="settle", default=None,
                     help="settlement date (YYYY-MM-DD)")
    sub.add_argument("--interp", choices=list(INTERP_MODES), default="linear_zero",
                     help="interpolation mode (default: linear_zero)")
    sub.add_argument("file", nargs="?", default=None,
                     help="bond spec JSON file, or '-' for stdin")


def _build_parser() -> _CLIParser:
    parser = _CLIParser(prog="yubi_bond",
                        description="Bond pricing CLI (PHASE 5b).")
    subs = parser.add_subparsers(dest="command", required=True,
                                parser_class=_CLIParser)
    for name, fn in (
        ("price", cmd_price),
        ("yield", cmd_yield),
        ("schedule", cmd_schedule),
        ("risk", cmd_risk),
        ("batch", cmd_batch),
    ):
        sub = subs.add_parser(name, help=f"{name} a bond")
        _add_common(sub)
        sub.set_defaults(func=fn)
    sub = subs.add_parser("curve-price",
                          help="price a bond off a zero curve")
    _add_curve_common(sub)
    sub.add_argument("--spread", dest="spread", type=float, default=0.0,
                     help="constant annual-effective spread over the curve (decimal)")
    sub.set_defaults(func=cmd_curve_price)

    sub = subs.add_parser("z-spread",
                          help="solve the zero-curve spread for a target dirty price")
    _add_curve_common(sub)
    sub.add_argument("--target-dirty", dest="target_dirty", type=float,
                     required=True,
                     help="target dirty price to solve the spread against")
    sub.set_defaults(func=cmd_z_spread)

    sub = subs.add_parser("ingest",
                          help="validate market data (bonds/quotes/curve files)")
    sub.add_argument("--bonds", dest="bonds", default=None,
                     help="bonds file (.csv or .json)")
    sub.add_argument("--quotes", dest="quotes", default=None,
                     help="quotes file (.csv or .json)")
    sub.add_argument("--curve", dest="curve", default=None,
                     help="zero-curve file (.csv or .json)")
    sub.add_argument("--as-of", dest="as_of", default=None,
                     help="as-of date YYYY-MM-DD (required with --quotes)")
    sub.add_argument("--max-age-days", dest="max_age_days", type=int, default=5,
                     help="max quote age in days vs --as-of (default: 5)")
    sub.set_defaults(func=cmd_ingest)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point.  Returns exit code: 0 success, 1 solver failure, 2 invalid input."""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        return args.func(args)
    except CLIInputError as e:
        _err(str(e))
        return 2
    except SolverError as e:
        _err(str(e))
        return 1
    except YubiError as e:
        _err(str(e))
        return 2
    except (json.JSONDecodeError, ValueError, KeyError, TypeError,
            OSError, ArithmeticError) as e:
        _err(f"invalid input: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())