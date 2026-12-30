# Submission — Bond Pricing Engine (Problem 1)

## 1. What this is

A deterministic Python engine for fixed-income bond pricing implementing docs/CONVENTIONS.md: bullet and amortizing bonds, yield solving, risk measures, zero-curve Z-/G-spreads, market-data ingestion, a FastAPI web app, benchmarks. Pure Python with NumPy/Numba; src/ never imports QuantLib. `make run` generates a 10,000-bond corpus (seed 12345), prices it with five self-checks, and writes out/report.html + out/timing.json within the 60-second budget. The Dockerfile packages the same pipeline (CMD `python -m yubi_bond.run`); Docker absent on the dev machine; contents tested by simulation only.

## 2. Architecture

src/yubi_bond/: model, day counts (7), calendars, schedules, pricing (bullet/zero-coupon/amortizing), solver, risk, yields (6 conventions), curves + Z/G-spreads, market-data ingestion, Numba batch fast path, CLI, run pipeline, HTML report. src/yubi_web/: FastAPI + static frontend (no build step). tests/: pytest + hypothesis (fixed seed); tests/web for the API. Four registries — day counts, calendars, yield conventions, instrument types — each register/unregister/get/list; built-ins cannot be unregistered.

## 3. Precision model

Hot path is float64; the Numba kernel mirrors the scalar expression's operation order exactly — fast == scalar bit-identically on the 100,000-bond corpus; amortizing bonds always use the scalar path. Decimal is used for exact rounding (accrued/settlement quantized to 0.01, ROUND_HALF_EVEN) and unit scaling (decimal/percent/bps), not the hot path. Solver fails explicitly (SolverError), never silently wrong. Identical inputs → bit-identical outputs; no unseeded randomness.

## 4. Conventions implemented

Day counts per CONVENTIONS §1.2: ACT/360, ACT/365 Fixed, 30/360 Bond Basis, 30E/360 Eurobond, 30E/360 ISDA (termination-aware), ACT/ACT ISDA (year-boundary split), ACT/ACT ICMA (reference period). Schedules: backward/forward grids, short/long stubs, EOM, grid dates always from the anchor; payment dates business-day adjusted. Pricing (street): dirty = Σ CF/(1+y/f)^(w+i−1), clean = dirty − accrued, ex-coupon support. Risk: Macaulay, modified, convexity, DV01, effective duration, elasticity. Yield conventions: effective_annual default; continuously, annual, semiannual, simple registered.

## 5. Invariants and parity

Twelve invariants (CONVENTIONS §6), each automated. Test-only oracle: quantlib 1.44 (requirements-dev.txt). Cash-flow parity: six day counts with a direct oracle × 10,000 seeded bonds (seed 20261217), tol 1e-12 — observed max 2.274e-13 over 737,315 flows. Dirty/accrued/yield parity: 30/360 + 30E/360 only (3,334 bonds), tol 1e-8 after per-100 normalization; settlements on the 31st use a manual oracle (QuantLib's yield helpers use unadjusted D1=31 while its counter adjusts it). Yield round-trip only — bondYield never called. ACT/ACT ICMA and amortizing validated against independent references. See docs/FINDINGS.md.

## 6. Performance

One machine (Intel i7-13650HX, 20 logical cores, 15.32 GiB RAM; Python 3.10.22, NumPy 2.2.6, Numba 0.68.1). Values: out/bench.json only:

- Kernel-only throughput (pre-built arrays; excludes schedule construction): 564,255–600,132 bonds/s across batch 100 → 1,000,000; 1M-bond pass median 1.7546 s (10 reps).
- End-to-end (generate + schedules + price): n=10,000 median 2.9426 s → 3,398 bonds/s; per-bond totals flat (290.7/298.5/294.3 µs at 100/1,000/10,000), linear; schedule construction ≈95% of end-to-end time; kernel ~6.1–6.4 µs/bond.
- Scalar single-bond latency: price median 150.3 µs, solve_yield 161.2 µs (aggregate wall 278.8/305.2 µs/call); right tail from first-call compilation (solve max ~29.5 ms).

## 7. Limits

- Price parity with QuantLib only for 30/360 and 30E/360; cash-flow parity for the six day counts above.
- ACT/ACT ICMA and amortizing bonds: validated against independent references, not QuantLib.
- Curves and Z-spread: validated against the engine's own pricer only — no external oracle.
- Numba kernel covers bullet and zero-coupon bonds; amortizing uses the scalar path.
- No India calendar (built-ins: weekends-only, test, US, TARGET).
- No floating-rate or callable bonds.
- Docker not built on the dev machine; tested by simulation only (tests/test_dockerfile.py).

## 8. Tools and AI usage

Hermes agent on a local Qwen3.8-27B (IQ3_S GGUF) via llama.cpp drove the implementation; Claude (Anthropic), used by the owner, wrote prompts/specifications and reviewed outputs. Incidents from AI_AUDIT_LOG.md:

1. **ACT/ACT ISDA boundary split.** Parity failed on ~18% of date pairs: the check's reference split spans at calendar-year ends (Dec 31), dropping the Dec 31→Jan 1 day; QuantLib splits at Jan 1 — the engine was correct. Fix: explicit year-boundary formula + sign branch for reversed spans; grid re-run: zero mismatches.
2. **Per-period-rate coupon mistake.** Cash-flow parity failed, max_abs_err ≈ 2.0 over 737,315 flows: QuantLib pays rate·face·yf_i while ours is flat face·rate/f; equal only when every yf_i = 1/f. Fix: rate_i = coupon_rate/(f·yf_i) from our day-count module; re-run passed at max 2.274e-13.
3. **Fast path not bit-identical on a wider corpus.** A 40-bond probe with long flows showed last-bit deltas up to 2.842e-14 against scalar sums (vectorized vs scalar accumulation order); fixture tests still passed because simple fixtures were bit-equal. Fix (PHASE 4): Numba kernel mirroring the scalar expression operation-for-operation; exact on the 100k corpus.
4. **Benchmark units bug.** First run reported scalar medians '0.146 µs' — impossible; price() alone takes ~150 µs. Cause: timed_pass divided ns by 1e6 while labeling µs (an independent probe established ground truth). Fix: /1e3; re-verified: 150.3 / 161.2 µs.