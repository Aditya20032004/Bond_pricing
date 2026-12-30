"""Direct in-process bridge from HTTP schemas onto src/yubi_bond functions."""
from __future__ import annotations

import json
import math
import time
from datetime import date
from typing import Any, Optional

from yubi_bond import model as engine_model
from yubi_bond.calendars import list_calendars
from yubi_bond.daycount import get as get_daycount, list_day_counts
from yubi_bond.errors import (
    CalendarCoverageError,
    PricingError,
    ScheduleError,
    SolverError,
    YubiError,
)
from yubi_bond.model import Instrument
from yubi_bond.pricing import PriceResult, price, settle_flows
from yubi_bond.risk import RiskResult, risk
from yubi_bond.schedule import build_schedule, shift_months
from yubi_bond.solver import YieldResult, solve_yield

from . import config
from .schemas import BondFields, PriceRequest, ScheduleRequest

ADAPTER_MODE = "direct-import"


class FeatureNotImplemented(Exception):
    def __init__(self, feature: str, explanation: str) -> None:
        super().__init__(explanation)
        self.feature = feature
        self.explanation = explanation


class EngineTimeout(Exception):
    pass


def precise(value: float) -> str:
    return repr(float(value))


def build_instrument(fields: BondFields) -> Instrument:
    fractions = (
        tuple(fields.principal_fractions)
        if fields.principal_fractions is not None
        else None
    )
    return Instrument(
        face=fields.face,
        coupon_rate=fields.coupon_rate,
        issue_date=fields.issue_date,
        maturity_date=fields.maturity_date,
        frequency=fields.frequency,
        stub_front=fields.stub_front,
        stub_back=fields.stub_back,
        eom=fields.eom,
        first_coupon_date=fields.first_coupon_date,
        day_count=fields.day_count,
        calendar=fields.calendar,
        bd_convention=fields.bd_convention,
        amortization=fields.amortization,
        principal_fractions=fractions,
    )


def _solver_dict(result: YieldResult) -> dict[str, Any]:
    return {
        "value": result.value,
        "converged": result.converged,
        "method": result.method,
        "iterations": result.iterations,
        "residual": None if math.isnan(result.residual) else result.residual,
        "reason": result.reason,
    }


def _risk_dict(metrics: RiskResult) -> dict[str, Any]:
    return {
        "dirty": metrics.dirty,
        "macaulay_duration": metrics.macaulay,
        "modified_duration": metrics.modified,
        "dp_dy": metrics.dp_dy,
        "convexity": metrics.convexity,
        "dv01": metrics.dv01,
        "effective_duration": metrics.effective_duration,
        "elasticity": metrics.elasticity,
    }


def _day_count_summary(
    instrument: Instrument, settle: date, result: PriceResult
) -> dict[str, Any]:
    day_count = get_daycount(instrument.day_count)
    context = {
        "frequency": instrument.frequency,
        "termination": instrument.maturity_date,
        "ref_start": result.prev,
        "ref_end": result.next,
    }
    return {
        "convention": instrument.day_count,
        "period_year_fraction": day_count.year_fraction(result.prev, result.next, **context),
        "settlement_to_next_year_fraction": day_count.year_fraction(settle, result.next, **context),
        "weight_w": result.w,
        "accrual_start": result.prev.isoformat(),
        "accrual_end": result.next.isoformat(),
    }


