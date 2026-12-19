"""PHASE 4 tests: Numba fast path for bullet and zero-coupon bonds.

Pins CONVENTIONS §6 invariant 11 (fast path == scalar reference,
bit-identical) at corpus scale with EXACT equality — PHASE 4 decision:
no tolerance; on any mismatch the test reports the count, the maximum
relative difference and the worst bond, and stops for an owner decision
on the CONVENTIONS wording.

Also covers (PHASE 4 decisions):
- array-level behavior on 1,000,000 synthetic bonds built directly as
  NumPy arrays from a seeded numpy Generator (no Instrument objects):
  no NaN/inf for valid inputs, determinism across two runs (same SHA-256
  of the output bytes); elapsed seconds printed as information only.
- exact equality against a pure-Python loop copy of the scalar formula on
  a seeded 10,000-bond subsample.
- thread determinism: several threads calling the kernel give identical
  output hashes.
- amortizing bonds still routed through the scalar path (Phase 2b).
- the pre-Phase-4 NumPy path preserved as a test-only reference function.

No hand arithmetic: every expected value comes from running the repo's own
modules (price/settle_flows/batch_price) or seeded generators.
"""
from __future__ import annotations

import hashlib
import threading
import time
from datetime import date
from typing import List, Optional, Tuple

import numpy as np
import pytest

from yubi_bond.batch import batch_price, numpy_reference_dirty
from yubi_bond.corpus import generate
from yubi_bond.fast_kernels import bullet_dirty
from yubi_bond.model import Instrument
from yubi_bond.pricing import price, settle_flows

PHASE4_SEED = 20261219   # corpus seed (probed in step 1 before implementing)
SYNTH_SEED = 20261220    # seeded numpy Generator for the synthetic arrays
N_CORPUS = 100_000
N_SYNTH = 1_000_000
N_SUBSAMPLE = 10_000


def _instrument_of(bond: dict, coupon_rate: Optional[float] = None) -> Instrument:
    return Instrument(
        face=float(bond["face"]),
        coupon_rate=float(bond["coupon_rate"]) if coupon_rate is None else coupon_rate,
        issue_date=date.fromisoformat(bond["issue_date"]),
        maturity_date=date.fromisoformat(bond["maturity_date"]),
        frequency=int(bond["frequency"]),
        day_count=bond["day_count"],
    )


def _corpus_batch(n: int = N_CORPUS, seed: int = PHASE4_SEED):
    """Seeded corpus of bullet and zero-coupon bonds.

    Zero-coupon bonds are even-index corpus bullets with coupon_rate forced
    to 0.0: the corpus draws coupon_rate from a continuous uniform on
    [0, 0.12] and never produces exactly 0.0, so the zero-coupon flag is a
    documented test-side derivation; every other field stays corpus-seeded.
    """
    bonds = generate(n, seed=seed)
    insts = [_instrument_of(b, 0.0 if i % 2 == 0 else None) for i, b in enumerate(bonds)]
    settles = [date.fromisoformat(b["settlement_date"]) for b in bonds]
    yields = [float(b["yield"]) for b in bonds]
    return bonds, insts, settles, yields


