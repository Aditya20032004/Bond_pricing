"""All /api/* HTTP handlers."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import subprocess
import sys
import time
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from yubi_bond.errors import PricingError, YubiError
from yubi_bond.pricing import price, settle_flows
from yubi_bond.solver import solve_yield

from . import benchmarks, config, repo_meta, surfaces, verifier
from .adapter import (
    ADAPTER_MODE,
    EngineTimeout,
    FeatureNotImplemented,
    build_capabilities,
    build_instrument,
    elasticity_payload,
    price_payload,
    schedule_payload,
)
from .schemas import BenchmarkRequest, GenerateVerifyRequest, PriceRequest, ScheduleRequest, SurfaceRequest, VerifyRequest

router = APIRouter(prefix="/api")

PASSED_PATTERN = re.compile(r"(\d+) passed")
FAILED_PATTERN = re.compile(r"(\d+) failed")
SKIPPED_PATTERN = re.compile(r"(\d+) skipped")
ERROR_PATTERN = re.compile(r"(\d+) error")
DURATION_PATTERN = re.compile(r"in (\d+(?:\.\d+)?)s")


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    started_monotonic = request.app.state.started_monotonic
    return {
        "status": "ok",
        "adapter_mode": ADAPTER_MODE,
        "engine_package": "yubi_bond",
        "python_version": sys.version.split()[0],
        "git_commit_sha": request.app.state.git_commit_sha,
        "environment": benchmarks.system_environment(),
        "uptime_seconds": round(time.monotonic() - started_monotonic, 3),
    }


@router.get("/capabilities")
async def capabilities(request: Request) -> dict[str, Any]:
    payload = dict(request.app.state.capabilities)
    payload["surface_cache"] = surfaces.cache_stats()
    return payload


@router.get("/samples")
async def samples() -> dict[str, Any]:
    sample_bond = None
    if config.SAMPLE_BOND_PATH.exists():
        sample_bond = json.loads(config.SAMPLE_BOND_PATH.read_text())

    batch_preview: dict[str, Any] = {"total": None, "rows": [], "note": "sample_batch.json not present"}
    if config.SAMPLE_BATCH_PATH.exists():
        batch = json.loads(config.SAMPLE_BATCH_PATH.read_text())
        rows = batch if isinstance(batch, list) else batch.get("bonds", [])
        batch_preview = {
            "total": len(rows),
            "rows": rows[: config.SAMPLE_BATCH_PREVIEW_ROWS],
            "note": f"first {min(len(rows), config.SAMPLE_BATCH_PREVIEW_ROWS)} of {len(rows)} rows",
        }

    return {"sample_bond": sample_bond, "sample_batch_preview": batch_preview}


@router.post("/price")
async def price_endpoint(request: PriceRequest) -> dict[str, Any]:
    return await asyncio.to_thread(price_payload, request)


@router.post("/schedule")
async def schedule_endpoint(request: ScheduleRequest) -> dict[str, Any]:
    return await asyncio.to_thread(schedule_payload, request)


@router.post("/curves")
async def curves_endpoint(request: dict[str, Any]) -> dict[str, Any]:
    raise FeatureNotImplemented(
        "yield_curve_bootstrapping",
        "src/yubi_bond/ prices single instruments against a scalar yield; curve bootstrapping, "
        "zero-coupon curves and curve shocks are not implemented in the engine. "
        "Use POST /api/price with an explicit yield, or POST /api/surface for yield sweeps.",
    )


@router.post("/elasticity")
async def elasticity_endpoint(request: PriceRequest) -> dict[str, Any]:
    return await asyncio.to_thread(elasticity_payload, request)


@router.post("/surface")
async def surface_endpoint(request: SurfaceRequest) -> dict[str, Any]:
    return await asyncio.to_thread(surfaces.sweep, request)


@router.post("/generate-and-verify")
async def generate_and_verify(request: GenerateVerifyRequest) -> dict[str, Any]:
    return await asyncio.to_thread(verifier.run_verification, request)


@router.get("/generate-and-verify/{run_id}/export")
async def export_run(run_id: str, format: str = Query(default="json", pattern="^(csv|json)$")) -> Response:
    payload = verifier.export_run(run_id, format)
    if payload is None:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "not_found", "message": f"run {run_id!r} not in the bounded ring buffer (expired or never created)"}},
        )
    media_type = "text/csv" if format == "csv" else "application/json"
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="yubi-verify-{run_id}.{format}"'},
    )


@router.post("/stress-single")
async def stress_single(request: Request) -> Response:
    declared_length = request.headers.get("content-length")
    if declared_length is not None and int(declared_length) > config.STRESS_MAX_BODY_BYTES:
        return _stress_rejected("payload_too_large", f"body exceeds {config.STRESS_MAX_BODY_BYTES} bytes")

    body = await request.body()
    if len(body) > config.STRESS_MAX_BODY_BYTES:
        return _stress_rejected("payload_too_large", f"body exceeds {config.STRESS_MAX_BODY_BYTES} bytes")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return _stress_rejected("invalid_json", f"body is not valid JSON: {exc.msg}")
    if not isinstance(payload, dict):
        return _stress_rejected("must_be_object", "body must be a JSON object")

    try:
        parsed = PriceRequest.model_validate(payload)
    except Exception as exc:
        return _stress_rejected("schema_validation_failed", _validation_message(exc))

    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_run_stress_engine, parsed), timeout=config.STRESS_CALL_TIMEOUT_S
        )
    except EngineTimeout:
        return JSONResponse(
            status_code=504,
            content={
                "valid": False, "http_status": 504, "status": "timeout",
                "output": None, "invariants": None,
                "error_detail": {"type": "timeout", "message": f"engine call exceeded {config.STRESS_CALL_TIMEOUT_S}s"},
                "compute_ms": (time.perf_counter() - started) * 1000.0,
            },
        )
    return JSONResponse(status_code=int(result["http_status"]), content=result)


def _stress_rejected(error_type: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "valid": False, "http_status": 422, "status": "rejected",
            "output": None, "invariants": None,
            "error_detail": {"type": error_type, "message": message},
            "compute_ms": 0.0,
        },
    )


def _validation_message(exc: Exception) -> str:
    errors = getattr(exc, "errors", lambda: [])()
    if isinstance(errors, list) and errors:
        return "; ".join(f"{'.'.join(str(part) for part in item.get('loc', ()))}: {item.get('msg')}" for item in errors[:5])
    return str(exc)


def _run_stress_engine(request: PriceRequest) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        instrument = build_instrument(request.bond)
    except (ValueError, YubiError) as exc:
        return {
            "valid": False, "http_status": 422, "status": "engine_rejected",
            "output": None, "invariants": None,
            "error_detail": {"type": type(exc).__name__, "message": str(exc)},
            "compute_ms": (time.perf_counter() - started) * 1000.0,
        }

    settle = request.settlement_date
    try:
        if request.yield_ is not None:
            yield_used = request.yield_
            solver_block = None
        else:
            target_requested = request.target_price
            if target_requested is None:
                raise PricingError("provide exactly one of 'yield' or 'target_price'")
            solved = solve_yield(instrument, settle, target_requested, request.y0, request.ex_coupon_days)
            if not solved.converged or solved.value is None:
                return {
                    "valid": False, "http_status": 422, "status": "solver_not_converged",
                    "output": None, "invariants": None,
                    "error_detail": {"type": "SolverError", "message": f"solver did not converge: {solved.reason}"},
                    "compute_ms": (time.perf_counter() - started) * 1000.0,
                }
            yield_used = solved.value
            solver_block = {"value": solved.value, "method": solved.method, "iterations": solved.iterations}

        priced = price(instrument, settle, yield_used, request.ex_coupon_days)
    except (PricingError, YubiError, ValueError) as exc:
        return {
            "valid": False, "http_status": 422, "status": "engine_rejected",
            "output": None, "invariants": None,
            "error_detail": {"type": type(exc).__name__, "message": str(exc)},
            "compute_ms": (time.perf_counter() - started) * 1000.0,
        }

    flows = settle_flows(instrument, settle, request.ex_coupon_days)
    coupon = flows.coupon
    invariants: dict[str, Any] = {
        "dirty_clean_parity": math.isclose(priced.dirty, priced.clean + priced.accrued, rel_tol=1e-12, abs_tol=1e-11),
        "accrued_within_coupon": (-coupon <= priced.accrued <= coupon) if coupon else (priced.accrued == 0.0),
    }
    if request.ex_coupon_days == 0 and request.bond.coupon_rate >= 0.0:
        bumped = price(instrument, settle, yield_used + 0.0001, 0)
        invariants["price_decreases_at_plus_1bp"] = bumped.dirty < priced.dirty
    recovered = solve_yield(instrument, settle, priced.dirty, y0=yield_used)
    if recovered.converged and recovered.value is not None:
        invariants["ytm_round_trip"] = abs(recovered.value - yield_used) <= 1e-6
    else:
        invariants["ytm_round_trip"] = False

    return {
        "valid": True, "http_status": 200, "status": "ok",
        "output": {
            "clean": priced.clean, "dirty": priced.dirty, "accrued": priced.accrued,
            "yield": yield_used, "w": priced.w,
            "prev": priced.prev.isoformat(), "next": priced.next.isoformat(),
            "in_ex_coupon": flows.in_ex,
            "cash_flow_count": len(priced.flows),
            "solver": solver_block,
        },
        "invariants": invariants,
        "error_detail": None,
        "compute_ms": (time.perf_counter() - started) * 1000.0,
    }


@router.post("/verify")
async def verify_suite(request: VerifyRequest) -> dict[str, Any]:
    return await asyncio.to_thread(_run_pytest, request.include_quantlib_scale)


def _run_pytest(include_quantlib_scale: bool) -> dict[str, Any]:
    command = [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"]
    if not include_quantlib_scale:
        command.append("--ignore=tests/test_ql_parity_scale.py")
    label = "pytest tests/ -q --tb=no" + ("" if include_quantlib_scale else " --ignore=tests/test_ql_parity_scale.py")

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command, cwd=config.REPO_ROOT, capture_output=True, text=True, timeout=config.VERIFY_TIMEOUT_S
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineTimeout(f"pytest verification exceeded {config.VERIFY_TIMEOUT_S}s") from exc

    stdout = completed.stdout or ""
    duration_match = DURATION_PATTERN.search(stdout)
    return {
        "passed": _count(PASSED_PATTERN, stdout),
        "exit_code": completed.returncode,
        "total_tests": _count(PASSED_PATTERN, stdout) + _count(FAILED_PATTERN, stdout) + _count(SKIPPED_PATTERN, stdout) + _count(ERROR_PATTERN, stdout),
        "passed_tests": _count(PASSED_PATTERN, stdout),
        "failed_tests": _count(FAILED_PATTERN, stdout),
        "skipped_tests": _count(SKIPPED_PATTERN, stdout),
        "duration_ms": float(duration_match.group(1)) * 1000.0 if duration_match else None,
        "stdout_excerpt": stdout[-2000:],
        "command_label": label,
        "wall_ms": (time.perf_counter() - started) * 1000.0,
    }


def _count(pattern: re.Pattern[str], text: str) -> int:
    match = pattern.search(text)
    return int(match.group(1)) if match else 0


@router.post("/benchmark")
async def benchmark(request: BenchmarkRequest) -> dict[str, Any]:
    return await asyncio.to_thread(benchmarks.run_benchmark, request)


@router.get("/benchmark/baseline")
async def benchmark_baseline() -> Any:
    baseline = benchmarks.read_baseline()
    if baseline is None:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "not_found", "message": "out/timing.json not present in the repository"}},
        )
    return baseline


@router.get("/submission-meta")
async def submission_meta() -> dict[str, Any]:
    return await asyncio.to_thread(repo_meta.submission_meta)


@router.get("/architecture")
async def architecture() -> dict[str, Any]:
    return await asyncio.to_thread(repo_meta.architecture)