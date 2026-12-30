# Data formats

[Back to README](../README.md) | [Documentation index](README.md)

Wire formats for every input the engine and the API accept. Each example is a real file from this phase or output captured from a real run. Dates are ISO `YYYY-MM-DD`; rates are decimals unless a unit tag says otherwise.

## Contents

- [Bond spec JSON](#bond-spec-json)
- [Batch item](#batch-item)
- [Market data files](#market-data-files)
- [Unit tags](#unit-tags)
- [Typed errors](#typed-errors)
- [See also](#see-also)

## Bond spec JSON

The single-bond specification, exactly as `sample_bond.json` in the repository root:

```json
{
  "face": 100.0,
  "coupon_rate": 0.05,
  "issue_date": "2020-01-15",
  "maturity_date": "2025-01-15",
  "frequency": 2,
  "day_count": "30/360",
  "settlement_date": "2022-08-30",
  "yield": 0.05
}
```

Field notes: `frequency` comes from the registered set [1, 2, 4, 12] (seen in `/api/meta`); `day_count` must be one of the seven registered names ["30/360", "30E/360", "30E/360 ISDA", "ACT/360", "ACT/365F", "ACT/ACT ICMA", "ACT/ACT ISDA"]; `coupon_rate` and `yield` are decimals (0.05 = 5%). An optional `first_coupon_date` anchors the coupon grid; spec validation rejects out-of-range values (captured error below).

Captured spec-validation failures (exit code 2):

```text
error: invalid instrument spec: unknown day count 'ACT/999'
error: invalid instrument spec: first_coupon_date must lie in [issue_date, maturity_date]
error: settlement date 2028-01-15 is outside [first accrual start 2024-01-15, maturity 2027-01-15]
```

## Batch item

`sample_batch.json` is a JSON array; each item carries an `id` plus the bond spec fields. The first item, verbatim:

```json
{
  "id": "sample",
  "face": 100.0,
  "coupon_rate": 0.05,
  "issue_date": "2020-01-15",
  "maturity_date": "2025-01-15",
  "frequency": 2,
  "day_count": "30/360",
  "settlement_date": "2022-08-30",
  "yield": 0.05
}
```

The file holds three items: `sample`, `bond-b` and `bond-c` (the last quarterly, ACT/365F). The CLI `batch` verb consumes the array directly (captured run, exit 0). The API `/api/batch` wraps items in an object under the `bonds` key: `{"bonds": [ ... ]}` answers HTTP 200 (captured this phase); a bare array answers 422 with "request body must be a JSON object", and any other wrapper key answers 422 with "bonds must be a JSON array of bond specs" (both captured).

## Market data files

Three kinds — bonds, quotes, curve — each loadable from `.csv` or `.json`. The ingest verb accepted both formats this phase: the CSV sample parsed to 4 bond rows, and a four-row JSON file with the same columns parsed to the same 4 rows (exit 0 in both runs).

### CSV

`data/sample/bonds.csv`, verbatim:

```csv
bond_id,type,face,coupon_rate,rate_unit,frequency,day_count,issue_date,maturity_date,calendar,business_day_convention,eom,amortization
B-1001,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,Following,false,bullet
B-1002,fixed_rate,100,0.025,decimal,1,ACT/360,2023-03-01,2026-03-01,weekends-only,Unadjusted,false,bullet
B-1003,zero_coupon,1000,0,decimal,1,ACT/365F,2024-06-15,2029-06-15,TARGET,Modified Following,false,bullet
B-1004,fixed_rate,500,0.04,decimal,4,ACT/365F,2024-01-31,2027-01-31,US,Following,true,equal
```

`data/sample/quotes.csv`, verbatim:

```csv
bond_id,quote_type,value,unit,as_of
B-1001,price,101.25,decimal,2026-12-15
B-1002,yield,0.025,decimal,2026-12-15
B-1003,yield,125,bps,2026-12-15
B-1004,price,99.8,decimal,2026-12-15
```

`data/sample/curve.csv`, verbatim — note the mixed unit tags in one file:

```csv
tenor_years,zero_rate,rate_unit
1,0.03,decimal
2,3.25,percent
3,0.035,decimal
5,4.5,percent
```

Column notes: `type` comes from the instrument registry; `calendar`, `business_day_convention` and `day_count` names come from their registries; `eom` is true only on B-1004 (the month-end row); `amortization` is `bullet` or `equal`. Quote rows carry price or yield with a per-row unit tag. Curve rows carry tenor, rate and unit tag.

### JSON variant

The same columns expressed as JSON: an array of row objects with every value a string. The first row of a four-row bonds file, expressed from the CSV above:

```json
[
  {
    "bond_id": "B-1001",
    "type": "fixed_rate",
    "face": "1000",
    "coupon_rate": "5",
    "rate_unit": "percent",
    "frequency": "2",
    "day_count": "30/360",
    "issue_date": "2024-01-15",
    "maturity_date": "2027-01-15",
    "calendar": "US",
    "business_day_convention": "Following",
    "eom": "false",
    "amortization": "bullet"
  }
]
```

Ingest parsed such a file this phase (exit 0, 4 rows reported), so the JSON path exercises the same parsers, unit scaling and typed errors as CSV.

## Unit tags

`rate_unit` and `yield_unit` accept three tags, verbatim from `_SCALE` at `src/yubi_bond/marketdata_io.py` line 38:

| Tag | Meaning | Example from the sample files |
| --- | --- | --- |
| decimal | Value used as-is (`Decimal(1)`) | B-1002 coupon 0.025 |
| percent | Value divided by 100 (`Decimal(100)`) | The curve node 3.25 percent loads as 0.0325 (captured) |
| bps | Value divided by 10,000 (`Decimal(10000)`) | The B-1003 yield row carries 125 with tag bps |

Scaling is a Decimal division applied at load time (line 260), before any pricing arithmetic. Mixed units within one curve file are supported — the captured node list from `data/sample/curve.csv` shows both tags scaled to decimals.

## Typed errors

The hierarchy roots at `YubiError` (`src/yubi_bond/errors.py`, ten classes read this phase). Market-data errors subclass `MarketDataError`. Every message below is captured from a real run this phase; all exit with code 2 through the CLI.

| Error | Real message (exit 2) |
| --- | --- |
| SchemaError | `bonds_bad_type.csv: row 2: unknown instrument type 'swaption'; registered: ['fixed_rate', 'zero_coupon', 'amortizing_equal', 'amortizing_custom']` |
| DuplicateKeyError | `bonds_dup.csv: row 3: duplicate bond_id 'B-1001' (first seen at row 2)` |
| NonFiniteError | `bonds_nan.csv: row 2: coupon_rate is non-finite ('nan')` |
| NonFiniteError | `bonds_inf.csv: row 2: coupon_rate overflows to non-finite (Decimal('1E+997'))` |
| StaleDataError | `quotes_stale.csv: row 2: quote 2020-01-01 is 2540 days old (max 30 relative to as-of 2026-12-15)` |
| CLIInputError | `invalid instrument spec: unknown day count 'ACT/999'` |
| Calendar coverage | `date 2201-01-15 is outside the calendar coverage range 2002-01-01 .. 2200-12-31` |

`ScheduleError` is defined but never raised (scan this phase); spec and schedule failures surface as `CLIInputError` with the messages above. `PricingError` is raised across pricing, curves, risk, yields and batch for out-of-domain inputs (non-finite yields, bad spreads, empty curves). `SolverError` exists for solver failures — none was triggered this phase, because the solver converges even at extreme targets (a captured run solved 67860439819.827591% at an absurd target price).

Through the API, every error body is `{"error": {"type": "<ClassName>", "message": "<one line>"}}` with status 422 for input and validation failures (including `CLIInputError` spec errors), per docs/WEBAPP.md §4; captured bodies are in docs/API.md.

## See also

- [CLI](CLI.md)
- [API](API.md)
- [Architecture](ARCHITECTURE.md)
- [Web app contract](WEBAPP.md)