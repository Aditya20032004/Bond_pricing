# Web UI

[Back to README](../README.md) | [Documentation index](README.md)

The local web app, view by view. Each view is described with its screenshot and the API endpoints it calls. The app binds 127.0.0.1 and has no authentication; see [OPERATIONS.md](OPERATIONS.md) for the security posture. Screenshots are captured by the owner from [SCREENSHOTS.md](SCREENSHOTS.md); all use corpus n=1000, seed=12345, and bond `bond-00003`.

## Contents

- [Pricer](#pricer)
- [Yield solver](#yield-solver)
- [Schedule](#schedule)
- [Batch](#batch)
- [Curves](#curves)
- [Data ingest](#data-ingest)
- [Benchmarks](#benchmarks)
- [About](#about)

## Pricer

The Pricer view prices one bond and draws its cash flows, price-yield curve, and a 3D surface. It calls `/api/price`, `/api/schedule` (for the `w` flag and ex-coupon state), `/api/price-yield-curve`, and `/api/price-surface`. The form defaults are calendar weekends-only, bd convention Following, yield_convention street, ex_coupon_days 0.

![Pricer form and result block for bond-00003](images/01-pricer.png)
*Figure: Pricer view, bond-00003, settlement 2022-12-05; Yield, Clean, Dirty, Accrued, amounts, risk metrics.*

![Stacked coupon and principal bars for bond-00003](images/02-cashflows.png)
*Figure: cash-flow chart, 22 payments; first is 2023-02-28.*

![Price-yield curve with current-yield marker](images/03-price-yield.png)
*Figure: price-yield curve over lo 0.01 to hi 0.09, 41 points, marker at 6.3414 / 119.887732.*

![3D price surface over a 25 x 25 grid](images/04-price-surface-3d.png)
*Figure: 3D price surface, Clean mode, 25 x 25 grid.*

For bond-00003 the Pricer shows Yield 6.3414%, Clean 117.588617, Dirty 119.887732, Accrued 2.299115 (SCREENSHOTS.md reference values).

## Yield solver

The Yield solver inverts price to yield. It calls `/api/yield` and reports method, iterations, residual and convergence. The convention select defaults to street.

![Yield solver result for bond-00003 at target 100](images/05-yield-solver.png)
*Figure: solved yield 0.08962057168518259, method newton, 6 iterations, converged.*

## Schedule

The Schedule view lists every coupon and principal period. It calls `/api/schedule`.

![Schedule periods table for bond-00003](images/06-schedule.png)
*Figure: 22 rows; first payment 2023-02-28, last 2033-08-30.*

## Batch

The Batch view runs the whole corpus through the pipeline. It calls `/api/corpus-run` (and `/api/batch` for a supplied list). The summary shows n, seed, the output SHA-256, and the five `run.py` self-checks; the table is paged 50 rows at a time.

![Batch corpus-run summary and paged table](images/07-batch-corpus.png)
*Figure: n=1000, seed=12345; Output SHA-256 137c4a2e…, all checks passed; rows 1-50 of 1,000.*

## Curves

The Curves view loads a zero curve, prices against it, and summarises Z-spreads. It calls `/api/sample-curve`, `/api/curve-price`, `/api/curve-price-batch`, `/api/z-spread`, and `/api/curve-discount-factors`.

![Zero curve with node markers](images/08-curves.png)
*Figure: sample curve, node markers at tenors 1 to 5, discount factors falling.*

![Curve analytics: summary cards, histogram, Z-spread scatter](images/09-curve-analytics.png)
*Figure: price corpus on this curve; count 1,000, failures 0.*

![3D scatter of bonds versus the zero curve](images/10-bonds-vs-curve-3d.png)
*Figure: 3D scatter with the zero curve in the base plane.*

## Data ingest

The Data ingest view validates a bonds, quotes or curve file against an as-of date. It calls `/api/ingest/validate` and renders typed errors with row coordinates.

![Ingest validation error for a stale quotes file](images/11-ingest-error.png)
*Figure: StaleDataError naming quotes.csv row 2, quote 44 days old against max 5.*

## Benchmarks

The Benchmarks view serves the stored benchmark file. It calls `/api/bench`, which returns `out/bench.json` as-is; the protocol and environment blocks are rendered.

![Benchmarks tables with the environment block](images/12-benchmarks.png)
*Figure: `make bench` output; environment block legible.*

## About

The About view shows build and registry information from `/api/meta`: day counts, calendars, yield conventions, instrument types, business-day conventions and frequencies. It has no dedicated screenshot in the twelve-shot set.

## See also

- [API.md](API.md) — every endpoint, request shape and the error envelope.
- [WEBAPP.md](WEBAPP.md) — the web contract, limits and security notes.
- [SCREENSHOTS.md](SCREENSHOTS.md) — the capture guide for every image.
- [OPERATIONS.md](OPERATIONS.md) — install, run and serve the app.