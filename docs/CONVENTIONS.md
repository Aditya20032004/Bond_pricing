# CONVENTIONS.md: Final Definitions (single source of truth)

Place at `docs/CONVENTIONS.md`. Every definition here is FINAL.
Do not re-derive any of it from memory. If a test disagrees with this file,
report the exact failing inputs and stop for a decision.

## 0. Working rules for the coding agent

1. Never compute dates, day counts or date differences by hand. Run Python and use
   its output, e.g. `(d2 - d1).days`.
2. Do not re-verify a convention in your head. Write the test, run it, and let the
   test (or QuantLib) decide.
3. Tolerances:
   - fast path vs scalar reference: bit-identical
   - QuantLib parity: absolute error <= 1e-12
   Do not discuss C++ float behaviour, FMA, or bit-equality with QuantLib.
4. If QuantLib differs from this file only on a boundary or tie-breaking convention,
   adopt QuantLib's behaviour, log it in `AI_AUDIT_LOG.md`, and move on. Stop only if
   the difference changes the meaning of the convention.
5. Layout: `src/yubi_bond/` package (do not flatten). Calendar module is
   `calendars.py` (never `calendar.py`, which would shadow the stdlib).
6. QuantLib is a TEST-ONLY oracle. It is never imported by `src/`.
7. Tests first, then code. One module per step, each under ~300 lines.
   Never claim a test passed without showing the real pytest output.

## 1. Day counts

Notation: period from (Y1, M1, D1) to (Y2, M2, D2). `days` = actual calendar days
from date subtraction.

| Name | Definition |
|---|---|
| ACT/360 | `days / 360` |
| ACT/365F | `days / 365` |
| 30/360 Bond Basis (US) | 30/360 formula below, after: if D1 = 31 then D1 = 30; if D2 = 31 AND the adjusted D1 >= 30 then D2 = 30 |
| 30E/360 (Eurobond) | 30/360 formula below, after: if D1 = 31 then D1 = 30; if D2 = 31 then D2 = 30 (unconditional) |
| 30E/360 ISDA | 30/360 formula below, after: if D1 is 31 or the last day of February then D1 = 30; if D2 is 31, or the last day of February AND D2 is not the termination date, then D2 = 30. Requires the termination date as an input. |
| ACT/ACT ISDA | see 1.1 |
| ACT/ACT ICMA | `yf = days / (f * R)`, R = actual days in the reference coupon period. Inputs: frequency f and the reference period (start, end). A full period therefore gives `1/f`. |

30/360 formula (after the adjustments above):

```text
yf = (360*(Y2 - Y1) + 30*(M2 - M1) + (D2 - D1)) / 360
```

### 1.1 ACT/ACT ISDA (QuantLib formula, adopted as final)

```text
D(y) = 366 if y is a leap year else 365

same-year (Y1 == Y2):  yf = days(d1, d2) / D(Y1)
otherwise:
  yf = (Y2 - Y1 - 1)
     + days(d1, Jan 1 of Y1+1) / D(Y1)
     + days(Jan 1 of Y2, d2)   / D(Y2)
```

- The boundary day (Jan 1 of the following year) belongs to the EARLIER year's chunk.
- `yf(d, d) = 0.0`. If `d1 > d2`, `yf(d1, d2) = -yf(d2, d1)`.
- Check value: 2015-01-15 to 2016-01-15 = 351/365 + 14/366 = 0.999895201736657.
- Same-year identity (use it to sanity check, never to hand-count):
  `days(d1, Jan1(y+1)) + days(Jan1(y), d2) = D(y) + days(d1, d2)`.

### 1.2 QuantLib parity mapping

- Parity grid (in repo: `tests/test_daycount_parity.py`, `pytest.importorskip("QuantLib")`,
  fixed seed, 2015 to 2030, abs tolerance 1e-12): ACT/360, ACT/365F, 30/360 Bond Basis,
  30E/360, ACT/ACT ISDA.
- No direct QuantLib equivalent (test against hand-written reference formulas
  implemented in pure Python, with values produced by running the code):
  30E/360 ISDA with a termination date, and ACT/ACT ICMA with a reference period.
- Required 30E/360 ISDA test cases: period ends on a termination date of Feb 28
  (non-leap year) and Feb 29 (leap year); a D2 that is the last day of February but
  is NOT the termination date.
- Required ICMA test cases: one full period (yf = 1/f) and one partial period.

## 2. Schedule generation

Inputs: issue date, maturity, frequency f in {1, 2, 4, 12}, stub type, EOM flag,
optional `first_coupon_date`. `step = 12 / f` months.

