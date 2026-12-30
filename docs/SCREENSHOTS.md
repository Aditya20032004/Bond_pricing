# Screenshots

Capture guide for the twelve screenshots in `docs/images/`. The model cannot see images; the owner captures them. Each shot records file name, view, steps, what must be visible, and expected values from real calls. Terminal output (`make run`, CLI examples) stays a copyable text block in docs/CLI.md and docs/OPERATIONS.md; never an image.

- [Purpose](#purpose)
- [Capture requirements](#capture-requirements)
- [Shared setup](#shared-setup)
- [Bond-00003 reference values](#bond-00003-reference-values)
- [Expected results from real calls](#expected-results-from-real-calls)
- [The twelve shots](#the-twelve-shots)
- [Checklist](#checklist)
- [See also](#see-also)

## Purpose

All shots use the generated corpus with n=1000 and seed=12345 and the bond with id bond-00003, so they can be reproduced exactly. The README gallery uses images 01, 02, 04, 07, 09 and 10; docs/WEB_UI.md uses all twelve. Image references need non-empty alt text and a caption; reuse the shot table's "Must be visible" wording.

## Capture requirements

- Dark theme: confirm the background is dark before cropping.
- PNG format only.
- Width between 1400 and 1800 px.
- Cropped to the app content: no browser frame, no taskbar, no personal data.
- Under 800 KB per file.
- Stored in `docs/images/` with the exact file names below.

## Shared setup

Serve the app at http://127.0.0.1:8000:

```bash
make web-deps
make web
```

Each view's bond picker uses the corpus defaults (n=1000, seed=12345); no configuration. The first page lists bond-00000 to bond-00004 and shows "Page 1 of 200 · 1,000 bonds". Pick bond-00003 with the "Use" button on its row, or type 3 in the jump field (0-based index) and press "Go to index". Switch views with the top navigation: Pricer, Yield solver, Schedule, Batch, Curves, Data ingest, Benchmarks.

## Bond-00003 reference values

The corpus generator (seed 12345, n=1000) produces bond-00003 at index 3:

```python
from yubi_bond.corpus import generate
bonds = generate(1000, 12345)
bond = bonds[3]   # id: bond-00003
```

| Field | Value |
|---|---|
| id | bond-00003 |
| amortization | bullet |
| face | 100.0 |
| coupon_rate | 0.0862760568361062 |
| frequency | 2 |
| day_count | ACT/ACT ISDA |
| issue_date | 2022-08-30 |
| maturity_date | 2033-08-30 |
| settlement_date | 2022-12-05 |
| yield | 0.06341416637840006 |

"Use" fills the bond fields from the row; other selects keep form defaults: type fixed_rate, rate_unit decimal, calendar weekends-only, bd convention Following, yield_convention street, ex_coupon_days 0.

## Expected results from real calls

Values below come from real calls through the FastAPI test client — the same code path the buttons use. Display rules (from the static code): prices, amounts, risk metrics — 6 fixed decimals; pricer yield — percent, 4 decimals, no sign; yield-solver and schedule tables — raw. Calls with the registry-first calendar (TARGET) and bd convention (Unadjusted) return identical numbers, so those two selects do not matter.

Pricer (shots 01-04), bond-00003, settlement 2022-12-05:

| Label | API value | Result block shows |
|---|---|---|
| Yield | 0.06341416637840006 | 6.3414 |
| Clean | 117.58861748968876 | 117.588617 |
| Dirty | 119.88773219109049 | 119.887732 |
| Accrued | 2.2991147014017304 | 2.299115 |
| Accrued amount | "2.30" | 2.300000 |
| Settlement amount | "119.89" | 119.890000 |

Also shown: `w`, "In ex-coupon period"; Risk: Macaulay, Modified, Convexity, DV01, Effective duration, Elasticity. Cash-flow chart: 22 payments; first is 2023-02-28, coupon 4.31380284180531, principal 0. Shot 03 marker: yield 0.06341416637840006, dirty 119.887732; default range lo 0.01, hi 0.09, 41 points contains it. Shot 04: Clean mode, 25 x 25 grid, same yield range.

Yield solver (shot 05), bond-00003, Target price set to 100:

| Label | Value shown |
|---|---|
| Yield | 0.08962057168518259 |
| Method | newton |
| Iterations | 6 |
| Residual | 2.8421709430404007e-13 |
| Converged | true |

Schedule (shot 06), bond-00003: "Coupon and principal periods" table, 22 rows. First row: payment 2023-02-28, accrual 2022-08-30 to 2023-02-28, coupon 4.31380284180531, principal 0, year fraction 0.4986301369863014, remaining notional 100. Last row: payment 2033-08-30, accrual 2033-02-28 to 2033-08-30, coupon 4.31380284180531, principal 100, year fraction 0.5013698630136986, remaining notional 0.

Batch (shot 07), n=1000 seed=12345: "Corpus run" summary shows n, Seed, Output SHA-256 `137c4a2e7f563481ccf6df0ea4a8bbe0f7560780d4e7042ab35f28afea92c99a`, All checks passed true. "run.py self-check results" table: five checks, all passed, failure count 0 — dirty == clean + accrued; accrued within [0, coupon]; price decreases at +1 bp; yield round trip (1000 sample); identical runs, same hash. Paged table shows "rows 1-50 of 1,000".

Curves (shots 08-10): "Load sample curve" fills the node text; interpolation stays default linear_zero:

```csv
tenor_years,zero_rate,rate_unit
1,0.03,decimal
2,3.25,percent
3,0.035,decimal
5,4.5,percent
```

"Price corpus on this curve": count 1000, failures 0; Z-spread mean 0.03237638174343133, median 0.033247635836187 (raw values; summary cards format them). Shot 09: summary cards, histogram, Z-spread scatter. Shot 10: 3D scatter with the zero curve in the base plane. Same call.

Data ingest (shot 11): kind quotes, format csv, Source name empty (defaults to kind.format → quotes.csv), as-of date 2026-12-15, max age days 5 (field default); paste this broken file with a stale quote date:

```csv
bond_id,quote_date,price,yield,yield_unit
B-1001,2026-11-01,99.5,,
```

Validate returns HTTP 422, type StaleDataError, this message in the error area:

```text
quotes.csv: row 2: quote 2026-11-01 is 44 days old (max 5 relative to as-of 2026-12-15)
```

Benchmarks (shot 12): run `make bench` first so out/bench.json exists; open Benchmarks and press "Load benchmarks". The view renders every section of out/bench.json: four result tables (A kernel throughput, B end-to-end, C scalar latency, D scaling per bond) plus protocol and environment blocks. Environment keys: corpus_seed, cpu_model, git_commit, llvmlite_version, logical_cores, machine_note, numba_version, numpy_version, python_version, ram_total_gb, ram_total_kb. Values must match out/bench.json on the capture machine (not pinned; a later phase re-runs `make bench`).

## The twelve shots

| File | View | Steps | Must be visible | Confirm against |
|---|---|---|---|---|
| 01-pricer.png | Pricer | Open Pricer; click Use on the bond-00003 row; press Price | Form, result block (Yield, Clean, Dirty, Accrued, amounts, w), risk metrics | Pricer table |
| 02-cashflows.png | Pricer | As shot 01 | Stacked coupon and principal bars, readable x labels, 22 payments | Pricer table |
| 03-price-yield.png | Pricer | As shot 01 | Price-yield curve (lo 0.01, hi 0.09, 41 points) with the current-yield marker at 6.3414 / 119.887732 | Pricer table |
| 04-price-surface-3d.png | Pricer | As shot 01; leave mode Clean | 3D surface over the 25 x 25 grid, colourbar with both labels readable | Visual check |
| 05-yield-solver.png | Yield solver | Use bond-00003; set Target price to 100; press Solve yield | Solved yield 0.08962057168518259, method newton, iterations 6, converged true; convention select shows street | Yield solver table |
| 06-schedule.png | Schedule | Use bond-00003; press Show schedule | Periods table, 22 rows, first payment 2023-02-28, last 2033-08-30 | Schedule values |
| 07-batch-corpus.png | Batch | Leave n=1000, seed=12345; press Generate corpus | Summary with Output SHA-256 137c4a2e…, All checks passed; self-check table (five checks); paged table "rows 1-50 of 1,000" | Batch values |
| 08-curves.png | Curves | Press Load sample curve, then Plot curve | Zero curve with node markers (tenors 1 to 5), discount factors falling | Sample curve block |
| 09-curve-analytics.png | Curves | Press Price corpus on this curve | Summary cards (count 1,000, failures 0), histogram, Z-spread scatter | Curve summary values |
| 10-bonds-vs-curve-3d.png | Curves | Same call as shot 09 | 3D scatter with the zero curve in the base plane | Visual check |
| 11-ingest-error.png | Data ingest | Enter the broken quotes file above; press Validate | Typed error with row coordinate: StaleDataError message naming quotes.csv row 2 | Ingest block |
| 12-benchmarks.png | Benchmarks | After `make bench`; press Load benchmarks | Tables with the environment block legible | out/bench.json on the capture machine |

## Checklist

A shot is done only when every column passes. Tick after capturing.

| File | PNG | 1400-1800 px | Dark theme | Cropped to app content | Under 800 KB | Values match | Alt text and caption ready |
|---|---|---|---|---|---|---|---|
| 01-pricer.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 02-cashflows.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 03-price-yield.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 04-price-surface-3d.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 05-yield-solver.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 06-schedule.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 07-batch-corpus.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 08-curves.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 09-curve-analytics.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 10-bonds-vs-curve-3d.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 11-ingest-error.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 12-benchmarks.png | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

Captured 2026-12-30 against the running app (headless Chromium, dark theme,
1600 px wide). Two wording notes where the rendered UI differs from this
guide: the batch pager renders "rows 1-50 of 1000" (fmt() has no thousands
separator; the table above writes "1,000"), and the ingest view renders the
StaleDataError message text ("quotes.csv: row 2: quote 2026-11-01 is 44 days
old (max 5 relative to as-of 2026-12-15)") without the exception class name.

## See also

- [Conventions](CONVENTIONS.md)
- [Web app notes](WEBAPP.md)
- [Back to README](../README.md)
- [Submission](../SUBMISSION.md)