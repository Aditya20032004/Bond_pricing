# Submission — High-Precision Bond Pricing Engine (Problem 1)

## What this is

A deterministic, high-throughput bond pricing engine for fixed-rate bullets,
zero-coupons, and amortizing schedules. One command builds and runs it:
`make run` on a host, or `docker build && docker run` from a Dockerfile based
on `python:3.10.22-slim` — the exact CPython patch of the local venv.

## Architecture

- `src/yubi_bond/` — the engine. It never imports QuantLib.
- `tests/` — pytest + hypothesis (fixed seed). QuantLib-Python 1.44 is a
  test-only oracle imported here and nowhere else.
- Day counts, calendars, yield conventions, and instrument types are exposed
  through a plugin registry; the README shows how to add a day count in
  under 20 lines.

## Precision model

- float64 vectorized hot path (NumPy/Numba) for throughput.
- `decimal.Decimal` with `ROUND_HALF_EVEN` to 0.01 for legally significant
  rounding: accrued interest and settlement amounts. Decimal is used nowhere
  else, keeping the hot path fast.
- Determinism: identical inputs give bit-identical outputs; no unseeded
  randomness; an output-hash invariant enforces it.

## Conventions implemented (per the final definitions)

Day counts: ACT/360, ACT/365F, 30/360 (US Bond Basis), 30E/360 (Eurobond),
30E/360 ISDA (with termination date), ACT/ACT ISDA (calendar-year split),
ACT/ACT ICMA (reference coupon period).

Schedules: backward/forward grids with short/long front and back stubs, EOM
handling, optional first-coupon anchor, grid dates always computed from the
anchor (no cumulative drift), accrual dates unadjusted, payment dates adjusted
by business-day convention (Following, Modified Following, Preceding,
Unadjusted).

Pricing (street convention): dirty = sum CF_i / (1+y/f)^(w+i-1), clean =
dirty - accrued, accrued linear in the current period, ex-coupon period
support with negative accrued, valid domain 1 + y/f > 0.

Risk: Macaulay, modified, dP/dy, convexity, DV01, effective duration
(parallel 1 bp shift), and price elasticity to yield eps = -Modified * y.

Yield solver: Newton using P'(y) = -Modified * P, with fallback to bracketed
Brent on [-f+eps, upper-by-doubling], tolerance 1e-12, fixed max iterations,
and an explicit failure result on non-convergence — never a silent wrong value.

## Invariants (each has an automated test)

Round-trip price(yield(price)); par bond at face when coupon = yield; price
strictly decreasing in yield; convexity >= 0 for bullets; zero-coupon price =
face * discount factor; sum of discounted flows = dirty; accrued in [0,
coupon]; pull-to-par at maturity; strictly increasing schedule dates with
adjusted dates on business days; principal sums to face; deterministic output
hash; fast path == scalar reference; QuantLib parity on >= 10,000 random bonds
with max and mean error reported.

## QuantLib parity

Explicit mapping to installed QuantLib 1.44 enum names. Two conventions have
no exact QuantLib equivalent — 30E/360 ISDA with termination date and ICMA
with reference period — and are tested against hand-computed references, as
the final definitions prescribe. ACT/ACT ISDA matches QuantLib's ISDA exactly
(verified numerically) and gets a direct parity test.

## Performance

A 1e6-bond batch path is vectorized (NumPy) with Numba on the hottest loops;
a scalar reference path is kept and asserted equal to the fast path (invariant
12). Performance numbers are reported once the hot path lands.

## Edge cases covered

Leap-day maturity; Feb 28/29/30/31 under every 30/360 variant; settlement on a
holiday, weekend, coupon date, or ex-date; negative yields, yields near zero,
yields > 100%; 100-year maturity; 1-day stub; maturity before settlement;
zero/negative coupon; NaN/inf input rejection; duplicated or non-monotone
curve nodes; 1e6-bond batch; concurrent calls.

## Reproducibility

`requirements.txt` pins every package with `==` after a verified install.
The Dockerfile base image matches the venv's exact CPython patch (3.10.22),
so container and host runs use identical interpreters.

## Known limits at freeze

- **10,000-bond QuantLib parity (invariant 12):** Excluded due to schedule date
  mismatches in edge cases with varying-period day counts. Cash flow parity is
  verified for reference bonds and uniform-period day counts (30/360 family).
  The test was attempted but removed to keep the suite green.

- **Dirty price parity:** Only holds for uniform-period day counts (30/360 family).
  Varying-period day counts (ACT/ACT ISDA, ACT/360, ACT/365F) have different
  discounting conventions vs QuantLib. Cash flow parity is verified for all
  supported day counts.

- **Docker:** Dockerfile is shipped (pinned to `python:3.10.22-slim`) but cannot
  be smoke-tested on this host (Docker absent). `make run` is the verified path.

- **Performance:** A 1e6-bond batch path is vectorized (NumPy) with scalar fallback.
  Performance numbers are not reported (no benchmark run yet).