def test_batch_bullet_matches_scalar_exactly_on_fixture():
    """Smoke: one bullet bond, kernel via batch_price == scalar price()."""
    inst = Instrument(
        face=1000.0, coupon_rate=0.06,
        issue_date=date(2024, 1, 15), maturity_date=date(2027, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2026, 7, 10)
    y = 0.05
    fast = batch_price([inst], [settle], [y], 0)[0]
    scalar = price(inst, settle, y, 0)
    assert fast.dirty == scalar.dirty
    assert fast.clean == scalar.clean
    assert fast.accrued == scalar.accrued
    # kernel called directly on the derived arrays
    fl = settle_flows(inst, settle, 0)
    out = bullet_dirty(
        np.array([fl.w]),
        np.array([fl.coupon]),
        np.array([inst.face]),
        np.array([inst.frequency], dtype=np.int64),
        np.array([y]),
        np.array([len(fl.flows)], dtype=np.int64),
    )
    assert out[0] == scalar.dirty


def test_fast_matches_scalar_exactly_on_100k_corpus():
    """PHASE 4 exactness decision: fast == scalar with EXACT equality on the
    100,000-bond seeded corpus (50,000 bullets + 50,000 zero-coupons).

    On any mismatch: report the count, the maximum relative difference and
    the worst bond, and stop — no tolerance is added.
    """
    bonds, insts, settles, yields = _corpus_batch()
    n_zeros = sum(1 for i in insts if i.coupon_rate == 0.0)
    assert n_zeros == N_CORPUS // 2  # fixture sanity: half zeros, half bullets

    fast = batch_price(insts, settles, yields, 0)
    scalar = [price(i, s, y, 0) for i, s, y in zip(insts, settles, yields)]

    mismatches = []
    for bond, f, s in zip(bonds, fast, scalar):
        if f.dirty != s.dirty or f.clean != s.clean or f.accrued != s.accrued:
            rel = abs(f.dirty - s.dirty) / abs(s.dirty)
            mismatches.append((rel, bond["id"], f.dirty, s.dirty))
    if mismatches:
        mismatches.sort(key=lambda t: t[0], reverse=True)
        worst = ", ".join(f"{bid} rel={rel:.6e}" for rel, bid, _f, _s in mismatches[:3])
        pytest.fail(
            f"fast != scalar (exact equality) on {len(mismatches)} of {N_CORPUS} "
            f"bonds; maximum relative difference {mismatches[0][0]:.6e}; worst: "
            f"{worst}. PHASE 4 decision: no tolerance — stop for owner decision "
            "on the CONVENTIONS wording."
        )
    assert not mismatches


_SYNTH_CACHE: Optional[Tuple] = None


def _synthetic_bonds(seed: int = SYNTH_SEED, n: int = N_SYNTH):
    """Build n synthetic bonds directly as NumPy arrays from a seeded numpy
    Generator — no Instrument objects (PHASE 4 array-level test).

    Valid inputs: w in [0, 1); coupon amounts >= 0; faces 100/1000;
    frequencies {1, 2, 4, 12}; yields in [-0.01, 0.15] so b = 1 + y/f > 0
    for every frequency; remaining periods 1..360 (<= 30 years at f=12).
    """
    global _SYNTH_CACHE
    if _SYNTH_CACHE is None:
        rng = np.random.default_rng(seed)
        w = rng.uniform(0.0, 1.0, n)
        coupons = rng.uniform(0.0, 120.0, n)
        faces = rng.choice(np.array([100.0, 1000.0]), size=n)
        freqs = rng.choice(np.array([1, 2, 4, 12]), size=n)
        yields = rng.uniform(-0.01, 0.15, n)
        ns = rng.integers(1, 361, size=n)
        _SYNTH_CACHE = (
            np.ascontiguousarray(w, dtype=np.float64),
            np.ascontiguousarray(coupons, dtype=np.float64),
            np.ascontiguousarray(faces, dtype=np.float64),
            np.ascontiguousarray(freqs, dtype=np.int64),
            np.ascontiguousarray(yields, dtype=np.float64),
            np.ascontiguousarray(ns, dtype=np.int64),
        )
    return _SYNTH_CACHE


def test_kernel_1m_finite_and_deterministic():
    """1,000,000 synthetic bonds: no NaN/inf for valid inputs; two runs give
    the same SHA-256 of the output bytes. Elapsed seconds printed as
    information only — no assertion on time (PHASE 4 decision)."""
    arrays = _synthetic_bonds()
    t0 = time.perf_counter()
    out1 = bullet_dirty(*arrays)
    elapsed = time.perf_counter() - t0
    out2 = bullet_dirty(*arrays)

    assert out1.shape == (N_SYNTH,)
    assert out1.dtype == np.float64
    assert np.isfinite(out1).all(), "kernel produced NaN/inf for valid inputs"
    h1 = hashlib.sha256(out1.tobytes()).hexdigest()
    h2 = hashlib.sha256(out2.tobytes()).hexdigest()
    assert h1 == h2, f"non-deterministic output across runs: {h1} != {h2}"
    print(
        f"[info] 1,000,000-bond kernel run: {elapsed:.3f}s "
        "(first call may include JIT compilation)"
    )


def _scalar_dirty_pure_python(w: float, c: float, f: float, freq: int, y: float, n: int) -> float:
    """Pure-Python loop copy of the scalar formula (PHASE 4 array-level test).

    Mirrors pricing.py exactly: b = 1.0 + y / freq; builtin-sum-style start
    at 0; per j = 1..n left to right, amount = coupon (+ face on the last
    period, bullet principal zero elsewhere), term = amount * b ** (-(w + j - 1)).
    """
    b = 1.0 + y / freq
    total = 0
    for j in range(1, n + 1):
        amount = c + f if j == n else c + 0.0
        total += amount * b ** (-(w + (j - 1)))
    return total


def test_kernel_matches_pure_python_formula_exactly_on_10k_subsample():
    """Seeded 10,000-bond subsample of the synthetic arrays: kernel output ==
    pure-Python loop copy of the scalar formula, EXACT equality."""
    w, coupons, faces, freqs, yields, ns = _synthetic_bonds()
    sliced = tuple(a[:N_SUBSAMPLE] for a in (w, coupons, faces, freqs, yields, ns))
    out = bullet_dirty(*sliced)
    for i in range(N_SUBSAMPLE):
        expected = _scalar_dirty_pure_python(
            float(w[i]), float(coupons[i]), float(faces[i]),
            int(freqs[i]), float(yields[i]), int(ns[i]),
        )
        if out[i] != expected:
            pytest.fail(
                f"bond {i}: kernel {out[i]!r} != pure-python scalar formula "
                f"{expected!r}; inputs w={w[i]!r} coupon={coupons[i]!r} "
                f"face={faces[i]!r} freq={int(freqs[i])} yield={yields[i]!r} "
                f"n={int(ns[i])}"
            )


def test_kernel_thread_determinism():
    """PHASE 4 decision: several threads calling the kernel give identical
    output hashes (parallel=False fixes the summation order per call)."""
    arrays = _synthetic_bonds()
    sliced = tuple(a[:200_000] for a in arrays)
    reference = hashlib.sha256(bullet_dirty(*sliced).tobytes()).hexdigest()

    hashes: List[str] = []
    lock = threading.Lock()
    barrier = threading.Barrier(4)

    def work() -> None:
        barrier.wait()
        out = bullet_dirty(*sliced)
        h = hashlib.sha256(out.tobytes()).hexdigest()
        with lock:
            hashes.append(h)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(hashes) == 4
    assert all(h == reference for h in hashes), f"thread outputs diverge: {hashes}"


def test_amortizing_bonds_still_route_through_scalar_path():
    """Phase 2b decision pinned here: amortizing bonds are priced by the
    scalar reference path, so batch == scalar is exact for them too."""
    inst = Instrument(
        face=1000.0, coupon_rate=0.06,
        issue_date=date(2024, 1, 15), maturity_date=date(2027, 1, 15),
        frequency=2, day_count="30/360", amortization="equal",
    )
    settle = date(2026, 7, 10)
    y = 0.05
    fast = batch_price([inst], [settle], [y], 0)[0]
    scalar = price(inst, settle, y, 0)
    assert fast.dirty == scalar.dirty
    assert fast.clean == scalar.clean
    assert fast.accrued == scalar.accrued


def test_numpy_reference_dirty_preserves_old_vectorized_path():
    """PHASE 4 decision: the pre-Phase-4 NumPy path is kept as a reference
    function used only in tests; it must compute exactly the old expression
    (np.power + pairwise np.sum). Known property (audit log): on long-flow
    draws it can differ from the scalar path in the last bits — so no exact
    equality against scalar is asserted here; the kernel is the fast path
    that is bit-exact."""
    inst = Instrument(
        face=1000.0, coupon_rate=0.06,
        issue_date=date(2024, 1, 15), maturity_date=date(2027, 1, 15),
        frequency=2, day_count="30/360",
    )
    settle = date(2026, 7, 10)
    y = 0.05
    fl = settle_flows(inst, settle, 0)
    b = 1.0 + y / inst.frequency
    amounts = np.array([amt for _d, amt, _n in fl.flows])
    exponents = np.array([n for _d, _a, n in fl.flows])
    expected = float(np.sum(amounts * np.power(b, -exponents)))
    assert numpy_reference_dirty(fl.flows, b) == expected