def price_payload(request: PriceRequest) -> dict[str, Any]:
    started = time.perf_counter()
    instrument = build_instrument(request.bond)
    settle = request.settlement_date
    ex_days = request.ex_coupon_days

    solver_block: Optional[dict[str, Any]] = None
    if request.yield_ is not None:
        yield_used = request.yield_
        mode = "price_from_yield"
    else:
        target_requested = request.target_price
        if target_requested is None:
            raise PricingError("provide exactly one of 'yield' or 'target_price'")
        solver_block = _solver_dict(solve_yield(instrument, settle, target_requested, request.y0, ex_days))
        if not solver_block["converged"] or solver_block["value"] is None:
            return {
                "mode": "yield_from_price",
                "inputs": request.model_dump(mode="json", by_alias=True),
                "outputs": {
                    "dirty": None, "clean": None, "accrued": None, "yield": None,
                    "w": None, "prev": None, "next": None,
                    "in_ex_coupon": None, "cash_flows": [],
                },
                "risk_metrics": None,
                "solver": solver_block,
                "precision_strings": {},
                "day_count_summary": None,
                "formula_context": _formula_context(instrument, False),
                "compute_ms": (time.perf_counter() - started) * 1000.0,
            }
        yield_used = solver_block["value"]
        mode = "yield_from_price"

    priced = price(instrument, settle, yield_used, ex_days)
    flows = settle_flows(instrument, settle, ex_days)
    metrics = risk(instrument, settle, yield_used, ex_days)

    outputs = {
        "dirty": priced.dirty,
        "clean": priced.clean,
        "accrued": priced.accrued,
        "yield": yield_used,
        "w": priced.w,
        "prev": priced.prev.isoformat(),
        "next": priced.next.isoformat(),
        "in_ex_coupon": flows.in_ex,
        "cash_flows": [
            {"payment_date": pay.isoformat(), "amount": amount, "exponent": exponent}
            for pay, amount, exponent in priced.flows
        ],
    }
    return {
        "mode": mode,
        "inputs": request.model_dump(mode="json", by_alias=True),
        "outputs": outputs,
        "risk_metrics": _risk_dict(metrics),
        "solver": solver_block,
        "precision_strings": {
            "dirty": precise(priced.dirty),
            "clean": precise(priced.clean),
            "accrued": precise(priced.accrued),
            "yield": precise(yield_used),
            "accrued_amount_cents": str(priced.accrued_amount),
            "settlement_amount_cents": str(priced.settlement_amount),
        },
        "day_count_summary": _day_count_summary(instrument, settle, priced),
        "formula_context": _formula_context(instrument, flows.in_ex, ex_days),
        "compute_ms": (time.perf_counter() - started) * 1000.0,
    }


def _formula_context(instrument: Instrument, in_ex: bool, ex_days: int = 0) -> dict[str, str]:
    base = f"1 + {instrument.frequency}"
    return {
        "dirty_price": f"sum(cf_i * (1 + yield/{instrument.frequency}) ^ -(w + i - 1)) over included cash flows",
        "clean_price": "dirty - accrued",
        "accrued_interest": (
            "-coupon * w  (settlement inside the ex-coupon window; next coupon excluded)"
            if in_ex
            else "coupon * D(prev, settle) / D(prev, next)"
        ),
        "ex_coupon_rule": (
            f"ex_coupon_days={ex_days}: settle in [next_coupon - {ex_days}d, next_coupon) "
            "excludes the upcoming coupon"
            if ex_days > 0
            else "ex_coupon_days=0: no exclusion window"
        ),
        "solver": "newton first, bracketed Brent fallback; residual = |P(y) - target|",
        "conventions_reference": "docs/CONVENTIONS.md sections 2-4",
        "base_note": base,
    }


