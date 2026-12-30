# Architecture

[Back to README](../README.md) | [Documentation index](README.md)

This document describes the system as built. Sources are the module tree and definition inventory of `src/yubi_bond` and `src/yubi_web` (read this phase), `out/bench.json` (file dated 2026-12-19, one machine), docs/CONVENTIONS.md and docs/WEBAPP.md, plus commands run this phase. Every claim traces to a file read or a run; inferences are labelled as such.

## Contents

- [Pipeline flow](#pipeline-flow)
- [Web request flow](#web-request-flow)
- [Modules](#modules)
- [Dependency rule](#dependency-rule)
- [Precision boundary](#precision-boundary)
- [Determinism guarantees](#determinism-guarantees)
- [Global registry state](#global-registry-state)
- [Design decisions and trade-offs](#design-decisions-and-trade-offs)
- [Scaling limits](#scaling-limits)
- [See also](#see-also)

## Pipeline flow

Every entry point — a CLI verb, an HTTP route, or a direct Python call — runs the same pipeline; only the entry and exit adapters change.

```mermaid
flowchart LR
    IN["Inputs: bond spec JSON, batch file, corpus generator, market data files"] --> VAL["Validation: spec.py and market data parsing"]
    VAL --> REG["Registries: day counts, calendars, yield conventions, instrument types"]
    REG --> SCH["schedule.build_schedule produces payment periods"]
    SCH --> FLO["pricing.settle_flows produces cash flows"]
    FLO --> PATH{"Pricing path"}
    PATH -->|"bullet or zero coupon"| NUM["fast_kernels.bullet_dirty: Numba kernel"]
    PATH -->|"amortizing, or scalar reference"| SCL["pricing.price: scalar path"]
    NUM --> RS["risk.risk: metrics"]
    SCL --> RS
    RS --> OUT["Outputs: CLI table or JSON, report.html, timing.json, API JSON"]
```

The fast path covers bullet and zero-coupon bonds only; amortizing bonds go through the scalar path (`src/yubi_bond/batch.py` lines 42-43 and 69-71, read this phase). `verify_fast_path_matches_scalar` keeps the two paths in agreement — the fast-path invariant of docs/CONVENTIONS.md §6.

## Web request flow

```mermaid
flowchart LR
    REQ["HTTP request"] --> MID["Middlewares: 5 MB body cap and CSP headers (app.py lines 211-212)"]
    MID --> RT["Route handler in the routes modules"]
    RT --> SC["schemas.parse_body_bytes builds the typed payload"]
    SC --> ENG["Engine call into yubi_bond"]
    ENG -->|"invalid input or YubiError"| E422["422 error body"]
    ENG -->|"solver finds no solution"| E409["409 error body"]
    ENG -->|"unexpected exception"| E500["500 InternalError, traceback logged only"]
    ENG -->|"ok"| RESP["Deterministic JSON response"]
```

`create_app` registers `BodyLimitMiddleware` and `SecurityHeadersMiddleware` (`src/yubi_web/app.py` lines 211-212). The batch and corpus-run endpoints are plain `def` handlers, so they run in the threadpool rather than the event loop (docs/WEBAPP.md §5). Error mapping follows docs/WEBAPP.md §4: any `YubiError` or validation failure becomes 422 with a one-line typed body; a solver failure becomes 409; an oversized body becomes 413; anything unexpected becomes 500 `InternalError`.

## Modules

`src/yubi_bond/` holds 23 modules plus a package marker; `src/yubi_web/` holds 9 modules plus a package marker and the `static/` frontend directory. Six route modules expose exactly the 17 routes reported by `app.openapi()`: routes_core 2, routes_pricing 5, routes_batch 2, routes_curves 3, routes_data 2, routes_corpus 3 (count verified this phase).

### Core engine

| Module | Purpose | Key public names |
| --- | --- | --- |
| batch.py | Batch pricing with a Numba fast path and a scalar-reference check | batch_price, numpy_reference_dirty, verify_fast_path_matches_scalar |
| calendars.py | Calendar registry and the Calendar type | Calendar, register_calendar, unregister_calendar, get_calendar, list_calendars |
| cli.py | CLI entry point; one handler per verb, plus main | cmd_price, cmd_yield, cmd_schedule, cmd_risk, cmd_batch, cmd_ingest, cmd_curve_price, cmd_z_spread, main |
| corpus.py | Seeded synthetic corpus generation | generate |
| curve_terms.py | Term helpers shared by curve pricing | curve_items, flow_terms |
| curves.py | Zero curves, curve pricing, spread solving | ZeroCurve, curve_price, solve_z_spread, g_spread, curve_flows |
| daycount.py | Day-count registry and date helpers | actual_days, is_month_end, is_last_day_february, DayCount, register, unregister, get, list_day_counts |
| errors.py | Typed exception hierarchy rooted at YubiError | YubiError, ScheduleError, CalendarCoverageError, PricingError, SolverError, MarketDataError, SchemaError, DuplicateKeyError, StaleDataError, NonFiniteError |
| fast_kernels.py | Numba kernel for bullet and zero-coupon dirty pricing | bullet_dirty |
| holiday_rules.py | Date primitives behind the US and TARGET calendars | easter_sunday, nth_weekday, last_weekday, observe_weekend |
| instruments.py | Instrument-type registry | register, unregister, get, list_instrument_types |
| marketdata.py | Bonds, quotes and curve loaders; quote joining | load_bonds, parse_bonds_text, load_quotes, parse_quotes_text, load_curve, parse_curve_text, join_quotes |
| marketdata_io.py | File-format handling: extension checks, row reading, unit scaling | check_extension, read_rows, rows_from_text, read_source_text |
| marketdata_rows.py | Row types for quotes and curve nodes | Quote, CurveNode |
| model.py | Core instrument model | Instrument |
| pricing.py | Flow settlement and scalar pricing | Flows, PriceResult, settle_flows, price |
| report.py | Self-contained HTML report builder | build_report, main |
| risk.py | Risk metrics computed from flows | RiskResult, risk |
| run.py | The five corpus self-checks and the runner | check_dirty_identity, check_accrued_range, check_monotone, check_roundtrip, check_determinism, main |
| schedule.py | Payment-date grids and periods | shift_months, SchedulePeriod, grid_dates, build_schedule |
| solver.py | Yield solving with an explicit result object | YieldResult, solve_yield |
| spec.py | Spec-level validation and the CLIInputError it raises | CLIInputError, start_yield |
| yields.py | Yield-convention registry: street, effective_annual, continuous | YieldConvention, Street, EffectiveAnnual, Continuous, register, unregister, get, list_yield_conventions |

### Web layer

| Module | Purpose | Key public names |
| --- | --- | --- |
| app.py | App factory, middlewares, route registration | BodyLimitMiddleware, SecurityHeadersMiddleware, create_app |
| corpus_stats.py | Statistics for corpus summaries | mean, median, std, percentile, numeric_stats, diff_stats, histogram, buckets |
| routes_batch.py | Batch and corpus-run endpoints | post_batch, post_corpus_run |
| routes_core.py | Health and meta endpoints | get_health, get_meta |
| routes_corpus.py | Corpus bonds, curve-price batch, sample curve | post_corpus_bonds, post_curve_price_batch, get_sample_curve |
| routes_curves.py | Curve price, Z-spread, discount factors | post_curve_price, post_z_spread, post_curve_discount_factors |
| routes_data.py | Ingest validation and bench endpoints | post_ingest_validate, get_bench |
| routes_pricing.py | Price, yield, schedule and surface endpoints | post_price, post_yield, post_schedule, post_price_yield_curve, post_price_surface |
| schemas.py | Body parsing and response shaping | parse_body_bytes, json_response, int_field, float_field, bool_field, price_payload, risk_payload, yield_payload |

The frontend lives in `static/` as plain ES modules with no build step (docs/WEBAPP.md §5).

## Dependency rule

The core package has no web dependencies: a scan of every file under `src/yubi_bond/` for `fastapi`, `starlette`, `uvicorn` and `yubi_web` found zero matches this phase. The web layer imports the core freely and contributes nothing financial. Consequence: the engine runs from the CLI, the batch tool, the report generator and the test suite without the web stack installed.

## Precision boundary

- Money boundaries use Decimal. Accrued interest and settlement amounts are Decimal values quantized to 0.01 and emitted as JSON strings (captured: `"accrued_amount": "0.62"`; the CLI prints `Accrued (0.01): 0.62`). Rounding rules are governed by docs/CONVENTIONS.md §3.
- Unit scaling is Decimal too: `_SCALE = {"decimal": Decimal(1), "percent": Decimal(100), "bps": Decimal(10000)}` at `src/yubi_bond/marketdata_io.py` line 38, applied as a division at line 260. Captured check: the 3.25 percent node of `data/sample/curve.csv` loads as 0.0325.
- Everything else is float64: year fractions, discounting, risk metrics, batch aggregation. The Numba kernel mirrors the scalar operation order so results stay bit-identical (docs/CONVENTIONS.md §6).
- The API never emits NaN or infinity and rejects both in request bodies (docs/WEBAPP.md §3 and §5).

## Determinism guarantees

- The deterministic-output-hash invariant: repeated and concurrent runs produce identical output hashes (docs/CONVENTIONS.md §6). `run.py` exposes `check_determinism` as one of the five corpus self-checks, and the `/api/corpus-run` response reports it.
- Response bodies are deterministic: the same request gives byte-identical bodies; no timestamps, random values or request ids appear (docs/WEBAPP.md §5).
- Batch and corpus summaries carry a SHA-256 over run.py's canonical serialization (docs/WEBAPP.md §3).
- The corpus generator takes an explicit seed, default 12345 (docs/WEBAPP.md §3; the bench environment records `corpus_seed: 12345`; the captured `/api/corpus-run` request used `{"n": 100, "seed": 12345}`).
- No loader reads the clock: quote staleness is measured against an explicit as-of date (captured error: "quote 2020-01-01 is 2540 days old (max 30 relative to as-of 2026-12-15)").

## Global registry state

Four plugin registries hold day counts, calendars, yield conventions and instrument types (docs/CONVENTIONS.md §8). Each exposes the same register / unregister / get pattern (verified in the module inventory). `GET /api/meta` additionally exposes business-day conventions and frequencies. The API is read-only against registries: no endpoint registers or removes anything (docs/WEBAPP.md §3). Consequence: tests and extension code must unregister what they register — the `# doc-run` examples required by docs/DOCS_SPEC.md §6 do exactly that.

## Design decisions and trade-offs

- **The scalar path is the reference; the Numba kernel is an optimization.** Bullet and zero-coupon bonds price through `bullet_dirty`; amortizing bonds stay on the scalar path (`src/yubi_bond/batch.py` lines 42-43 and 69-71). Trade-off: two pricing paths must be kept in agreement, which the fast-path invariant and `verify_fast_path_matches_scalar` enforce.
- **Two pricing models coexist.** Street convention prices a bond at a single yield (docs/CONVENTIONS.md §3); curves discount flows with their own factors (`src/yubi_bond/curves.py`). Curve and Z-spread results are checked only against the engine's own pricer (docs/DOCS_SPEC.md §0) — there is no external oracle for them.
- **Solver results are explicit.** The solver returns a convergence flag, method, iterations and residual (captured: newton, 3 iterations, residual 2.842170943040401e-14). Failure is reported, never silently wrong: the CLI exits 1 when a solve fails. Even extreme targets converge to extreme values — a captured run solved a yield of 67860439819.827591% at an absurd target price. Trade-off: callers must check convergence rather than trust the value.
- **One typed error hierarchy.** All engine errors root at `YubiError` (`src/yubi_bond/errors.py`, ten classes read this phase). The CLI maps them to one-line stderr messages and exit codes 0/1/2 (docs/CLI.md); the API maps them to 422/409/413/500 (docs/WEBAPP.md §4). A scan found `ScheduleError` defined but never raised, while `PricingError` is raised across batch, curves, pricing, risk and yields. Trade-off: the taxonomy must be maintained consistently across three surfaces.
- **Plugin registries instead of hard-coded dispatch.** Trade-off: global mutable state at import time; concurrent registration would need care, and extension code owns cleanup.
- **Decimal at money boundaries, float64 in hot paths.** Trade-off: every boundary must state its rounding explicitly.
- **No build step on the frontend.** Plain ES modules under a strict CSP (`default-src 'self'`); no inline scripts, styles or handlers; textContent only (docs/WEBAPP.md §5). Trade-off: no bundler minification, and the frontend is constrained by the CSP.
- **Canonical serialization with SHA-256.** Batch and corpus outputs hash deterministically so runs can be compared byte-for-byte. Trade-off: hashes are engine-version sensitive; recorded hashes must stay unchanged across documentation phases (docs/DOCS_SPEC.md §8).

## Scaling limits

All numbers below come from `out/bench.json` (file dated 2026-12-19), measured on one machine: 13th Gen Intel Core i7-13650HX, 20 logical cores, 15.32 GB RAM, Python 3.10.22, numpy 2.2.6, numba 0.68.1, commit 99b8b45. The file's own machine note: "All numbers in this file were measured on this one machine; they are not portable claims about other hardware."

| n (bonds) | Median total (ms) | End-to-end bonds/s | Schedule-construction share |
| --- | --- | --- | --- |
| 100 | 29.07 | 3,439.6 | 95.1% |
| 1,000 | 298.52 | 3,349.8 | 95.2% |
| 10,000 | 2,942.60 | 3,398.4 | 95.0% |

Schedule construction — building each bond's payment periods and flows before any pricing happens — dominates end-to-end batch time at every measured size (`construct_s` medians against `total_s`). The per-bond split tells the same story from the other side: roughly 277-284 µs of construction versus roughly 6.1-6.4 µs of pricing per bond (`D_scaling_per_bond`). Kernel-only throughput stays in the 564k-600k bonds/s range across batch sizes 100 to 1,000,000 (600,132 / 583,248 / 564,255 / 568,395 / 569,923), while end-to-end batch throughput stays near 3,350-3,440 bonds/s. The schedule builder, not the pricer, is the scaling ceiling; a single scalar price call costs a median of 150.3 µs (`C_scalar_latency_us`, 10,000 calls). The Numba kernel covers bullet and zero-coupon bonds only.

## See also

- [Features](FEATURES.md)
- [CLI](CLI.md)
- [API](API.md)
- [Web app contract](WEBAPP.md)
- [Conventions](CONVENTIONS.md)