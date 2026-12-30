# Benchmarks

[Back to README](../README.md) | [Documentation index](README.md)

Measured values only. All numbers come from `out/bench.json`, measured 2026-12-19 on one machine and stamped at commit `99b8b45453e366f7286919a88c4c8a7c1a06f88d`. They are not portable claims about other hardware.

## Contents

- [Environment](#environment)
- [Protocol](#protocol)
- [Results](#results)
- [What each number includes](#what-each-number-includes)
- [How to rerun](#how-to-rerun)

## Environment

| field | value |
|---|---|
| cpu_model | 13th Gen Intel(R) Core(TM) i7-13650HX |
| logical_cores | 20 |
| ram_total_gb | 15.32 |
| python_version | 3.10.22 |
| numpy_version | 2.2.6 |
| numba_version | 0.68.1 |
| llvmlite_version | 0.50.0 |
| git_commit | 99b8b45453e366f7286919a88c4c8a7c1a06f88d |
| corpus_seed | 12345 |

One machine; the numbers are not portable claims about other hardware.

## Protocol

- Timer: `time.perf_counter_ns`.
- One warm-up call per measured section (JIT compile / first-touch), excluded from all timing.
- Block measurements (A, B): 30 repetitions per size; 10 for the 1,000,000 kernel batch.
- Per metric: median, p95, p99, min, max, and a 95% bootstrap CI of the median (1,000 resamples from `numpy.random.default_rng(20261220)`).
- Section C: 10,000 individually timed calls on a seeded corpus sample; results discarded inside the timed loop.

## Results

### A. Array-level kernel throughput (`bullet_dirty`)

| batch_size | reps | median_s | p95_s | min_s | max_s | bonds_per_second |
|---|---|---|---|---|---|---|
| 100 | 30 | 0.000167 | 0.000173 | 0.000166 | 0.000175 | 600,132 |
| 1,000 | 30 | 0.001715 | 0.001733 | 0.001709 | 0.001761 | 583,248 |
| 10,000 | 30 | 0.017722 | 0.017817 | 0.017642 | 0.019106 | 564,255 |
| 100,000 | 30 | 0.175934 | 0.177311 | 0.175781 | 0.177471 | 568,395 |
| 1,000,000 | 10 | 1.754624 | 1.771884 | 1.751501 | 1.772414 | 569,923 |

### B. End-to-end pipeline from term sheets

B.1 `corpus.generate(n)`:

| n | median_s | p95_s | min_s | max_s |
|---|---|---|---|---|
| 100 | 0.000567 | 0.000606 | 0.000550 | 0.000621 |
| 1,000 | 0.005271 | 0.005566 | 0.005018 | 0.005742 |
| 10,000 | 0.050825 | 0.052234 | 0.049914 | 0.052560 |

B.2 schedule/flow construction (incl. instrument build):

| n | median_s | p95_s | min_s | max_s |
|---|---|---|---|---|
| 100 | 0.027659 | 0.028392 | 0.027138 | 0.029407 |
| 1,000 | 0.284199 | 0.309471 | 0.275439 | 0.315269 |
| 10,000 | 2.794109 | 2.832113 | 2.738340 | 2.842969 |

B.3 kernel pricing (incl. presentation rounding):

| n | median_s | p95_s | min_s | max_s |
|---|---|---|---|---|
| 100 | 0.000635 | 0.000730 | 0.000614 | 0.000737 |
| 1,000 | 0.006230 | 0.006636 | 0.005957 | 0.006677 |
| 10,000 | 0.061251 | 0.102799 | 0.060335 | 0.103368 |

B.4 whole pipeline (bonds per second):

| n | median_s | p95_s | min_s | max_s | bonds_per_second |
|---|---|---|---|---|---|
| 100 | 0.029073 | 0.029731 | 0.028545 | 0.030829 | 3,440 |
| 1,000 | 0.298523 | 0.323938 | 0.287191 | 0.328816 | 3,350 |
| 10,000 | 2.942601 | 2.976346 | 2.894947 | 2.980708 | 3,398 |

### C. Scalar single-bond latency (microseconds)

| metric | median_us | p95_us | min_us | max_us | aggregate_wall_us_per_call |
|---|---|---|---|---|---|
| price (yield -> dirty) | 150.301 | 1045.920 | 20.082 | 2366.413 | 278.815 |
| solve_yield (price -> yield) | 161.210 | 1138.188 | 20.742 | 29513.982 | 305.215 |

### D. Scaling check: time per bond at each end-to-end size

| batch_size | us_per_bond_total | us_per_bond_construct | us_per_bond_price | bonds_per_second |
|---|---|---|---|---|
| 100 | 290.732 | 276.590 | 6.354 | 3,440 |
| 1,000 | 298.523 | 284.199 | 6.230 | 3,350 |
| 10,000 | 294.260 | 279.411 | 6.125 | 3,398 |

## What each number includes

- **A**: one `bullet_dirty` call on synthetic arrays of exactly that size (seeded draws identical to `tests/test_fast_kernels.py`); JIT warm-up excluded; `bonds_per_second` = batch_size / median seconds.
- **B.1**: wall time of `corpus.generate(n)` only.
- **B.2**: instrument construction from term sheets plus per-bond schedule/flow construction and kernel input array derivation — the work `batch_price` does before its kernel call.
- **B.3**: the `bullet_dirty` kernel call plus per-bond accrued/clean assembly with Decimal ROUND_HALF_EVEN presentation rounding; excludes schedule/flow construction.
- **B.4**: wall time of the whole pass (generate + construct + price); `bonds_per_second` = n / median total seconds.
- **C**: per-call interval around one `price` or `solve_yield` call (default y0 = 0.0) on the seeded corpus sample; `aggregate_wall_us_per_call` = whole-pass wall divided by the number of calls.
- **D**: `us_per_bond_*` = the corresponding B phase median seconds / batch_size * 1e6.

## How to rerun

```bash
make bench
```

This runs `bench/run_bench.py` and writes `out/bench.json` plus `out/bench.md`. The benchmark is never run by `make run`, so recorded run hashes stay unchanged. It needs the dev dependencies installed (`make deps`); on a machine without pip or uv, create the environment first per [OPERATIONS.md](OPERATIONS.md). The stamp in `out/bench.json` records the commit the numbers were measured at; if HEAD has moved, refresh before quoting them.

## See also

- [VALIDATION.md](VALIDATION.md) — what the test suite proves about correctness.
- [ARCHITECTURE.md](ARCHITECTURE.md) — the pipeline the benchmark times.
- [OPERATIONS.md](OPERATIONS.md) — installing dependencies and running `make bench`.