def schedule_payload(request: ScheduleRequest) -> dict[str, Any]:
    started = time.perf_counter()
    instrument = build_instrument(request.bond)
    settle = request.settlement_date
    ex_days = request.ex_coupon_days

    periods = build_schedule(instrument)
    step = 12 // instrument.frequency
    flows = settle_flows(instrument, settle, ex_days)
    priced = price(instrument, settle, request.yield_, ex_days)
    base = 1.0 + request.yield_ / instrument.frequency

    rows: list[dict[str, Any]] = []
    for index, period in enumerate(periods):
        stub = shift_months(period.accrual_end, -step, instrument.eom) != period.accrual_start
        in_ex_period = (
            period.accrual_start == flows.prev
            and period.accrual_end == flows.next
            and flows.in_ex
        )
        rows.append(
            {
                "period_index": index,
                "accrual_start": period.accrual_start.isoformat(),
                "accrual_end": period.accrual_end.isoformat(),
                "payment_date": period.payment_date.isoformat(),
                "day_count_fraction_str": precise(period.year_fraction),
                "day_count_value": period.year_fraction,
                "nominal_coupon": period.coupon_amount,
                "nominal_principal": period.principal,
                "total_nominal_cf": period.coupon_amount + period.principal,
                "stub_flag": stub,
                "ex_coupon_flag": in_ex_period,
                "remaining_notional": period.remaining_notional,
            }
        )

    cash_flows: list[dict[str, Any]] = []
    for pay_date, amount, exponent in priced.flows:
        discount_factor = base ** (-exponent)
        cash_flows.append(
            {
                "payment_date": pay_date.isoformat(),
                "amount": amount,
                "exponent": exponent,
                "discount_factor": discount_factor,
                "present_value": amount * discount_factor,
            }
        )

    present_value_sum = sum(row["present_value"] for row in cash_flows)
    principal_total = sum(period.principal for period in periods)

    return {
        "inputs": request.model_dump(mode="json", by_alias=True),
        "periods": rows,
        "cash_flows": cash_flows,
        "reconciliation": {
            "sum_present_value": present_value_sum,
            "dirty": priced.dirty,
            "present_values_match_dirty_exactly": present_value_sum == priced.dirty,
            "accrued": priced.accrued,
            "clean": priced.clean,
            "schedule_principal_total": principal_total,
            "face": instrument.face,
            "principal_matches_face": math.isclose(
                principal_total, instrument.face, rel_tol=1e-12, abs_tol=1e-11
            ),
        },
        "meta": {
            "day_count": instrument.day_count,
            "calendar": instrument.calendar,
            "bd_convention": instrument.bd_convention,
            "amortization": instrument.amortization,
            "settlement_date": settle.isoformat(),
            "in_ex_coupon": flows.in_ex,
            "ex_coupon_days": ex_days,
            "stub_flag_rule": "period is a stub when shift_months(accrual_end, -step, eom) != accrual_start",
            "discount_basis": f"discount_factor = (1 + yield/{instrument.frequency}) ^ -exponent, exponent from engine flows",
        },
        "compute_ms": (time.perf_counter() - started) * 1000.0,
    }


def elasticity_payload(request: PriceRequest) -> dict[str, Any]:
    started = time.perf_counter()
    instrument = build_instrument(request.bond)
    settle = request.settlement_date
    ex_days = request.ex_coupon_days

    if request.yield_ is None:
        target_requested = request.target_price
        if target_requested is None:
            raise PricingError("provide exactly one of 'yield' or 'target_price'")
        solver_block = _solver_dict(solve_yield(instrument, settle, target_requested, request.y0, ex_days))
        if not solver_block["converged"] or solver_block["value"] is None:
            raise PricingError(f"cannot solve a yield for elasticity: {solver_block['reason']}")
        yield_used = solver_block["value"]
    else:
        yield_used = request.yield_

    metrics = risk(instrument, settle, yield_used, ex_days)
    return {
        "definition": "elasticity = -modified_duration * yield: percentage price sensitivity per percentage yield change",
        "note": "src/yubi_bond/ implements price elasticity with respect to YIELD only; demand-side elasticity (quantity vs price) is not implemented",
        "inputs": request.model_dump(mode="json", by_alias=True),
        "yield": yield_used,
        "elasticity": metrics.elasticity,
        "modified_duration": metrics.modified,
        "dp_dy": metrics.dp_dy,
        "dirty": metrics.dirty,
        "compute_ms": (time.perf_counter() - started) * 1000.0,
    }


PRESET_SPECS: list[dict[str, Any]] = [
    {
        "name": "amortizing_equal",
        "note": "equal-principal amortizing schedule, ACT/360 semiannual",
        "bond": {
            "face": 100.0, "coupon_rate": 0.06,
            "issue_date": "2021-03-01", "maturity_date": "2026-03-01",
            "frequency": 2, "day_count": "ACT/360", "amortization": "equal",
        },
        "settlement_date": "2023-06-15", "yield": 0.05,
    },
    {
        "name": "ex_coupon_window",
        "note": "settlement inside a 5-day ex-coupon window before the next coupon",
        "bond": {
            "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2020-01-15", "maturity_date": "2025-01-15",
            "frequency": 2, "day_count": "30/360",
        },
        "settlement_date": "2023-01-14", "yield": 0.05, "ex_coupon_days": 5,
    },
    {
        "name": "negative_coupon",
        "note": "negative coupon rate (engine accepts any numeric coupon_rate)",
        "bond": {
            "face": 100.0, "coupon_rate": -0.02,
            "issue_date": "2022-01-03", "maturity_date": "2027-01-03",
            "frequency": 2, "day_count": "30/360",
        },
        "settlement_date": "2023-06-01", "yield": 0.05,
    },
    {
        "name": "leap_day_issue",
        "note": "issue on Feb 29 of a leap year, quarterly 30/360",
        "bond": {
            "face": 100.0, "coupon_rate": 0.04,
            "issue_date": "2020-02-29", "maturity_date": "2025-02-28",
            "frequency": 4, "day_count": "30/360",
        },
        "settlement_date": "2022-05-15", "yield": 0.045,
    },
    {
        "name": "ultra_long_30y",
        "note": "30-year bond, ACT/ACT ISDA on the US calendar, face 1000",
        "bond": {
            "face": 1000.0, "coupon_rate": 0.07,
            "issue_date": "2015-06-15", "maturity_date": "2045-06-15",
            "frequency": 2, "day_count": "ACT/ACT ISDA", "calendar": "US",
        },
        "settlement_date": "2023-01-10", "yield": 0.06,
    },
]


