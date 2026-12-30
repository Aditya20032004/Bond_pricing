"""Corpus generation, invariant verification, ring buffer and export."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import random
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Optional

from yubi_bond import batch as engine_batch
from yubi_bond import corpus as engine_corpus
from yubi_bond import run as engine_run
from yubi_bond.errors import YubiError
from yubi_bond.pricing import PriceResult, price
from yubi_bond.report import _batch_output_sha256
from yubi_bond.risk import risk
from yubi_bond.solver import solve_yield

from . import config
from .schemas import GenerateVerifyRequest

FAILURE_CAP = 500


def edge_bonds() -> dict[str, dict[str, Any]]:
    return {
        "amortizing": {
            "id": "edge-amortizing", "face": 100.0, "coupon_rate": 0.06,
            "issue_date": "2021-03-01", "maturity_date": "2026-03-01",
            "settlement_date": "2023-06-15", "frequency": 2, "day_count": "ACT/360",
            "amortization": "equal", "yield": 0.05,
        },
        "ex_coupon": {
            "id": "edge-ex-coupon", "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2020-01-15", "maturity_date": "2025-01-15",
            "settlement_date": "2023-01-14", "frequency": 2, "day_count": "30/360",
            "amortization": "bullet", "yield": 0.05, "ex_coupon_days": 5,
        },
        "negative_coupon": {
            "id": "edge-negative-coupon", "face": 100.0, "coupon_rate": -0.02,
            "issue_date": "2022-01-03", "maturity_date": "2027-01-03",
            "settlement_date": "2023-06-01", "frequency": 2, "day_count": "30/360",
            "amortization": "bullet", "yield": 0.05,
        },
        "negative_yield": {
            "id": "edge-negative-yield", "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2020-01-15", "maturity_date": "2025-01-15",
            "settlement_date": "2022-08-30", "frequency": 2, "day_count": "30/360",
            "amortization": "bullet", "yield": -0.005,
        },
        "leap_day": {
            "id": "edge-leap-day", "face": 100.0, "coupon_rate": 0.04,
            "issue_date": "2020-02-29", "maturity_date": "2025-02-28",
            "settlement_date": "2022-05-15", "frequency": 4, "day_count": "30/360",
            "amortization": "bullet", "yield": 0.045,
        },
        "short_stub": {
            "id": "edge-short-stub", "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2021-02-01", "maturity_date": "2026-01-15",
            "settlement_date": "2022-06-01", "frequency": 2, "day_count": "30/360",
            "amortization": "bullet", "yield": 0.05,
        },
        "long_stub": {
            "id": "edge-long-stub", "face": 100.0, "coupon_rate": 0.05,
            "issue_date": "2022-01-15", "maturity_date": "2027-03-15",
            "settlement_date": "2023-06-01", "frequency": 2, "day_count": "30/360",
            "stub_back": "long", "first_coupon_date": "2022-06-30",
            "amortization": "bullet", "yield": 0.05,
        },
        "zero_coupon": {
            "id": "edge-zero-coupon", "face": 100.0, "coupon_rate": 0.0,
            "issue_date": "2022-01-15", "maturity_date": "2027-01-15",
            "settlement_date": "2023-06-15", "frequency": 2, "day_count": "30/360",
            "amortization": "bullet", "yield": 0.04,
        },
        "ultra_long": {
            "id": "edge-ultra-long", "face": 1000.0, "coupon_rate": 0.07,
            "issue_date": "2015-06-15", "maturity_date": "2045-06-15",
            "settlement_date": "2023-01-10", "frequency": 2, "day_count": "ACT/ACT ISDA",
            "amortization": "bullet", "yield": 0.06,
        },
    }


def _price_all(corpus: list[dict[str, Any]]) -> tuple[list[Optional[PriceResult]], dict[int, str]]:
    insts, settles, ys = engine_run._build(corpus)
    ex_days = [int(bond.get("ex_coupon_days", 0)) for bond in corpus]
    results: list[Optional[PriceResult]] = [None] * len(corpus)
    errors: dict[int, str] = {}

    zero_indices = [i for i, ex in enumerate(ex_days) if ex == 0]
    if zero_indices:
        try:
            batched = engine_batch.batch_price(
                [insts[i] for i in zero_indices],
                [settles[i] for i in zero_indices],
                [ys[i] for i in zero_indices],
                0,
            )
            for slot, result in zip(zero_indices, batched):
                results[slot] = result
        except YubiError:
            for slot in zero_indices:
                try:
                    results[slot] = price(insts[slot], settles[slot], ys[slot])
                except (YubiError, ValueError) as exc:
                    errors[slot] = str(exc)

    for i, ex in enumerate(ex_days):
        if ex == 0:
            continue
        try:
            results[i] = price(insts[i], settles[i], ys[i], ex)
        except (YubiError, ValueError) as exc:
            errors[i] = str(exc)

    return results, errors


def _rows_for_hash(corpus: list[dict[str, Any]], results: list[Optional[PriceResult]]) -> str:
    ok_indices = [i for i, result in enumerate(results) if result is not None]
    sub_corpus = [corpus[i] for i in ok_indices]
    sub_results = [results[i] for i in ok_indices]
    return _batch_output_sha256(engine_run._batch_results(sub_corpus, sub_results))


def run_verification(request: GenerateVerifyRequest) -> dict[str, Any]:
    started = time.perf_counter()
    created_utc = datetime.now(timezone.utc).isoformat()

    if request.mode == "out_of_sample":
        corpus = engine_corpus.generate(request.count, request.seed)
    else:
        all_edges = edge_bonds()
        selected = request.edge_cases or list(all_edges)
        corpus = [dict(all_edges[name]) for name in selected]

    results, errors = _price_all(corpus)
    ok_indices = [i for i, result in enumerate(results) if result is not None]
    insts, settles, ys = engine_run._build(corpus)
    ex_days = [int(bond.get("ex_coupon_days", 0)) for bond in corpus]

    sub_corpus = [corpus[i] for i in ok_indices]
    sub_insts = [insts[i] for i in ok_indices]
    sub_settles = [settles[i] for i in ok_indices]
    sub_ys = [ys[i] for i in ok_indices]
    sub_results = [results[i] for i in ok_indices]
    sub_ex = [ex_days[i] for i in ok_indices]

    failures: list[tuple[str, str, str]] = []
    failures.extend(engine_run.check_dirty_identity(sub_corpus, sub_results))

    no_ex_indices = [k for k, ex in enumerate(sub_ex) if ex == 0]
    positive_coupon_indices = [
        k for k in no_ex_indices if sub_corpus[k]["coupon_rate"] >= 0.0
    ]
    accrued_fails = engine_run.check_accrued_range(
        [sub_corpus[k] for k in positive_coupon_indices],
        [sub_insts[k] for k in positive_coupon_indices],
        [sub_settles[k] for k in positive_coupon_indices],
        [sub_results[k] for k in positive_coupon_indices],
    )
    failures.extend(accrued_fails)

    mono_indices = [k for k in no_ex_indices if sub_corpus[k]["coupon_rate"] >= 0.0]
    mono_fails = engine_run.check_monotone(
        [sub_corpus[k] for k in mono_indices],
        [sub_insts[k] for k in mono_indices],
        [sub_settles[k] for k in mono_indices],
        [sub_ys[k] for k in mono_indices],
        [sub_results[k] for k in mono_indices],
    )
    failures.extend(mono_fails)

    rng = random.Random(engine_run.ROUNDTRIP_SEED)
    sample_size = min(len(ok_indices), engine_run.ROUNDTRIP_SAMPLE)
    if sample_size < len(ok_indices):
        sample_positions = sorted(rng.sample(range(len(ok_indices)), sample_size))
    else:
        sample_positions = list(range(len(ok_indices)))
    convexity_fails: list[tuple[str, str, str]] = []
    roundtrip_fails: list[tuple[str, str, str]] = []
    for position in sample_positions:
        i = ok_indices[position]
        bond = corpus[i]
        result = results[i]
        if result is None:
            continue
        try:
            convexity = risk(insts[i], settles[i], ys[i], ex_days[i]).convexity
            if not (convexity >= 0.0):
                convexity_fails.append((bond["id"], "positive convexity", f"convexity={convexity!r}"))
        except (YubiError, ValueError) as exc:
            convexity_fails.append((bond["id"], "positive convexity", f"risk failed: {exc}"))
        try:
            recovered = solve_yield(insts[i], settles[i], result.dirty, y0=ys[i], ex_coupon_days=ex_days[i])
            if not recovered.converged:
                roundtrip_fails.append((bond["id"], "yield round trip", f"not converged: {recovered.reason}"))
            elif abs(recovered.value - ys[i]) > engine_run.ROUNDTRIP_TOL:
                roundtrip_fails.append((
                    bond["id"], "yield round trip",
                    f"y={ys[i]!r} recovered={recovered.value!r} err={abs(recovered.value - ys[i]):.3e}",
                ))
        except (YubiError, ValueError) as exc:
            roundtrip_fails.append((bond["id"], "yield round trip", f"solver failed: {exc}"))
    failures.extend(convexity_fails)
    failures.extend(roundtrip_fails)

    output_hash = _rows_for_hash(corpus, results)
    determinism_fails: list[tuple[str, str, str]] = []
    if request.run_determinism_check:
        if request.mode == "out_of_sample":
            corpus2 = engine_corpus.generate(request.count, request.seed)
        else:
            all_edges = edge_bonds()
            selected = request.edge_cases or list(all_edges)
            corpus2 = [dict(all_edges[name]) for name in selected]
        results2, _ = _price_all(corpus2)
        hash2 = _rows_for_hash(corpus2, results2)
        if hash2 != output_hash:
            determinism_fails.append(("(run)", "identical runs, same hash", f"{output_hash[:12]}... != {hash2[:12]}..."))
        failures.extend(determinism_fails)

    failure_ids = {failure[0] for failure in failures}
    bonds: list[dict[str, Any]] = []
    for i, bond in enumerate(corpus):
        result = results[i]
        bonds.append({
            "id": bond["id"],
            "status": "priced" if result is not None else "failed",
            "face": bond["face"],
            "coupon_rate": bond["coupon_rate"],
            "yield": bond["yield"],
            "settlement_date": bond["settlement_date"],
            "frequency": bond["frequency"],
            "day_count": bond["day_count"],
            "amortization": bond.get("amortization", "bullet"),
            "ex_coupon_days": ex_days[i],
            "clean": None if result is None else result.clean,
            "dirty": None if result is None else result.dirty,
            "accrued": None if result is None else result.accrued,
            "error": errors.get(i),
        })

    failing_rows = [row for row in bonds if row["status"] == "failed" or row["id"] in failure_ids]

    page_start = (request.page - 1) * request.page_size
    page_rows = bonds[page_start:page_start + request.page_size]

    def check_block(name: str, applicable: int, fails: list[tuple[str, str, str]]) -> dict[str, Any]:
        return {
            "applicable": applicable,
            "passed": applicable - len(fails),
            "failed": len(fails),
            "failures": [
                {"bond_id": bond_id, "check": check, "detail": detail}
                for bond_id, check, detail in fails[:FAILURE_CAP]
            ],
        }

    invariants = {
        "dirty_clean_parity": check_block("dirty_clean_parity", len(ok_indices), [f for f in failures if f[1] == "dirty == clean + accrued"]),
        "accrued_range": check_block("accrued_range", len(positive_coupon_indices), accrued_fails),
        "price_yield_monotonicity": check_block("price_yield_monotonicity", len(mono_indices), mono_fails),
        "positive_convexity": check_block("positive_convexity", sample_size, convexity_fails),
        "ytm_round_trip": check_block("ytm_round_trip", sample_size, roundtrip_fails),
        "determinism_check": {
            "requested": request.run_determinism_check,
            "passed": request.run_determinism_check and not determinism_fails,
            "output_sha256": output_hash,
            "failures": [
                {"bond_id": bond_id, "check": check, "detail": detail}
                for bond_id, check, detail in determinism_fails
            ],
        },
    }

    invariants["applicability_notes"] = {
        "dirty_clean_parity": "every priced bond",
        "accrued_range": "priced bonds with ex_coupon_days=0 and coupon_rate >= 0 (engine check assumes a positive coupon)",
        "price_yield_monotonicity": "priced bonds with ex_coupon_days=0 and coupon_rate >= 0 (+1bp bump through batch_price)",
        "positive_convexity": f"seeded sample of {sample_size} priced bonds",
        "ytm_round_trip": f"seeded sample of {sample_size} priced bonds; solver re-priced with the bond's own ex_coupon_days",
    }

    total_failures = (
        invariants["dirty_clean_parity"]["failed"]
        + invariants["accrued_range"]["failed"]
        + invariants["price_yield_monotonicity"]["failed"]
        + invariants["positive_convexity"]["failed"]
        + invariants["ytm_round_trip"]["failed"]
        + len(determinism_fails)
    )

    payload = {
        "run_id": hashlib.sha256((json.dumps(request.model_dump(mode="json"), sort_keys=True) + created_utc).encode()).hexdigest()[:16],
        "created_utc": created_utc,
        "summary": {
            "mode": request.mode,
            "seed": request.seed,
            "requested_count": request.count,
            "generated_count": len(corpus),
            "priced": len(ok_indices),
            "pricing_failures": len(corpus) - len(ok_indices),
            "invariant_failures_total": total_failures,
            "output_sha256": output_hash,
            "edge_cases_requested": request.edge_cases,
            "compute_ms": (time.perf_counter() - started) * 1000.0,
        },
        "invariants": invariants,
        "bonds": page_rows,
        "failing_rows": failing_rows[:FAILURE_CAP],
        "pagination": {
            "page": request.page,
            "page_size": request.page_size,
            "total": len(bonds),
            "pages": max(1, math.ceil(len(bonds) / request.page_size)),
        },
    }

    _store_run(payload["run_id"], payload, bonds)
    return payload


_RUNS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def _store_run(run_id: str, payload: dict[str, Any], bonds: list[dict[str, Any]]) -> None:
    now = time.monotonic()
    for key in list(_RUNS):
        entry = _RUNS[key]
        if entry["expires_monotonic"] <= now or len(_RUNS) > config.RUN_BUFFER_SIZE:
            _RUNS.pop(key, None)
        else:
            break
    _RUNS[run_id] = {
        "created_monotonic": now,
        "expires_monotonic": now + config.RUN_BUFFER_TTL_S,
        "payload": payload,
        "bonds": bonds,
    }
    while len(_RUNS) > config.RUN_BUFFER_SIZE:
        _RUNS.popitem(last=False)


def get_run(run_id: str) -> Optional[dict[str, Any]]:
    entry = _RUNS.get(run_id)
    if entry is None or entry["expires_monotonic"] <= time.monotonic():
        return None
    return entry


def export_run(run_id: str, fmt: str) -> Optional[bytes]:
    entry = get_run(run_id)
    if entry is None:
        return None
    if fmt == "json":
        document = {
            "run_id": run_id,
            "created_utc": entry["payload"]["created_utc"],
            "summary": entry["payload"]["summary"],
            "bonds": entry["bonds"],
        }
        return json.dumps(document, indent=2).encode()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(entry["bonds"][0].keys()) if entry["bonds"] else ["id"])
    writer.writeheader()
    for row in entry["bonds"]:
        writer.writerow(row)
    return buffer.getvalue().encode()