# High-Precision Bond Pricing Engine

Deterministic, high-throughput bond pricing engine for the Yubi Engineering
Campus Challenge (Problem 1): term-sheet conventions, day-count fractions,
cash-flow schedules, pricing, and price elasticity.

**Status: engine complete.** Day counts, calendars, schedules, pricing, risk,
yield solver, batch fast path, static HTML report, CLI, and the seeded corpus
are implemented (tests first, one module per step). `make run` is end-to-end:
generate → price → self-checks → report.

## Layout

    projject/
    ├── README.md            this file
    ├── SUBMISSION.md        submission narrative (<= 800 words)
    ├── Dockerfile           FROM python:3.10.22-slim (exact patch of venv)
    ├── Makefile             venv / deps / run / test / clean
    ├── requirements.txt     every dependency pinned with ==
    ├── AI_AUDIT_LOG.md      bugs, wrong assumptions, environment findings
    ├── src/yubi_bond/       engine — never imports QuantLib
    └── tests/               pytest + hypothesis (fixed seed); QuantLib is a TEST-ONLY oracle

## One command

- Host: `make run` — creates the CPython 3.10 venv (uses `python3.10` if present,
  else `uv`), installs pinned deps, then runs the PHASE 6a pipeline in order:
  generate a seeded corpus (`src/yubi_bond/corpus.py`: 10,000 bonds, seed
  12345), price the whole batch (NumPy fast path when installed, scalar
  reference otherwise), run five self-checks (dirty == clean + accrued;
  accrued within [0, coupon]; price decreases at +1 bp; yield round trip on a
  seeded 1,000-bond sample; identical runs give the same output hash), write
  `out/report.html` and `out/timing.json`, print a summary. Any self-check
  failure prints the first 5 failing bond IDs and exits 1. Total runtime stays
  under 60 seconds.
- Docker: `docker build -t bond-engine . && docker run bond-engine`.
  Base image `python:3.10.22-slim` matches the venv's exact CPython patch (3.10.22).

### Small CLI examples

`sample_bond.json` and `sample_batch.json` are small hand-checkable examples
for the CLI (not part of `make run`):

    make venv deps
    PYTHONPATH=src .venv/bin/python -m yubi_bond.cli price sample_bond.json
    PYTHONPATH=src .venv/bin/python -m yubi_bond.cli batch sample_batch.json

## Precision boundary

- **float64 vectorized hot path (NumPy/Numba)** for throughput: year fractions,
  discounting, DV01/convexity aggregation, batch pricing.
- **`decimal.Decimal` for legal rounding**: accrued interest and settlement
  amounts are rounded to 0.01 with `ROUND_HALF_EVEN`. This is the only place
  Decimal is used; it is not used on the hot path.
- **Determinism:** identical inputs give bit-identical outputs. No unseeded
  randomness anywhere in `src/`. Tests use hypothesis with a fixed seed.

## Testing

`make test` runs pytest + hypothesis (fixed seed). QuantLib-Python 1.44 is a
**test-only oracle**: it is imported only from `tests/`, never from `src/`.

Parity target: >= 10,000 random bonds, reporting max and mean error. Explicit
mapping to the installed QuantLib 1.44 enum names (verified against the
installed API, see AI_AUDIT_LOG.md):

| Engine convention                    | QuantLib equivalent                          |
|--------------------------------------|--------------------------------------------|
| ACT/360                              | `ql.Actual360`                             |
| ACT/365F                             | `ql.Actual365Fixed`                        |
| 30/360 (US Bond Basis)               | `ql.Thirty360(ql.Thirty360.BondBasis)`     |
| 30E/360 (Eurobond)                   | `ql.Thirty360(ql.Thirty360.EurobondBasis)` |
| 30E/360 ISDA (termination date)      | **none** -> hand-computed reference        |
| ACT/ACT ISDA                         | `ql.ActualActual(ql.ActualActual.ISDA)`    |
| ACT/ACT ICMA (reference period)      | **none** -> hand-computed reference        |

Notes: QuantLib's ACT/ACT ISDA matches the spec's calendar-year split exactly
(verified: 2020-12-31 -> 2021-01-31 = 1/366 + 30/365 = 0.08492402125907628 on
both sides). QuantLib's ACT/ACT (ISMA), its "ICMA", diverges from the spec's
reference-period ICMA (0.08333333 vs 0.08492402 on the same pair), and its
30E/360 ISDA takes no termination date — both are therefore tested against
hand-computed references, as the final definitions prescribe.

## Conventions (final definitions)

