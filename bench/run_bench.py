"""PHASE 6 benchmarks for the yubi-challenge bond engine.

Sections (per the PHASE 6 decisions — final, not to be reconsidered):

  A. Array-level kernel throughput: ``fast_kernels.bullet_dirty`` on synthetic
     arrays (same seeded generator draws as tests/test_fast_kernels.py) at
     batch sizes 100 / 1,000 / 10,000 / 100,000 / 1,000,000. Seconds and
     bonds per second; the 1,000,000 batch uses 10 repetitions instead of 30.
  B. End-to-end from term sheets: ``corpus.generate(n)`` for n = 100 / 1,000 /
     10,000, then the full batch pricing, split into schedule/flow
     construction and kernel pricing. Bonds per second for the whole pipeline.
  C. Scalar single-bond latency: price(yield -> dirty) and solve_yield
     (price -> yield), p50/p95/p99 over 10,000 individually timed calls on a
     seeded sample. Results are discarded inside the timed loop.
  D. Scaling check: time per bond at each end-to-end batch size from (B).

Protocol:
  - One JIT/first-touch warm-up call per measured section, excluded from all
    timing.
  - ``time.perf_counter_ns`` for every measurement.
  - Block measurements (A, B) repeated REPS times (REPS_LARGE at 1,000,000).
  - Every metric reports median, p95, p99, min, max and a 95% bootstrap
    confidence interval of the median: 1,000 resamples drawn from
    ``numpy.random.default_rng(20261220)``.

Writes out/bench.json and out/bench.md (``make bench``; ``make run`` never
runs this script). All numbers come from this one machine — the environment
block in both outputs says so plainly. Stdlib + NumPy only; no new
dependencies.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = str(REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from yubi_bond.corpus import DEFAULT_SEED, generate  # noqa: E402
from yubi_bond.daycount import get as get_daycount  # noqa: E402
from yubi_bond.errors import PricingError  # noqa: E402
from yubi_bond.fast_kernels import bullet_dirty  # noqa: E402
from yubi_bond.pricing import PriceResult, price, settle_flows  # noqa: E402
from yubi_bond.solver import solve_yield  # noqa: E402
from yubi_bond.run import _build  # noqa: E402

# --------------------------------------------------------------------------- #
# Protocol constants (PHASE 6 decisions)
# --------------------------------------------------------------------------- #
REPS = 30                  # block repetitions for sections A and B
REPS_LARGE = 10            # the 1,000,000 kernel batch uses 10 instead of 30
BOOTSTRAP_SEED = 20261220  # seeded numpy Generator for the median CI
BOOTSTRAP_RESAMPLES = 1000
SYNTH_SEED = 20261220      # same seed as tests/test_fast_kernels.py synthetic arrays
KERNEL_SIZES: Tuple[int, ...] = (100, 1_000, 10_000, 100_000, 1_000_000)
LARGE_BATCH = 1_000_000
E2E_SIZES: Tuple[int, ...] = (100, 1_000, 10_000)
SCALAR_CALLS = 10_000
TIMER = time.perf_counter_ns

CENT = Decimal("0.01")


# --------------------------------------------------------------------------- #
# Statistics helpers
# --------------------------------------------------------------------------- #
def _bootstrap_ci_of_median(values: np.ndarray) -> Tuple[float, float]:
    """95% CI of the median: BOOTSTRAP_RESAMPLES resamples of size n drawn
    from numpy.random.default_rng(BOOTSTRAP_SEED), percentiles 2.5/97.5."""
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    n = values.size
    meds = np.empty(BOOTSTRAP_RESAMPLES, dtype=np.float64)
    for i in range(BOOTSTRAP_RESAMPLES):
        meds[i] = np.median(values[rng.integers(0, n, n)])
    lo, hi = np.percentile(meds, [2.5, 97.5])
    return float(lo), float(hi)


def _stats(samples: Sequence[float]) -> Dict[str, float]:
    """median / p95 / p99 / min / max + CI of the median, in the unit given."""
    a = np.asarray(samples, dtype=np.float64)
    lo, hi = _bootstrap_ci_of_median(a)
    return {
        "median": float(np.median(a)),
        "p95": float(np.percentile(a, 95)),
        "p99": float(np.percentile(a, 99)),
        "min": float(a.min()),
        "max": float(a.max()),
        "ci95_low": lo,
        "ci95_hi": hi,
    }


# --------------------------------------------------------------------------- #
# Environment block
# --------------------------------------------------------------------------- #
def _read_cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _read_ram_total_kb() -> int:
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def _pkg_version(name: str) -> str:
    try:
        from importlib.metadata import PackageNotFoundError, version
        try:
            return version(name)
        except PackageNotFoundError:
            return "unknown"
    except ImportError:  # pragma: no cover
        return "unknown"


def _git_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        return out.stdout.strip() if out.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def environment() -> Dict[str, Any]:
    ram_kb = _read_ram_total_kb()
    return {
        "cpu_model": _read_cpu_model(),
        "logical_cores": os.cpu_count(),
        "ram_total_kb": ram_kb,
        "ram_total_gb": round(ram_kb / (1024.0 * 1024.0), 2),
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "numba_version": _pkg_version("numba"),
        "llvmlite_version": _pkg_version("llvmlite"),
        "git_commit": _git_sha(),
        "corpus_seed": DEFAULT_SEED,
        "machine_note": (
            "All numbers in this file were measured on this one machine; "
            "they are not portable claims about other hardware."
        ),
    }


# --------------------------------------------------------------------------- #
# Section A — array-level kernel throughput
# --------------------------------------------------------------------------- #
def _synthetic_arrays(n: int, seed: int = SYNTH_SEED):
    """Mirror tests/test_fast_kernels.py::_synthetic_bonds draw-for-draw
    (same seeded Generator, same call order, same ranges, same dtypes) so
    section A measures the workload the PHASE 4 test used."""
    rng = np.random.default_rng(seed)
    w = rng.uniform(0.0, 1.0, n)
    coupons = rng.uniform(0.0, 120.0, n)
    faces = rng.choice(np.array([100.0, 1000.0]), size=n)
    freqs = rng.choice(np.array([1, 2, 4, 12]), size=n)
    yields = rng.uniform(-0.01, 0.15, n)
    ns = rng.integers(1, 361, size=n)
    return (
        np.ascontiguousarray(w, dtype=np.float64),
        np.ascontiguousarray(coupons, dtype=np.float64),
        np.ascontiguousarray(faces, dtype=np.float64),
        np.ascontiguousarray(freqs, dtype=np.int64),
        np.ascontiguousarray(yields, dtype=np.float64),
        np.ascontiguousarray(ns, dtype=np.int64),
    )


def bench_kernel(sizes: Sequence[int] = KERNEL_SIZES, reps: int = REPS) -> List[Dict[str, Any]]:
    if bullet_dirty is None:
        raise RuntimeError(
            "section A requires the Numba kernel (numpy + numba per requirements.txt)"
        )
    arrays = _synthetic_arrays(max(sizes))
    # JIT warm-up (compilation) on the smallest slice — excluded from timing.
    small = min(sizes)
    bullet_dirty(*(a[:small] for a in arrays))

    rows: List[Dict[str, Any]] = []
    for n in sizes:
        sl = tuple(a[:n] for a in arrays)
        r = REPS_LARGE if n == LARGE_BATCH else reps
        samples: List[float] = []
        for _ in range(r):
            t0 = TIMER()
            bullet_dirty(*sl)
            samples.append((TIMER() - t0) / 1e9)
        st = _stats(samples)
        rows.append({
            "batch_size": n,
            "reps": r,
            "seconds": st,
            "bonds_per_second": n / st["median"],
        })
    return rows


# --------------------------------------------------------------------------- #
# Section B — end-to-end pipeline (mirrors batch.batch_price internals)
# --------------------------------------------------------------------------- #
def price_split(
    instruments,
    settlements,
    yields,
    ex_coupon_days: int = 0,
) -> Tuple[List[Optional[PriceResult]], int, int]:
    """Mirror of ``batch.batch_price`` internals, split into two timed phases.

    construct phase: per-bond ``settle_flows`` (schedule/flow construction)
        plus derivation of the kernel input arrays — everything batch_price
        does before its kernel call.
    price phase: the ``bullet_dirty`` kernel call plus per-bond accrued/clean
        assembly with Decimal ROUND_HALF_EVEN presentation rounding.

    Returns ``(results, construct_ns, price_ns)``. The results are
    bit-identical to ``batch_price(...)`` — tests/test_bench.py pins that on
    a tiny corpus (PHASE 4 decision: fast == scalar bit-identical).
    """
    results: List[Optional[PriceResult]] = [None] * len(instruments)
    bullet_slots: List[int] = []
    bullet_flows: List[Any] = []
    w_list: List[float] = []
    coupon_list: List[float] = []
    face_list: List[float] = []
    freq_list: List[int] = []
    yield_list: List[float] = []
    n_list: List[int] = []

    t0 = TIMER()
    for k, (inst, settle, y) in enumerate(zip(instruments, settlements, yields)):
        # Fast path is bullet/zero-coupon only; amortizing bonds go through
        # the scalar reference path (Phase 2b decision) — same as batch_price.
        if inst.amortization != "bullet":
            results[k] = price(inst, settle, y, ex_coupon_days)
            continue

        fl = settle_flows(inst, settle, ex_coupon_days)
        b = 1.0 + y / inst.frequency
        if b <= 0.0:
            raise PricingError(f"yield {y} not allowed: b must be > 0")

        bullet_slots.append(k)
        bullet_flows.append(fl)
        w_list.append(fl.w)
        coupon_list.append(fl.coupon)
        face_list.append(inst.face)
        freq_list.append(inst.frequency)
        yield_list.append(y)
        n_list.append(len(fl.flows))

    if bullet_slots:
        arrs = (
            np.array(w_list, dtype=np.float64),
            np.array(coupon_list, dtype=np.float64),
            np.array(face_list, dtype=np.float64),
            np.array(freq_list, dtype=np.int64),
            np.array(yield_list, dtype=np.float64),
            np.array(n_list, dtype=np.int64),
        )
    construct_ns = TIMER() - t0

    t1 = TIMER()
    if bullet_slots:
        dirty_vals = bullet_dirty(*arrs)
    else:
        dirty_vals = ()

    for slot, fl, d in zip(bullet_slots, bullet_flows, dirty_vals):
        dirty = float(d)

        # Accrued (scalar — not worth vectorizing), same as batch_price.
        if fl.in_ex:
            accrued = -fl.coupon * fl.w
        else:
            dc = get_daycount(instruments[slot].day_count)
            ctx = {
                "frequency": instruments[slot].frequency,
                "termination": instruments[slot].maturity_date,
                "ref_start": fl.prev,
                "ref_end": fl.next,
            }
            d_prev_settle = dc.year_fraction(fl.prev, settlements[slot], **ctx)
            d_prev_next = dc.year_fraction(fl.prev, fl.next, **ctx)
            accrued = fl.coupon * d_prev_settle / d_prev_next

        clean = dirty - accrued
        results[slot] = PriceResult(
            dirty=dirty,
            clean=clean,
            accrued=accrued,
            w=fl.w,
            prev=fl.prev,
            next=fl.next,
            flows=fl.flows,
            accrued_amount=Decimal(accrued).quantize(CENT, rounding=ROUND_HALF_EVEN),
            settlement_amount=Decimal(dirty).quantize(CENT, rounding=ROUND_HALF_EVEN),
        )
    price_ns = TIMER() - t1
    return results, construct_ns, price_ns


def bench_e2e(sizes: Sequence[int] = E2E_SIZES, reps: int = REPS) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for n in sizes:
        # Warm-up: one full pass (JIT + first-touch), excluded from timing.
        term = generate(n)
        insts, settles, ys = _build(term)
        price_split(insts, settles, ys)

        gen_s: List[float] = []
        con_s: List[float] = []
        pri_s: List[float] = []
        tot_s: List[float] = []
        for _ in range(reps):
            t0 = TIMER()
            term = generate(n)
            t1 = TIMER()
            insts, settles, ys = _build(term)
            t2 = TIMER()
            results, con_ns, pri_ns = price_split(insts, settles, ys)
            t3 = TIMER()
            gen_s.append((t1 - t0) / 1e9)
            # construct phase = instrument build + schedule/flow construction
            con_s.append(((t2 - t1) + con_ns) / 1e9)
            pri_s.append(pri_ns / 1e9)
            tot_s.append((t3 - t0) / 1e9)

        g, c, p, t = _stats(gen_s), _stats(con_s), _stats(pri_s), _stats(tot_s)
        rows.append({
            "n": n,
            "reps": reps,
            "generate_s": g,
            "construct_s": c,
            "price_s": p,
            "total_s": t,
            "bonds_per_second_e2e": n / t["median"],
        })
    return rows


# --------------------------------------------------------------------------- #
# Section C — scalar single-bond latency
# --------------------------------------------------------------------------- #
def bench_scalar(calls: int = SCALAR_CALLS) -> Dict[str, Any]:
    term = generate(calls)  # seeded sample (DEFAULT_SEED)
    insts, settles, ys = _build(term)
    # Untimed setup: target dirty prices for the yield-from-price metric.
    targets = [price(i, s, y).dirty for i, s, y in zip(insts, settles, ys)]
    # Warm-up calls (excluded): first-touch effects per metric.
    price(insts[0], settles[0], ys[0])
    solve_yield(insts[0], settles[0], targets[0])

    def timed_pass(pairs, fn):
        """One pass of `calls` individually timed invocations. Results are
        discarded (not retained) inside the loop. Returns per-call samples in
        microseconds plus the whole-pass aggregate wall time per call."""
        samples: List[float] = []
        t0 = TIMER()
        for args in pairs:
            t1 = TIMER()
            fn(*args)
            # ns -> microseconds: divide by 1e3 (1e6 would give milliseconds).
            samples.append((TIMER() - t1) / 1e3)
        wall_us = (TIMER() - t0) / 1e3 / len(pairs)
        return samples, wall_us

    pv, pw = timed_pass(list(zip(insts, settles, ys)), price)
    sv, sw = timed_pass(list(zip(insts, settles, targets)), solve_yield)

    p_stats = _stats(pv)
    p_stats["aggregate_wall_us_per_call"] = pw
    s_stats = _stats(sv)
    s_stats["aggregate_wall_us_per_call"] = sw

    return {
        "calls": calls,
        "price_from_yield_us": p_stats,
        "yield_from_price_us": s_stats,
    }


# --------------------------------------------------------------------------- #
# Section D — scaling check
# --------------------------------------------------------------------------- #
def scaling_rows(e2e_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for r in e2e_rows:
        n = r["n"]
        rows.append({
            "batch_size": n,
            "us_per_bond_total": r["total_s"]["median"] / n * 1e6,
            "us_per_bond_construct": r["construct_s"]["median"] / n * 1e6,
            "us_per_bond_price": r["price_s"]["median"] / n * 1e6,
            "bonds_per_second_e2e": r["bonds_per_second_e2e"],
        })
    return rows


# --------------------------------------------------------------------------- #
# Markdown rendering (measured values only — no conclusions)
# --------------------------------------------------------------------------- #
def _f_s(v: float) -> str:
    return f"{v:.6f}"


def _f_us(v: float) -> str:
    return f"{v:.3f}"


def _f_bps(v: float) -> str:
    return f"{v:,.0f}"


def _md_table(headers: List[str], rows: List[List[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def render_md(results: Dict[str, Any]) -> str:
    env = results["environment"]
    proto = results["protocol"]
    lines: List[str] = []

    lines.append("# Benchmarks — yubi-challenge bond engine (PHASE 6)")
    lines.append("")
    lines.append(
        "Measured values only. All numbers below come from this one machine "
        "(see the environment block); they are not portable claims about "
        "other hardware."
    )
    lines.append("")

    lines.append("## Environment")
    lines.append("")
    lines.append(_md_table(
        ["field", "value"],
        [[k, str(v)] for k, v in env.items()],
    ))
    lines.append("")

    lines.append("## Protocol")
    lines.append("")
    lines.append(f"- Timer: `{proto['timer']}`.")
    lines.append("- One warm-up call per measured section (JIT compile / "
                 "first-touch), excluded from all timing.")
    lines.append(f"- Block measurements (A, B): {proto['block_reps']} repetitions "
                 f"per size; {proto['large_batch_reps']} for the "
                 f"{LARGE_BATCH:,} kernel batch.")
    lines.append(f"- Per metric: median, p95, p99, min, max, and a 95% bootstrap "
                 f"CI of the median ({BOOTSTRAP_RESAMPLES:,} resamples from "
                 f"numpy.random.default_rng({BOOTSTRAP_SEED})).")
    lines.append(f"- Section C: {proto['scalar_calls']:,} individually timed calls "
                 "on a seeded corpus sample; results discarded inside the timed "
                 "loop; `aggregate_wall_us_per_call` is the whole-pass wall time "
                 "per call (cross-check).")
    lines.append("")

    lines.append("## A. Array-level kernel throughput (`bullet_dirty`)")
    lines.append("")
    a_rows = [[
        f"{r['batch_size']:,}", str(r["reps"]),
        _f_s(r["seconds"]["median"]), _f_s(r["seconds"]["p95"]),
        _f_s(r["seconds"]["p99"]), _f_s(r["seconds"]["min"]),
        _f_s(r["seconds"]["max"]), _f_s(r["seconds"]["ci95_low"]),
        _f_s(r["seconds"]["ci95_hi"]), _f_bps(r["bonds_per_second"]),
    ] for r in results["A_kernel_throughput"]]
    lines.append(_md_table(
        ["batch_size", "reps", "median_s", "p95_s", "p99_s", "min_s", "max_s",
         "ci95_low_s", "ci95_hi_s", "bonds_per_second"],
        a_rows,
    ))
    lines.append("")

    lines.append("## B. End-to-end pipeline from term sheets")
    lines.append("")
    stat_headers = ["median_s", "p95_s", "p99_s", "min_s", "max_s",
                    "ci95_low_s", "ci95_hi_s"]

    def phase_table(key: str) -> str:
        rows = [[f"{r['n']:,}"] + [_f_s(r[key][s]) for s in
                ("median", "p95", "p99", "min", "max", "ci95_low", "ci95_hi")]
                for r in results["B_end_to_end"]]
        return _md_table(["n"] + stat_headers, rows)

    lines.append("### B.1 `corpus.generate(n)`")
    lines.append("")
    lines.append(phase_table("generate_s"))
    lines.append("")
    lines.append("### B.2 schedule/flow construction (incl. instrument build)")
    lines.append("")
    lines.append(phase_table("construct_s"))
    lines.append("")
    lines.append("### B.3 kernel pricing (incl. presentation rounding)")
    lines.append("")
    lines.append(phase_table("price_s"))
    lines.append("")
    lines.append("### B.4 whole pipeline (bonds per second)")
    lines.append("")
    tot_rows = [[f"{r['n']:,}"] + [_f_s(r["total_s"][s]) for s in
                  ("median", "p95", "p99", "min", "max", "ci95_low", "ci95_hi")]
                  + [_f_bps(r["bonds_per_second_e2e"])]
                  for r in results["B_end_to_end"]]
    lines.append(_md_table(["n"] + stat_headers + ["bonds_per_second"], tot_rows))
    lines.append("")

    lines.append("## C. Scalar single-bond latency (microseconds)")
    lines.append("")
    c = results["C_scalar_latency_us"]
    c_rows = []
    for metric, label in (("price_from_yield_us", "price (yield -> dirty)"),
                          ("yield_from_price_us", "solve_yield (price -> yield)")):
        d = c[metric]
        c_rows.append([label, _f_us(d["median"]), _f_us(d["p95"]), _f_us(d["p99"]),
                       _f_us(d["min"]), _f_us(d["max"]), _f_us(d["ci95_low"]),
                       _f_us(d["ci95_hi"]), _f_us(d["aggregate_wall_us_per_call"])])
    lines.append(_md_table(
        ["metric", "median_us", "p95_us", "p99_us", "min_us", "max_us",
         "ci95_low_us", "ci95_hi_us", "aggregate_wall_us_per_call"],
        c_rows,
    ))
    lines.append("")

    lines.append("## D. Scaling check: time per bond at each end-to-end size")
    lines.append("")
    d_rows = [[f"{r['batch_size']:,}", _f_us(r["us_per_bond_total"]),
               _f_us(r["us_per_bond_construct"]), _f_us(r["us_per_bond_price"]),
               _f_bps(r["bonds_per_second_e2e"])]
              for r in results["D_scaling_per_bond"]]
    lines.append(_md_table(
        ["batch_size", "us_per_bond_total", "us_per_bond_construct",
         "us_per_bond_price", "bonds_per_second"],
        d_rows,
    ))
    lines.append("")

    lines.append("## What each number includes")
    lines.append("")
    lines.append("- **A**: one `bullet_dirty` call on synthetic arrays of exactly "
                 "that size (seeded Generator draws identical to "
                 "tests/test_fast_kernels.py); JIT warm-up excluded; "
                 "`bonds_per_second` = batch_size / median seconds.")
    lines.append("- **B.1**: wall time of `corpus.generate(n)` only.")
    lines.append("- **B.2**: instrument construction from term sheets plus "
                 "per-bond `settle_flows` (schedule/flow construction) and "
                 "kernel input array derivation — the work `batch_price` does "
                 "before its kernel call; flows are retained for pricing, as "
                 "in the real pipeline.")
    lines.append("- **B.3**: the `bullet_dirty` kernel call plus per-bond "
                 "accrued/clean assembly with Decimal ROUND_HALF_EVEN "
                 "presentation rounding; excludes schedule/flow construction.")
    lines.append("- **B.4**: wall time of the whole pass (generate + construct "
                 "+ price) with contiguous timing windows; "
                 "`bonds_per_second` = n / median total seconds.")
    lines.append("- **C**: per-call interval around one `price(inst, settle, y)` "
                 "or `solve_yield(inst, settle, target_price)` call (default "
                 "y0=0.0) on the seeded corpus sample; results discarded inside "
                 "the timed loop; `aggregate_wall_us_per_call` = whole-pass wall "
                 "divided by the number of calls.")
    lines.append("- **D**: `us_per_bond_*` = the corresponding B phase median "
                 "seconds / batch_size * 1e6.")
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run(
    out_dir: Optional[Path] = None,
    reps: int = REPS,
    kernel_sizes: Sequence[int] = KERNEL_SIZES,
    e2e_sizes: Sequence[int] = E2E_SIZES,
    scalar_calls: int = SCALAR_CALLS,
    write: bool = True,
) -> Dict[str, Any]:
    """Run all benchmark sections; optionally write out/bench.json + out/bench.md.

    `reps`, the size tuples and `scalar_calls` are parameters so the smoke
    test can run tiny sizes with 2 repetitions (PHASE 6 decision).
    """
    if bullet_dirty is None:
        raise RuntimeError(
            "bench requires numpy + numba (see requirements.txt); "
            "the scalar fallback is not what this script benchmarks"
        )

    results: Dict[str, Any] = {
        "environment": environment(),
        "protocol": {
            "timer": "time.perf_counter_ns",
            "warmup": "one excluded warm-up call per measured section",
            "block_reps": reps,
            "large_batch_reps": REPS_LARGE,
            "kernel_sizes": list(kernel_sizes),
            "e2e_sizes": list(e2e_sizes),
            "scalar_calls": scalar_calls,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "synthetic_seed": SYNTH_SEED,
            "corpus_seed": DEFAULT_SEED,
        },
        "A_kernel_throughput": bench_kernel(kernel_sizes, reps),
        "B_end_to_end": bench_e2e(e2e_sizes, reps),
        "C_scalar_latency_us": bench_scalar(scalar_calls),
    }
    results["D_scaling_per_bond"] = scaling_rows(results["B_end_to_end"])

    if write:
        target = Path(out_dir) if out_dir is not None else REPO_ROOT / "out"
        target.mkdir(parents=True, exist_ok=True)
        (target / "bench.json").write_text(json.dumps(results, indent=2) + "\n")
        (target / "bench.md").write_text(render_md(results))
    return results


def main(argv: Optional[List[str]] = None) -> int:
    results = run()
    out = REPO_ROOT / "out"
    print(f"bench: wrote {out / 'bench.json'} and {out / 'bench.md'}")
    for r in results["A_kernel_throughput"]:
        print(f"  A kernel n={r['batch_size']:>9,}: "
              f"median {r['seconds']['median']:.6f}s  "
              f"{r['bonds_per_second']:,.0f} bonds/s")
    for r in results["B_end_to_end"]:
        print(f"  B e2e   n={r['n']:>9,}: total median {r['total_s']['median']:.6f}s  "
              f"generate {r['generate_s']['median']:.6f}s  "
              f"construct {r['construct_s']['median']:.6f}s  "
              f"price {r['price_s']['median']:.6f}s")
    c = results["C_scalar_latency_us"]
    print(f"  C scalar price: median {c['price_from_yield_us']['median']:.3f}us   "
          f"solve_yield: median {c['yield_from_price_us']['median']:.3f}us")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())