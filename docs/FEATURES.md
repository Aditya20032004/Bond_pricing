# Features

[Back to README](../README.md) | [Documentation index](README.md)

Every feature with where it is tested and which document governs it. The Spec column links the governing section of docs/CONVENTIONS.md where one exists, and otherwise the nearest governing document. Test files below were confirmed to exist this phase (`ls tests` and `ls tests/web`).

## Contents

- [Instruments and schedules](#instruments-and-schedules)
- [Pricing, yields and risk](#pricing-yields-and-risk)
- [Curves and market data](#curves-and-market-data)
- [Engine surfaces](#engine-surfaces)
- [See also](#see-also)

## Instruments and schedules

Governing sections: docs/CONVENTIONS.md §1 (day counts), §2 (schedule generation), §8 (scope).

| Feature | What it does | Tested in | Spec |
| --- | --- | --- | --- |
| fixed_rate | Coupon bond priced at a single yield; the default instrument type (first entry of `/api/meta`) | tests/test_instruments.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| zero_coupon | One redemption flow at maturity; price equals face times the discount factor (§6) | tests/test_instruments.py, tests/test_invariants.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| amortizing_equal | Equal principal steps; coupon charged on the remaining balance | tests/test_amortizing.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| amortizing_custom | Explicit principal schedule; always priced on the scalar path (batch.py lines 69-71) | tests/test_amortizing.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| ACT/360, ACT/365F | Actual-days year fractions over 360 and 365; registered day counts (seen in `/api/meta`) | tests/test_daycount.py, tests/test_daycount_parity.py | [§1 Day counts](CONVENTIONS.md#1-day-counts) |
| 30/360 Bond Basis, 30E/360 | The 30/360 family conventions used for coupon grids | tests/test_daycount.py, tests/test_daycount_parity.py | [§1 Day counts](CONVENTIONS.md#1-day-counts) |
| 30E/360 ISDA | The 30E/360 variant with ISDA termination-date rules | tests/test_daycount.py | [§1 Day counts](CONVENTIONS.md#1-day-counts) |
| ACT/ACT ISDA | Year-splitting actual/actual; the QuantLib formula adopted as final (§1.1) | tests/test_daycount.py, tests/test_daycount_parity.py | [§1.1](CONVENTIONS.md#11-actact-isda-quantlib-formula-adopted-as-final) |
| ACT/ACT ICMA | ICMA actual/actual variant; validated against an independent reference, not QuantLib (§6 parity scope) | tests/test_daycount.py, tests/test_daycount_parity.py | [§1 Day counts](CONVENTIONS.md#1-day-counts) |
| weekends-only, test calendars | Synthetic deterministic calendars for tests (registered; seen in `/api/meta`) | tests/test_calendars.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| US, TARGET calendars | Holiday calendars built from date primitives in holiday_rules.py; coverage range 2002-01-01 .. 2200-12-31 (from the captured coverage error) | tests/test_calendars.py, tests/test_calendar_parity.py | [§8 Scope](CONVENTIONS.md#8-scope), [FINDINGS.md](FINDINGS.md) |
| Business-day conventions | Unadjusted, Following, Preceding, Modified Following roll payment dates off non-business days (registered; seen in `/api/meta`) | tests/test_schedule.py, tests/test_settlement_calendar.py | [§2 Schedule generation](CONVENTIONS.md#2-schedule-generation) |
| Stubs and EOM | Short or long stub periods at the grid ends; end-of-month anchoring via the eom flag (a column of data/sample/bonds.csv) | tests/test_schedule.py | [§2 Schedule generation](CONVENTIONS.md#2-schedule-generation) |

## Pricing, yields and risk

Governing sections: docs/CONVENTIONS.md §3 (pricing), §4 (risk), §5 (yield solver), §7 (edge cases).

| Feature | What it does | Tested in | Spec |
| --- | --- | --- | --- |
| Clean, dirty, accrued | Street-convention price decomposition; money amounts emitted as Decimal strings at 0.01 | tests/test_invariants.py, tests/test_edge_cases.py | [§3 Pricing](CONVENTIONS.md#3-pricing-street-convention) |
| Ex-coupon pricing | The in_ex_coupon flag and ex_coupon_days shift settlement into the coupon period | tests/test_ex_coupon.py | [§3 Pricing](CONVENTIONS.md#3-pricing-street-convention) |
| Yield solver | Explicit result: convergence flag, method, iterations, residual; failure is reported, never silent | tests/test_yields.py | [§5 Yield solver](CONVENTIONS.md#5-yield-solver) |
| Yield conventions | street, effective_annual, continuous (registered; seen in `/api/meta`) | tests/test_yields.py | [§5 Yield solver](CONVENTIONS.md#5-yield-solver) |
| Risk metrics | macaulay, modified, convexity, dv01, effective_duration, elasticity (WEBAPP §3 listing); the CLI also reports dP/dy | tests/test_invariants.py | [§4 Risk](CONVENTIONS.md#4-risk) |
| Edge-case coverage | Leap-day maturities; Feb 28/29/30/31 variants; holiday and weekend settlement; negative, near-zero and above-100% yields; 100-year maturities; 1-day stubs; NaN/inf inputs; duplicated or non-monotone curve nodes; 1e6-bond batches; concurrent calls (§7) | tests/test_edge_cases.py, tests/test_negative_coupon.py | [§7 Edge cases](CONVENTIONS.md#7-edge-cases-to-cover) |

## Curves and market data

Governing documents: docs/WEBAPP.md §3 (endpoints) and docs/DATA_FORMATS.md (file formats). Curve results are checked only against the engine's own pricer (docs/DOCS_SPEC.md §0).

| Feature | What it does | Tested in | Spec |
| --- | --- | --- | --- |
| ZeroCurve and interpolation | Zero curves with linear_zero or loglinear_df interpolation (the CLI `--interp` choices) | tests/test_curves.py, tests/web/test_curves_api.py | [§3 API contract](WEBAPP.md#3-api-contract) |
| Curve price | Same output shape as street price, plus per-flow df and pv (captured curve_flows entries) | tests/test_curves.py, tests/web/test_curves_api.py | [§3 API contract](WEBAPP.md#3-api-contract) |
| Z-spread and G-spread | solve_z_spread against a target dirty price; the g_spread helper (curves.py) | tests/test_curves.py | [§3 API contract](WEBAPP.md#3-api-contract) |
| Market data ingest | Bonds, quotes and curve files from CSV or JSON; staleness measured against an explicit as-of date | tests/test_marketdata.py, tests/web/test_ingest_api.py | [Market data files](DATA_FORMATS.md#market-data-files) |
| Typed market-data errors | SchemaError, DuplicateKeyError, StaleDataError, NonFiniteError with file and row coordinates | tests/test_marketdata.py, tests/web/test_errors.py | [Typed errors](DATA_FORMATS.md#typed-errors) |

## Engine surfaces

| Feature | What it does | Tested in | Spec |
| --- | --- | --- | --- |
| Plugin registries | Four registries (day counts, calendars, yield conventions, instrument types) with register / unregister / get; read-only through the API | tests/test_daycount.py, tests/test_calendars.py, tests/test_instruments.py, tests/test_yields.py | [§8 Scope](CONVENTIONS.md#8-scope) |
| Batch pricing and SHA-256 | Rows priced ok or failed with a reason; the summary carries counts and a SHA-256 over canonical serialization (WEBAPP §3) | tests/test_fast_kernels.py, tests/test_cli.py, tests/web/test_batch.py | [§6 Invariants](CONVENTIONS.md#6-invariants-each-needs-an-automated-test) |
| Corpus and self-checks | Seeded corpus generation (default seed 12345); five run.py checks: dirty identity, accrued range, monotonicity, yield round trip, determinism | tests/test_corpus.py, tests/web/test_corpus_run.py | [§6 Invariants](CONVENTIONS.md#6-invariants-each-needs-an-automated-test) |
| HTML report | A self-contained report from batch results (build_report; `make report` writes out/report.html per the Makefile) | tests/test_report.py | [Makefile](../Makefile) |
| CLI | Eight verbs with exit codes 0 / 1 / 2 | tests/test_cli.py | [CLI.md](CLI.md) |
| Web API and frontend | 17 routes from app.openapi(); plain ES modules, strict CSP, no build step (WEBAPP §5) | tests/web/ (health, pricing, curves, limits and security, static) | [§3 API contract](WEBAPP.md#3-api-contract) |

## See also

- [Architecture](ARCHITECTURE.md)
- [CLI](CLI.md)
- [API](API.md)
- [Conventions](CONVENTIONS.md)
- [Findings](FINDINGS.md)