- Grid anchor: if `first_coupon_date` is given, `C_k = first_coupon_date + k*step`
  (k >= 0, while <= maturity). Otherwise `C_k = maturity - k*step` (k >= 0).
- Always compute `C_k` from the anchor, never from `C_(k-1)` (avoids day drift).
- EOM: if enabled and the anchor is a month-end, every `C_k` is a month-end.
- Backward grid, front stub: the first period starts at the issue date.
  - Short front (default): first coupon = first grid date strictly after issue.
  - Long front: if issue is not on the grid, skip that first grid date and use the next.
- Forward grid, back stub: the last period ends at maturity.
  - Short back: last grid date <= maturity, then a short final period to maturity.
  - Long back: drop that last grid date, so the final period is longer than one step.
- Accrual dates are unadjusted. Payment dates use the business-day convention
  (Following, Modified Following, Preceding, Unadjusted).
- Output per period: accrual start, accrual end, payment date, year fraction,
  coupon amount, principal, remaining notional.

## 3. Pricing (street convention)

Notation: `f` frequency, `y` yield, `b = 1 + y/f`, `D(.,.)` the bond's day count,
`CF_i` the i-th remaining cash flow (i = 1..n), `n_i = w + i - 1`.

```text
w     = D(settle, next_coupon) / D(prev_coupon, next_coupon)
PV_i  = CF_i / b^n_i
Dirty = sum_i PV_i
Clean = Dirty - Accrued
Valid yield domain: b > 0
```

- Accrued = `coupon_amount * D(prev, settle) / D(prev, next)`. Zero on a coupon date.
  If settle == next coupon date, roll to the next period first.
- Ex-coupon period: default 0 days. If > 0 and settle falls inside it, the next coupon
  is excluded from the cash flows and accrued is negative:
  `-(coupon_amount * D(settle, next) / D(prev, next))`.
  The invariant "accrued in [0, coupon]" applies only when the ex-period is 0.
- Precision boundary: `Decimal`, `ROUND_HALF_EVEN`, quantized to 0.01 for accrued and
  settlement amounts; float64 vectorized for the throughput path.

## 4. Risk

```text
Macaulay (years) = (1 / (f * P)) * sum(n_i * PV_i)          P = Dirty
Modified         = Macaulay / b
dP/dy            = -Modified * P
Convexity        = sum(PV_i * n_i * (n_i + 1)) / (P * b^2 * f^2)
DV01             = Modified * P * 0.0001
Effective dur.   = (P_down - P_up) / (2 * P0 * dy),   dy = 1 bp
Elasticity to yield: eps = (dP/P) / (dy/y) = -Modified * y
```

Optional stretch, isolated behind its own interface: demand-side log-log elasticity
from quote-vs-quantity data, with a confidence interval.

## 5. Yield solver

- Newton: `y_next = y - (P(y) - target) / P'(y)`, with `P'(y) = -Modified * P`.
- Fallback: bracketed Brent on `[-f + eps, upper]`, `upper` found by doubling.
- Tolerance 1e-12, fixed maximum iterations.
- On failure, return an explicit failure result. Never return a silent wrong value.

## 6. Invariants (each needs an automated test)

1. Round trip: `price(yield(price)) == price`.
2. Par bond: price equals face when coupon = yield (on coupon dates).
3. Price strictly decreases as yield rises.
4. Convexity >= 0 for option-free bullets.
5. Zero-coupon price = face * discount factor.
6. Sum of discounted flows = dirty price.
7. Accrued in [0, coupon] (when the ex-coupon period is 0).
8. Pull-to-par at maturity.
9. Schedule dates strictly increasing; adjusted dates are business days; last date =
   adjusted maturity; principal sums to face.
10. Deterministic output hash across repeated and concurrent runs.
11. Fast path == scalar reference (bit-identical).
12. QuantLib parity on at least 10,000 random bonds (report max and mean error).

## 7. Edge cases to cover

Leap-day maturity; Feb 28/29/30/31 under each 30/360 variant; settlement on a
holiday, weekend, coupon date, or ex-date; negative yields; yield near zero; yields
above 100%; 100-year maturity; 1-day stub; maturity before settlement; zero or
negative coupon; NaN/inf inputs; duplicated or non-monotone curve nodes; 1e6-bond
batch; concurrent calls.

## 8. Scope

MVP: fixed-rate bullet, zero-coupon, amortizing.
Stretch (only after the MVP passes all invariants): floating-rate, callable,
key-rate durations, demand-side elasticity.
Day counts, calendars, yield conventions and instrument types register through a
plugin registry.
