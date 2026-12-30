# Validation

[Back to README](../README.md) | [Documentation index](README.md)

What the test suite proves, where each proof lives, and how to run a subset. Run `make test` for the whole suite; do not rely on any remembered test count.

## Contents

- [How to run](#how-to-run)
- [Test layout](#test-layout)
- [The twelve invariants mapped to tests](#the-twelve-invariants-mapped-to-tests)
- [Parity scope](#parity-scope)
- [Determinism and the output hash](#determinism-and-the-output-hash)
- [What is not validated here](#what-is-not-validated-here)

## How to run

`make test` runs `pytest tests/ -q`, which includes `tests/web`; the web group skips when fastapi is absent. To run one file or group, set `PYTHONPATH=src` and call pytest directly:

```bash
PYTHONPATH=src .venv/bin/python -m pytest tests/test_daycount.py -q
PYTHONPATH=src .venv/bin/python -m pytest tests/web -q
```

The QuantLib oracle is the `quantlib` package pinned `quantlib==1.44` in `requirements-dev.txt`. The engine never imports it at runtime. Parity tests guard the import with `importorskip`, so they skip cleanly when QuantLib is missing rather than failing. `tests/test_requirements.py` guards the pin against installed distributions.

## Test layout

| File | What it proves |
|---|---|
| `test_daycount.py` | Day-count conventions on a hand-checked date grid |
| `test_calendars.py` | Business calendars and the four adjustment conventions |
| `test_schedule.py` | Cash-flow schedules: dates, principal, coupons, stub periods |
| `test_settlement_calendar.py` | Settlement rolls with the month-end rule and holiday skipping |
| `test_instruments.py` | Instrument factory, validation ranges, and schedule wiring |
| `test_pricing.py` | Present values, dirty/clean/accrued identity, convexity, zero-coupon path |
| `test_yields.py` | Newton and bisection solvers and the price/yield round trip |
| `test_corpus.py` | Seeded corpus generator: determinism, validity, and range |
| `test_fast_kernels.py` | Vectorised fast paths bit-match the scalar reference |
| `test_ql_parity_scale.py` | QuantLib cash-flow parity on 10,000 random bonds (the big gate) |
| `test_pricing_parity.py` | QuantLib price/accrued/yield parity, per-100 normalised |
| `test_daycount_parity.py` | Every convention vs QuantLib on a dense grid (~24k pairs) |
| `test_negative_coupon.py` | Coupon edge cases: negative, zero, and huge coupons |
| `test_amortizing.py` | Amortising bonds: schedules, pricing, and the scalar route |
| `test_ex_coupon.py` | Ex-coupon flags drop the accrued amount, nothing else |
| `test_requirements.py` | requirements files pin versions and match imports |
| `test_dockerfile.py` | Dockerfile contract (text checks; not a build) |
| `test_report.py` | Report generator: schema keys, determinism, self-checks |
| `test_cli.py` | CLI argument parsing, exit codes, and the run pipeline |
| `test_invariants.py` | The twelve numeric invariants as direct tests |

`tests/web/` holds the API tests: `conftest.py` (TestClient fixture, skips without fastapi), `test_app_smoke.py`, `test_routes_core.py`, `test_schemas.py`, `test_limits.py`, `test_bench_routes.py`.

## The twelve invariants mapped to tests

Numbered as in CONVENTIONS §6. Each has at least one automated test.

| # | Invariant | Primary test | Supporting |
|---|---|---|---|
| 1 | Round trip `price(yield(price)) == price` | `test_invariants.py::test_round_trip_price_yield` | `test_yields.py`, `test_amortizing.py` |
| 2 | Par bond: price equals face when coupon = yield | `test_invariants.py::test_par_bond_at_face` | `test_yields.py` |
| 3 | Price strictly decreases as yield rises | `test_invariants.py::test_price_decreases_as_yield_rises` | — |
| 4 | Convexity >= 0 for option-free bullets | `test_invariants.py::test_convexity_non_negative` | — |
| 5 | Zero-coupon price = face * discount factor | `test_invariants.py::test_zero_coupon_price` | — |
| 6 | Sum of discounted flows = dirty price | `test_invariants.py::test_sum_of_discounted_flows_equals_dirty` | `test_amortizing.py` |
| 7 | Accrued in [0, coupon] when ex-coupon period is 0 | `test_invariants.py::test_accrued_in_range` | `test_negative_coupon.py`, `test_ex_coupon.py` |
| 8 | Pull-to-par at maturity | `test_invariants.py::test_pull_to_par_at_maturity` | — |
| 9 | Schedule dates strictly increasing; business days; last = adjusted maturity; principal sums to face | `test_invariants.py::test_schedule_properties` | `test_schedule.py`, `test_settlement_calendar.py` |
| 10 | Deterministic output hash across repeated and concurrent runs | `test_invariants.py::test_deterministic_output_hash` | `test_deterministic_output_hash_concurrent`, `test_corpus.py`, `test_report.py` |
| 11 | Fast path == scalar reference (bit-identical) | `test_invariants.py::test_fast_path_matches_scalar` | `test_fast_kernels.py` |
| 12 | QuantLib parity on at least 10,000 random bonds | `test_ql_parity_scale.py` | `test_pricing_parity.py`, `test_daycount_parity.py` |

## Parity scope

The scope wording is fixed: cash-flow parity for six day counts on 10,000 bonds; price, accrued and yield parity for 30/360 and 30E/360 only, with a manual oracle for settlements on the 31st; ACT/ACT ICMA and amortizing bonds against independent references; curve and Z-spread against the engine's own pricer only.

| Check | Scope | Tolerance | Seed |
|---|---|---|---|
| Cash-flow parity (`test_ql_parity_scale.py`) | Six day counts: ACT/360, ACT/365F, 30/360, 30E/360, 30E/360 ISDA, ACT/ACT ISDA; 10,000 bonds | 1e-12 | 20261217 |
| Price / accrued / yield parity (`test_pricing_parity.py`) | 30/360 and 30E/360 only; manual oracle when settlement day == 31 | 1e-8 after per-100 normalisation | 20261217 |
| Day-count grid (`test_daycount_parity.py`) | Five conventions with a direct QuantLib equivalent; ~24,000 pairs | 1e-12 | — |

ACT/ACT ICMA and amortizing bonds are checked against hand-written reference formulas in `test_daycount.py` and `test_amortizing.py`, not against QuantLib. Curve and Z-spread results are checked only against the engine's own pricer; there is no independent oracle for them.

## Determinism and the output hash

Invariant 10 requires that identical inputs give bit-identical outputs and the same SHA-256 across repeated and concurrent runs. `src/yubi_bond/run.py` enforces five self-checks on every run: dirty == clean + accrued; accrued within [0, coupon]; price decreases at +1 bp; yield round trip on a seeded sample of 1,000 bonds (`ROUNDTRIP_SAMPLE = 1000`); and identical runs giving the same hash. `tests/test_invariants.py` re-checks the hash, including a concurrent pair of runs. There is no unseeded randomness in `src/`; hypothesis tests use a fixed seed.

## What is not validated here

- Docker was never built on the development machine; `tests/test_dockerfile.py` simulates the image contents only.
- The India calendar does not exist; no test references it.
- Floating-rate and callable bonds are out of scope (CONVENTIONS §8 stretch items).
- The twelve screenshots in [SCREENSHOTS.md](SCREENSHOTS.md) are captured by the owner, not by the test suite.
- Benchmark numbers come from one machine only ([BENCHMARKS.md](BENCHMARKS.md)); they are not portable claims.
- The web app is local-only with no authentication; there is no auth to validate.

## See also

- [LIMITS.md](LIMITS.md) — the known limits behind these gaps.
- [CONVENTIONS.md](CONVENTIONS.md) — the binding definitions the tests assert.
- [BENCHMARKS.md](BENCHMARKS.md) — the measured performance numbers.
- [FINDINGS.md](FINDINGS.md) — the research behind the parity decisions.