"""PHASE 6a end-to-end pipeline for `make run`.

Order (the PHASE 6a decision, final):
  1. generate the seeded corpus    (corpus.generate, DEFAULT_N / DEFAULT_SEED)
  2. price the whole batch         (batch.batch_price - NumPy fast path when
                                    installed, scalar reference otherwise)
  3. run the five self-checks      (below)
  4. write out/report.html and out/timing.json
  5. print a summary

Self-checks (full corpus unless noted):
  1. dirty == clean + accrued       (float identity - tolerance documented)
  2. accrued within [0, coupon]     (the corpus never uses an ex-coupon period)
  3. price decreases when yield rises by 1 bp
  4. yield round trip on a seeded sample of 1,000 bonds
  5. two identical runs give the same output hash

On any self-check failure: print the first 5 failing bond IDs, exit 1.
Timing lives only in the terminal and out/timing.json - never in the HTML
(report.py contract); the HTML carries the batch output SHA-256 instead.
"""
from __future__ import annotations

import json
import math
import random
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import batch as _batch
from .corpus import DEFAULT_N, DEFAULT_SEED, generate
from .model import Instrument
from .pricing import price, settle_flows
from .report import _batch_output_sha256, build_report
from .risk import risk
from .schedule import build_schedule
from .solver import solve_yield

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "out"

# Self-check tolerances, chosen from measured corpus behaviour (no hand math):
#   (dirty - accrued) + accrued == dirty holds only to ~1 ulp in float64
#   (measured worst 2.3e-13 on the default corpus; 50/10000 bonds differ at
#   exact equality), so the identity is checked with isclose.  Check 1's rel_tol
#   is tightened to 1e-12 (owner decision, parity-consistent); abs_tol is
#   tightened to 1e-11 in step with it, because for prices below 1000 the rel
#   term (1e-12 * max(|dirty|, |clean+accrued|)) is under 1e-9, so an abs_tol
#   of 1e-9 alone would decide isclose everywhere and the tightened rel_tol
#   would never bind.  At 1e-11 both terms are meaningful across the corpus
#   price range, and the worst measured float noise (2.3e-13) still passes with
#   over 40x margin.  The round-trip tolerance has ~9 orders of magnitude of
#   measured margin (worst 1.8e-15).
IDENTITY_REL_TOL = 1e-12
IDENTITY_ABS_TOL = 1e-11
ROUNDTRIP_TOL = 1e-6
ROUNDTRIP_SAMPLE = 1000      # PHASE 6a decision: seeded sample of 1,000 bonds
ROUNDTRIP_SEED = 54321       # fixed -> the sample itself is deterministic

Failure = Tuple[str, str, str]  # (bond_id, check_name, detail)


# --------------------------------------------------------------------------- #
# Corpus -> engine arrays
# --------------------------------------------------------------------------- #
def _build(corpus: List[Dict[str, Any]]):
    """Corpus dicts -> (instruments, settlements, yields)."""
    insts: List[Instrument] = []
    settles: List[date] = []
    ys: List[float] = []
    for b in corpus:
        insts.append(Instrument(
            face=float(b["face"]),
            coupon_rate=float(b["coupon_rate"]),
            issue_date=date.fromisoformat(b["issue_date"]),
            maturity_date=date.fromisoformat(b["maturity_date"]),
            frequency=int(b["frequency"]),
            day_count=b["day_count"],
            amortization=b.get("amortization", "bullet"),
        ))
        settles.append(date.fromisoformat(b["settlement_date"]))
        ys.append(float(b["yield"]))
    return insts, settles, ys


def _batch_results(corpus, results) -> List[Dict[str, Any]]:
    """Deterministic batch-output rows (what the report hashes)."""
    return [
        {"id": b["id"], "status": "priced",
         "clean": r.clean, "dirty": r.dirty, "accrued": r.accrued}
        for b, r in zip(corpus, results)
    ]


# --------------------------------------------------------------------------- #
# The five self-checks (each returns a list of failures)
# --------------------------------------------------------------------------- #
def check_dirty_identity(corpus, results) -> List[Failure]:
    fails: List[Failure] = []
    for b, r in zip(corpus, results):
        if not math.isclose(r.dirty, r.clean + r.accrued,
                            rel_tol=IDENTITY_REL_TOL, abs_tol=IDENTITY_ABS_TOL):
            fails.append((b["id"], "dirty == clean + accrued",
                          f"dirty={r.dirty!r} clean={r.clean!r} accrued={r.accrued!r}"))
    return fails