**Day counts** (dates Y1-M1-D1 -> Y2-M2-D2; days = actual calendar days):
ACT/360 = days/360; ACT/365F = days/365. 30/360 family: yf = (360*(Y2-Y1) +
30*(M2-M1) + (D2-D1))/360 with adjustments — Bond Basis (US): D1=31 -> 30;
D2=31 and adjusted D1>=30 -> D2=30. 30E/360: D1=31 -> 30; D2=31 -> 30. 30E/360
ISDA: D1 = 31 or last day of Feb -> 30; D2 = 31, or last day of Feb AND D2 not
the termination date -> 30; termination date is an extra input. ACT/ACT ISDA:
split by calendar year, sum of days-in-year / (365 or 366). ACT/ACT ICMA:
days / (f * R), R = actual days in the reference coupon period; f and the
reference (start, end) are inputs.

**Schedules.** Inputs: issue date, maturity, frequency f in {1,2,4,12}, stub
type, EOM flag, optional first_coupon_date. step = 12/f months. Grid anchor:
with first_coupon_date, C_k = anchor + k*step (k >= 0, while <= maturity);
else C_k = maturity - k*step. Always compute C_k from the anchor (never from
C_(k-1)). EOM: if the anchor is a month-end, every C_k is a month-end.
Backward grid / front stub: short front = first grid date strictly after issue;
long front = skip that date, use the next. Forward grid / back stub: short
back = last grid date <= maturity plus short final period; long back = drop
that date so the final period exceeds one step. Accrual dates are unadjusted;
payment dates use the business-day convention (Following, Modified Following,
Preceding, Unadjusted). Per period: accrual start/end, payment date, year
fraction, coupon amount, principal, remaining notional.

**Pricing (street).** w = D(settle, next) / D(prev, next) in the bond's day
count. Dirty = sum_i CF_i / (1 + y/f)^(w + i - 1) over the n remaining cash
flows. Clean = Dirty - Accrued. Valid domain: 1 + y/f > 0. Accrued = coupon *
D(prev, settle) / D(prev, next); zero on a coupon date; if settle == next
coupon date, roll to the next period first. Ex-coupon period: default 0 days;
if > 0 and settle falls inside, the next coupon is excluded from cash flows
and accrued is negative: -(coupon * D(settle, next) / D(prev, next)). The
invariant accrued in [0, coupon] applies only when the ex-period is 0.

**Risk** (n_i = w + i - 1, PV_i = CF_i / (1+y/f)^n_i, b = 1 + y/f):
Macaulay = (1/(f*P)) * sum(n_i * PV_i) with P = dirty; Modified = Macaulay / b;
dP/dy = -Modified * P; Convexity = (1/(P * b^2 * f^2)) * sum(PV_i * n_i * (n_i+1));
DV01 = Modified * P * 0.0001; Effective duration = (P_down - P_up) / (2 * P0 * dy)
with dy = 1 bp; price elasticity to yield eps = -Modified * y.

**Yield solver.** Newton: y_next = y - (P(y) - target) / P'(y), P'(y) =
-Modified * P. Fallback: bracketed Brent on [-f + eps, upper], upper found by
doubling. Tolerance 1e-12, fixed max iterations. On failure: an explicit
failure result, never a silent wrong value.

## Invariants (each has an automated test)

1. round-trip price(yield(price));
2. par bond at face when coupon = yield;
3. price strictly decreases as yield rises;
4. convexity >= 0 for bullets;
5. zero-coupon price = face * discount factor;
6. sum of discounted flows = dirty;
7. accrued in [0, coupon];
8. pull-to-par at maturity;
9. schedule dates strictly increasing; adjusted dates are business days;
10. principal sums to face;
11. deterministic output hash;
12. fast path == scalar reference;
13. QuantLib parity on >= 10,000 random bonds (max and mean error reported).

## Extending the engine

Day counts, calendars, yield conventions, and instrument types register
through a plugin registry (API finalized in the day-count module step).
Adding a day count in under 20 lines:

```python
from yubi_bond.daycount import DayCount, register, actual_days

@register
class Act364(DayCount):
    name = "ACT/364"

    def year_fraction(self, d1, d2, **ctx):
        return actual_days(d1, d2) / 364.0
```

That is the whole contract: a class with a `name` and a `year_fraction(d1, d2,
**ctx)` method; the registry exposes it by name, and nothing else changes.

## Determinism & reproducibility

- `requirements.txt` pins every package with `==` (verified install).
- Dockerfile base image matches the venv's exact CPython patch (3.10.22).
- No unseeded randomness; hypothesis tests use a fixed seed.
- Same inputs -> bit-identical outputs (enforced by the output-hash invariant).
