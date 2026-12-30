# API

[Back to README](../README.md) | [Documentation index](README.md)

The web layer serves JSON from `yubi_web.app:app`. Start it with `make web`, which runs uvicorn on 127.0.0.1:8000 (the Makefile's web target). This phase verified the route list through `app.openapi()` — 17 routes — and captured every response below through FastAPI's TestClient against the real app. Request bodies reuse the repository fixtures: `sample_bond.json` for single-bond endpoints and `sample_batch.json` for batch items.

## Contents

- [Routes](#routes)
- [Error contract](#error-contract)
- [Limits and headers](#limits-and-headers)
- [Examples](#examples)
- [See also](#see-also)

## Routes

docs/WEBAPP.md §3 documents twelve of the seventeen routes; the remaining five are listed here exactly as `app.openapi()` reports them, with their handler module.

| Method | Path | Purpose | Handler |
| --- | --- | --- | --- |
| GET | /api/health | Returns `{"status": "ok"}` | routes_core.get_health |
| GET | /api/meta | Registered day counts, calendars, yield conventions, instrument types, business-day conventions, frequencies, request limits, library versions (§3) | routes_core.get_meta |
| POST | /api/price | Clean, dirty and accrued amounts as strings, `flows[]`, `risk{}` (§3) | routes_pricing.post_price |
| POST | /api/yield | Solves the yield in the requested convention (§3) | routes_pricing.post_yield |
| POST | /api/schedule | Returns `periods[]` (§3) | routes_pricing.post_schedule |
| POST | /api/price-yield-curve | Yields, dirty and clean prices over a range, at most 200 points (§3) | routes_pricing.post_price_yield_curve |
| POST | /api/batch | Rows plus a summary with SHA-256; at most 10,000 bonds (§3) | routes_batch.post_batch |
| POST | /api/corpus-run | Generated-corpus summary, five self-checks, SHA-256; n at most 20,000, seed defaults to 12345 (§3) | routes_batch.post_corpus_run |
| POST | /api/curve-price | Same shape as /api/price (§3) | routes_curves.post_curve_price |
| POST | /api/z-spread | Solves the spread against `target_dirty` (§3) | routes_curves.post_z_spread |
| POST | /api/ingest/validate | Row counts or a typed error with coordinates (§3) | routes_data.post_ingest_validate |
| GET | /api/bench | Serves out/bench.json if present, else 404 not_run; never runs a benchmark (§3) | routes_data.get_bench |
| POST | /api/corpus-bonds | Corpus bonds endpoint (not documented in §3) | routes_corpus.post_corpus_bonds |
| POST | /api/curve-price-batch | Curve-price batch endpoint (not documented in §3) | routes_corpus.post_curve_price_batch |
| GET | /api/sample-curve | Sample curve endpoint (not documented in §3) | routes_corpus.get_sample_curve |
| POST | /api/price-surface | Price surface endpoint (not documented in §3) | routes_pricing.post_price_surface |
| POST | /api/curve-discount-factors | Curve discount factors endpoint (not documented in §3) | routes_curves.post_curve_discount_factors |

Registries are read-only through the API: no endpoint registers or removes anything (§3).

## Error contract

Error bodies have one shape (docs/WEBAPP.md §4):

```json
{"error": {"type": "<ClassName>", "message": "<one line>"}}
```

| Status | When |
| --- | --- |
| 422 | Invalid input or failed validation: any `YubiError`, a `MarketDataError` subclass, pydantic validation failure, non-finite numbers, unknown registry names; batch or corpus over their limits also answer 422 |
| 409 | Valid input but the solver finds no solution (`SolverError` or a failure result) |
| 413 | Request body exceeds the size limit |
| 500 | Any unexpected exception; body type `InternalError` with message "internal error"; the traceback is logged only |

Captured error bodies from this phase (TestClient):

```text
POST /api/batch (bare array)                        -> 422 {"error": {"type": "CLIInputError", "message": "request body must be a JSON object"}}
POST /api/batch (wrong wrapper key)                 -> 422 {"error": {"type": "CLIInputError", "message": "bonds must be a JSON array of bond specs"}}
POST /api/price (unknown day count)                 -> 422 {"error":{"type":"CLIInputError","message":"invalid instrument spec: unknown day count 'ACT/999'"}}
POST /api/yield (negative target)                   -> 422 {"error":{"type":"CLIInputError","message":"target price must be finite and > 0, got -5.0"}}
POST /api/ingest/validate (quotes without as_of)    -> 422 {"error":{"type":"CLIInputError","message":"as_of (YYYY-MM-DD) is required when kind is 'quotes'"}}
```

Spec-validation errors surface through HTTP as `CLIInputError` — the same class the CLI raises from spec.py.

## Limits and headers

From docs/WEBAPP.md §5, read this phase:

- Binds to 127.0.0.1 by default; no authentication — this is a local tool, not a service.
- Request bodies are capped at 5 MB before parsing; oversized bodies answer 413.
- Batch requests carry at most 10,000 bonds; corpus runs at most n = 20,000.
- Uploaded content must be text; NaN and infinity are rejected anywhere in a JSON body.
- No endpoint accepts a filesystem path, and none writes files.
- No eval, exec, pickle or shell on request data.
- Every response carries CSP `default-src 'self'`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
- The frontend sets no innerHTML from API or user text; it uses textContent and createElement only.
- Response bodies are deterministic: the same request gives byte-identical bodies, with no timestamps, random values or request ids.
- Batch and corpus-run are plain `def` handlers and run in the threadpool.

## Examples

Every example hits `http://127.0.0.1:8000` after `make web`. Bodies mirror the probe requests captured this phase; responses are real captures, abbreviated with `...` where noted.

**GET /api/health**

```bash
curl -s http://127.0.0.1:8000/api/health
```

```json
{"status": "ok"}
```

**GET /api/meta** — captured as follows (keys line, then registry values):

```text
--- GET /api/meta -> HTTP 200, keys: business_day_conventions, calendars, day_counts, frequencies, instrument_types, limits, versions, yield_conventions
    day_counts: ["30/360", "30E/360", "30E/360 ISDA", "ACT/360", "ACT/365F", "ACT/ACT ICMA", "ACT/ACT ISDA"]
    calendars: ["TARGET", "US", "test", "weekends-only"]
    yield_conventions: ["street", "effective_annual", "continuous"]
    instrument_types: ["fixed_rate", "zero_coupon", "amortizing_equal", "amortizing_custom"]
    business_day_conventions: ["Unadjusted", "Following", "Preceding", "Modified Following"]
    frequencies: [1, 2, 4, 12]
... limits and versions also present
```

**POST /api/price** — the repository's sample bond spec plus a yield:

```bash
curl -s -X POST http://127.0.0.1:8000/api/price \
  -H 'Content-Type: application/json' \
  -d '{"face": 100.0, "coupon_rate": 0.05, "issue_date": "2020-01-15", "maturity_date": "2025-01-15", "frequency": 2, "day_count": "30/360", "settlement_date": "2022-08-30", "yield": 0.05}'
```

Captured response (abbreviated):

```text
{"accrued": 0.625, "accrued_amount": "0.62", "bond_id": null, "clean": 99.99422463256364, "coupon_rate": 0.05, "day_count": "30/360", "dirty": 100.61922463256364, "face": 100.0, "flows": [{"amount": 2.5, "coupon": 2.5, "date": "2023-01-15", "exponent": 0.75, "principal": 0.0}, ...], "frequency": 2, "in_ex_coupon": false, ...}
```

**POST /api/yield** — the same spec with a target price under the `price` key:

```bash
curl -s -X POST http://127.0.0.1:8000/api/yield \
  -H 'Content-Type: application/json' \
  -d '{"face": 100.0, "coupon_rate": 0.05, "issue_date": "2020-01-15", "maturity_date": "2025-01-15", "frequency": 2, "day_count": "30/360", "settlement_date": "2022-08-30", "yield": 0.05, "price": 102.5}'
```

```json
{"bond_id": null, "converged": true, "iterations": 3, "method": "newton", "residual": 2.842170943040401e-14, "settlement": "2022-08-30", "target_price": 102.5, "yield": 0.04160550824224515}
```

**POST /api/schedule** — the sample spec; captured as 10 periods:

```text
--- POST /api/schedule -> HTTP 200, periods: 10
    first period: {"accrual_end": "2020-07-15", "accrual_start": "2020-01-15", "coupon": 2.5, "payment_date": "2020-07-15", "principal": 0.0, "remaining_notional": 100.0, "year_fraction": 0.5}
... remaining periods omitted
```

**POST /api/batch** — items wrapped under the `bonds` key:

```bash
curl -s -X POST http://127.0.0.1:8000/api/batch \
  -H 'Content-Type: application/json' \
  -d '{"bonds": [{"id": "sample", "face": 100.0, "coupon_rate": 0.05, "issue_date": "2020-01-15", "maturity_date": "2025-01-15", "frequency": 2, "day_count": "30/360", "settlement_date": "2022-08-30", "yield": 0.05}]}'
```

Captured response (abbreviated): rows carry per-bond results plus a summary with counts and SHA-256; a one-item batch prices successfully this phase. A bare array instead answers the 422 shown in the error contract, as does any wrapper key other than `bonds`.

**POST /api/curve-price** — the spec plus curve nodes (the unit-scaled nodes of `data/sample/curve.csv`):

```bash
curl -s -X POST http://127.0.0.1:8000/api/curve-price \
  -H 'Content-Type: application/json' \
  -d '{"face": 100.0, "coupon_rate": 0.05, "issue_date": "2020-01-15", "maturity_date": "2025-01-15", "frequency": 2, "day_count": "30/360", "settlement_date": "2022-08-30", "yield": 0.05, "nodes": [{"tenor_years": 1.0, "zero_rate": 0.03}, {"tenor_years": 2.0, "zero_rate": 0.0325}, {"tenor_years": 3.0, "zero_rate": 0.035}, {"tenor_years": 5.0, "zero_rate": 0.045}], "interp": "linear_zero", "spread": 0.0}'
```

Captured response (abbreviated):

```text
{"accrued": 0.625, "accrued_amount": "0.62", "bond_id": null, "clean": 103.8129148336468, "coupon_rate": 0.05, "curve_flows": [{"amount": 2.5, "date": "2023-01-15", "df": 0.9888865589311908, "pv": 2.472216397327977, "t_years": 0.3780821917808219}, {"amount": 2.5, "date": "2023-07-15", "df": 0.974497248703501, "pv": 2.4362431217587526, "t_years": 0.873972602739726}, ...], ...}
```

**POST /api/z-spread** — the spec plus nodes and a target dirty price:

```bash
curl -s -X POST http://127.0.0.1:8000/api/z-spread \
  -H 'Content-Type: application/json' \
  -d '{"face": 100.0, "coupon_rate": 0.05, "issue_date": "2020-01-15", "maturity_date": "2025-01-15", "frequency": 2, "day_count": "30/360", "settlement_date": "2022-08-30", "yield": 0.05, "nodes": [{"tenor_years": 1.0, "zero_rate": 0.03}, {"tenor_years": 2.0, "zero_rate": 0.0325}, {"tenor_years": 3.0, "zero_rate": 0.035}, {"tenor_years": 5.0, "zero_rate": 0.045}], "interp": "linear_zero", "target_dirty": 104.4379148336468}'
```

```json
{"bond_id": null, "converged": true, "interp": "linear_zero", "iterations": 0, "method": "newton", "residual": 0.0, "settlement": "2022-08-30", "spread": 0.0, "target_dirty": 104.4379148336468}
```

**POST /api/ingest/validate** — kind, format and file content in the body; `content` carries the text of a CSV or JSON file as a string (the probe sent the full text of `data/sample/bonds.csv`):

```bash
curl -s -X POST http://127.0.0.1:8000/api/ingest/validate \
  -H 'Content-Type: application/json' \
  -d '{"kind": "bonds", "format": "csv", "content": "bond_id,type,face,coupon_rate,..."}'
```

Captured response for the full sample file:

```json
{"format": "csv", "kind": "bonds", "rows": 4, "source": "bonds.csv"}
```

**POST /api/corpus-run** — generated corpus with explicit n and seed:

```bash
curl -s -X POST http://127.0.0.1:8000/api/corpus-run \
  -H 'Content-Type: application/json' \
  -d '{"n": 100, "seed": 12345}'
```

Captured response (as captured, including the probe's own truncation):

```text
{"all_passed": true, "n": 100, "seed": 12345, "self_checks": [{"failure_count": 0, "failures": [], "name": "dirty == clean + accrued", "passed": true}, {"failure_count": 0, "failures": [], "name": "accrued within [0, coupon]", "passed": true}, {"failure_count": 0, "failures": [], "name": "price decreases at +1 bp", "passed": true}, {"failure_count": 0, "failures": [], "name": "yield round trip (1000 sample)", "passed": true}, {"failure_count": 0, "failures": [], "name": "identical runs, same has ...
```

**GET /api/bench** — serves the bench file when present; captured as:

```text
--- GET /api/bench -> HTTP 200, A_kernel_throughput, B_end_to_end, C_scalar_latency_us, D_scaling_per_bond, environment, protocol
```

## See also

- [Architecture](ARCHITECTURE.md)
- [CLI](CLI.md)
- [Data formats](DATA_FORMATS.md)
- [Web app contract](WEBAPP.md)
- [Features](FEATURES.md)