def check_accrued_range(corpus, insts, settles, results) -> List[Failure]:
    fails: List[Failure] = []
    for b, inst, settle, r in zip(corpus, insts, settles, results):
        coupon = settle_flows(inst, settle, 0).coupon
        if not (0.0 <= r.accrued <= coupon):
            fails.append((b["id"], "accrued within [0, coupon]",
                          f"accrued={r.accrued!r} coupon={coupon!r}"))
    return fails


def check_monotone(corpus, insts, settles, ys, results) -> List[Failure]:
    up = _batch.batch_price(insts, settles, [y + 0.0001 for y in ys], 0)
    fails: List[Failure] = []
    for b, r, u in zip(corpus, results, up):
        if not (u.dirty < r.dirty):
            fails.append((b["id"], "price decreases at +1 bp",
                          f"dirty(y)={r.dirty!r} dirty(y+1bp)={u.dirty!r}"))
    return fails


def check_roundtrip(corpus, insts, settles, ys, results,
                    sample_size: int = ROUNDTRIP_SAMPLE) -> List[Failure]:
    rng = random.Random(ROUNDTRIP_SEED)
    # min() keeps main()'s default-corpus sampling stream byte-identical
    # (sample_size <= len(corpus) there); smaller corpora -- the web
    # corpus-run endpoint (WEBAPP.md W2) -- sample everything they have.
    sample = rng.sample(range(len(corpus)), min(sample_size, len(corpus)))
    fails: List[Failure] = []
    for i in sample:
        b, y, r = corpus[i], ys[i], results[i]
        yr = solve_yield(insts[i], settles[i], r.dirty, y0=y)
        if not yr.converged:
            fails.append((b["id"], "yield round trip", f"not converged: {yr.reason}"))
        elif abs(yr.value - y) > ROUNDTRIP_TOL:
            fails.append((b["id"], "yield round trip",
                          f"y={y!r} recovered={yr.value!r} err={abs(yr.value - y):.3e}"))
    return fails


def check_determinism(corpus, results, n: int = DEFAULT_N,
                      seed: int = DEFAULT_SEED) -> List[Failure]:
    """Regenerate + reprice the corpus; the batch output hash must match the
    first run's (two identical runs, same output hash).  The defaults
    reproduce make run exactly; the web corpus-run endpoint passes its own
    (n, seed) (WEBAPP.md W2)."""
    h1 = _batch_output_sha256(_batch_results(corpus, results))
    corpus2 = generate(n, seed)
    insts2, settles2, ys2 = _build(corpus2)
    results2 = _batch.batch_price(insts2, settles2, ys2, 0)
    h2 = _batch_output_sha256(_batch_results(corpus2, results2))
    if h1 == h2:
        return []
    for b, r1, r2 in zip(corpus, results, results2):
        if (r1.clean, r1.dirty, r1.accrued) != (r2.clean, r2.dirty, r2.accrued):
            return [(b["id"], "identical runs, same hash",
                     f"first divergence; hash {h1[:12]}... != {h2[:12]}...")]
    return [("(corpus)", "identical runs, same hash",
             f"hash mismatch over identical results: {h1[:12]}... != {h2[:12]}...")]


# --------------------------------------------------------------------------- #
# Report data (representative bond = first corpus bond; batch = whole corpus)
# --------------------------------------------------------------------------- #
def _representative_data(corpus, insts, settles, ys, results, batch_results) -> Dict[str, Any]:
    b0, inst0, settle0, y0, r0 = corpus[0], insts[0], settles[0], ys[0], results[0]
    schedule = build_schedule(inst0)
    rr = risk(inst0, settle0, y0, 0)
    curve: List[List[float]] = []
    for k in range(-10, 11):
        yy = y0 + k * 0.005
        if 1.0 + yy / inst0.frequency <= 0.0:
            continue
        curve.append([yy, price(inst0, settle0, yy, 0).dirty])
    return {
        "bond_id": b0["id"],
        "inputs": {
            "face": float(b0["face"]),
            "coupon_rate": float(b0["coupon_rate"]),
            "issue_date": b0["issue_date"],
            "maturity_date": b0["maturity_date"],
            "frequency": int(b0["frequency"]),
            "day_count": b0["day_count"],
            "calendar": inst0.calendar,
            "bd_convention": inst0.bd_convention,
            "stub_front": inst0.stub_front,
            "stub_back": inst0.stub_back,
            "eom": bool(inst0.eom),
            "settlement": b0["settlement_date"],
            "yield": y0,
        },
        "schedule": [
            {"payment_date": p.payment_date.isoformat(),
             "coupon": p.coupon_amount,
             "principal": p.principal,
             "total": p.coupon_amount + p.principal,
             "year_fraction": p.year_fraction,
             "remaining_notional": p.remaining_notional}
            for p in schedule
        ],
        "price": {"clean": r0.clean, "dirty": r0.dirty, "accrued": r0.accrued,
                  "accrued_amount": r0.accrued_amount,
                  "settlement_amount": r0.settlement_amount},
        "risk": {"macaulay": rr.macaulay, "modified": rr.modified,
                 "convexity": rr.convexity, "dv01": rr.dv01,
                 "effective_duration": rr.effective_duration,
                 "elasticity": rr.elasticity, "dp_dy": rr.dp_dy},
        "curve": curve,
        "batch": {"count": len(batch_results), "failures": 0,
                  "results": batch_results},
    }