def _load_presets() -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    presets: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    if config.SAMPLE_BOND_PATH.exists():
        sample = json.loads(config.SAMPLE_BOND_PATH.read_text())
        presets.append(
            {
                "name": "sample_bond",
                "note": "repo fixture sample_bond.json loaded verbatim from disk",
                "bond": {
                    key: value for key, value in sample.items()
                    if key not in ("settlement_date", "yield")
                },
                "settlement_date": sample["settlement_date"],
                "yield": sample["yield"],
            }
        )

    for spec in PRESET_SPECS:
        try:
            request = PriceRequest.model_validate(spec)
            instrument = build_instrument(request.bond)
            if request.yield_ is None:
                raise PricingError(f"preset {spec['name']} must provide a yield")
            price(instrument, request.settlement_date, request.yield_, request.ex_coupon_days)
            presets.append(
                {
                    "name": spec["name"],
                    "note": spec["note"],
                    "bond": spec["bond"],
                    "settlement_date": spec["settlement_date"],
                    "yield": spec["yield"],
                    "ex_coupon_days": spec.get("ex_coupon_days", 0),
                }
            )
        except (ValueError, YubiError) as exc:
            failures.append({"name": spec["name"], "error": str(exc)})

    return presets, failures


def build_capabilities() -> dict[str, Any]:
    presets, preset_failures = _load_presets()
    return {
        "adapter_mode": ADAPTER_MODE,
        "engine_package": "yubi_bond",
        "instrument_types": ["fixed_coupon"],
        "day_count_conventions": list_day_counts(),
        "calendars": list_calendars(),
        "business_day_rules": sorted(engine_model._CONVENTIONS),
        "frequencies": sorted(engine_model._FREQS),
        "stub_modes": list(engine_model._STUBS),
        "amortization_modes": list(engine_model._AMORTIZATIONS),
        "solver_modes": ["newton", "brent"],
        "ex_coupon_supported": True,
        "negative_coupon_supported": True,
        "negative_yield_supported": True,
        "features": {
            "schedule": True,
            "amortizing": True,
            "ex_coupon": True,
            "negative_coupon": True,
            "calendars": True,
            "holiday_rules": True,
            "solver": True,
            "risk": True,
            "corpus": True,
            "batch": True,
            "report": True,
            "quantlib_parity_tests": True,
            "elasticity": True,
            "curves": False,
            "curve_shocks": False,
            "callable_putable": False,
            "frn": False,
            "auction_clearing": False,
        },
        "feature_notes": {
            "elasticity": (
                "risk.elasticity = -modified_duration * yield (price elasticity w.r.t. yield); "
                "demand-side elasticity and spread elasticity are NOT implemented"
            ),
            "curves": "yield-curve bootstrapping and shocks are not implemented in src/yubi_bond/ — POST /api/curves returns 501",
            "callable_putable": "not implemented in src/yubi_bond/",
            "frn": "not implemented in src/yubi_bond/",
            "auction_clearing": "not implemented in src/yubi_bond/",
            "negative_yield_supported": "price() requires 1 + yield/frequency > 0; negative yields are valid above that bound",
        },
        "presets": presets,
        "preset_validation_failures": preset_failures,
        "limits": {
            "max_surface_dim": config.MAX_SURFACE_DIM,
            "max_verify_batch": config.MAX_VERIFY_BATCH,
            "max_bench_batch": config.MAX_BENCH_BATCH,
            "max_stress_body_bytes": config.STRESS_MAX_BODY_BYTES,
        },
    }