# --------------------------------------------------------------------------- #
# Pipeline entry point
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    t_start = time.perf_counter()
    print("== yubi_bond make run (PHASE 6a) ==")

    # 1. generate the corpus
    t0 = time.perf_counter()
    corpus = generate(DEFAULT_N, DEFAULT_SEED)
    gen_s = time.perf_counter() - t0
    print(f"generate: {len(corpus)} bonds (seed {DEFAULT_SEED}) in {gen_s:.2f}s")

    insts, settles, ys = _build(corpus)

    # 2. price the whole batch (fast path if present, else scalar)
    t0 = time.perf_counter()
    try:
        results = _batch.batch_price(insts, settles, ys, 0)
    except Exception as exc:  # pricing failure is a hard pipeline error
        print(f"pricing failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    price_s = time.perf_counter() - t0
    if _batch.np is None or _batch.bullet_dirty is None:
        path = "scalar fallback"
    else:
        path = "numba kernel"
    print(f"price: {len(results)} bonds via {path} in {price_s:.2f}s")

    batch_results = _batch_results(corpus, results)
    batch_sha = _batch_output_sha256(batch_results)

    # 3. self-checks
    t0 = time.perf_counter()
    checks = [
        ("dirty == clean + accrued", check_dirty_identity(corpus, results)),
        ("accrued within [0, coupon]", check_accrued_range(corpus, insts, settles, results)),
        ("price decreases at +1 bp", check_monotone(corpus, insts, settles, ys, results)),
        (f"yield round trip ({ROUNDTRIP_SAMPLE} sample)",
         check_roundtrip(corpus, insts, settles, ys, results)),
        ("identical runs, same hash", check_determinism(corpus, results)),
    ]
    check_s = time.perf_counter() - t0

    all_fails: List[Failure] = []
    print("self-checks:")
    for name, fails in checks:
        status = "PASS" if not fails else f"FAIL ({len(fails)})"
        print(f"  {name:<36} {status}")
        all_fails.extend(fails)

    if all_fails:
        print(f"SELF-CHECK FAILURES (first 5 of {len(all_fails)}):")
        for bid, name, detail in all_fails[:5]:
            print(f"  {bid}  [{name}]  {detail}")
        return 1

    # 4. write out/report.html and out/timing.json
    t0 = time.perf_counter()
    data = _representative_data(corpus, insts, settles, ys, results, batch_results)
    html_text = build_report(data)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = OUT_DIR / "report.html"
    report_path.write_text(html_text, encoding="utf-8")
    report_s = time.perf_counter() - t0
    print(f"report: wrote {report_path} ({len(html_text)} bytes) in {report_s:.2f}s")

    total_s = time.perf_counter() - t_start
    timing = {
        "corpus_n": len(corpus),
        "corpus_seed": DEFAULT_SEED,
        "priced": len(results),
        "failed": 0,
        "price_path": path,
        "batch_sha256": batch_sha,
        "generate_s": gen_s,
        "price_s": price_s,
        "selfcheck_s": check_s,
        "report_s": report_s,
        "total_s": total_s,
        "report_path": str(report_path.relative_to(ROOT)),
    }
    timing_path = OUT_DIR / "timing.json"
    timing_path.write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")
    print(f"timing: wrote {timing_path}")

    # 5. summary
    print(f"summary: {len(results)} priced, 0 failed, "
          f"batch sha256 {batch_sha[:16]}..., total {total_s:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())