# CLI

[Back to README](../README.md) | [Documentation index](README.md)

The command-line interface runs every engine operation: price one bond, solve its yield, list its schedule and risk, batch-price a file, price off a zero curve, solve a curve spread, and validate market data files. Every help block and example below was run in this phase from the repository root with `.venv/bin/python`; outputs are real, trimmed with `...` where long. Input fixtures live in the repo: `sample_bond.json`, `sample_batch.json`, `data/sample/`.

## Contents

- [Usage](#usage)
- [Exit codes](#exit-codes)
- [Subcommands](#subcommands)
  - [price](#price)
  - [yield](#yield)
  - [schedule](#schedule)
  - [risk](#risk)
  - [batch](#batch)
  - [curve-price](#curve-price)
  - [z-spread](#z-spread)
  - [ingest](#ingest)
- [See also](#see-also)

## Usage

`python -m yubi_bond.cli --help` prints:

```text
usage: yubi_bond [-h]
                 {price,yield,schedule,risk,batch,curve-price,z-spread,ingest}
                 ...

Bond pricing CLI (PHASE 5b).

positional arguments:
  {price,yield,schedule,risk,batch,curve-price,z-spread,ingest}
    price               price a bond
    yield               yield a bond
    schedule            schedule a bond
    risk                risk a bond
    batch               batch a bond
    curve-price         price a bond off a zero curve
    z-spread            solve the zero-curve spread for a target dirty price
    ingest              validate market data (bonds/quotes/curve files)

options:
  -h, --help            show this help message and exit
```

Run commands from the repository root with `PYTHONPATH=src` (or with the package installed), as in every example below.

## Exit codes

| Code | Meaning | Where it comes from |
|---|---|---|
| 0 | Success | Every successful run shown below exited 0 |
| 1 | Solver did not converge: `yield solve failed: ...` or `z-spread solve failed: ...`, or a `SolverError` reaching `main` | `src/yubi_bond/cli.py` lines 197-199, 437-439 and 552-553, read this phase |
| 2 | Invalid input: `CLIInputError`, any other `YubiError` (`SchemaError`, `DuplicateKeyError`, `StaleDataError`, `NonFiniteError`, `CalendarCoverageError`), or JSON/ValueError/KeyError/TypeError/OSError/ArithmeticError reported as `invalid input: ...` | `src/yubi_bond/cli.py` lines 548-560, read this phase; observed on every failed run below |

## Subcommands

`price`, `yield`, `schedule`, `risk` and `batch` share one flag set (their help output is identical); `curve-price`, `z-spread` and `ingest` have their own flags.

### price

Flags: positional `file` (bond spec JSON, or `-` for stdin), `--format {table,json}`, `--settle`, `--yield`, `--price`, `--ex-coupon-days`.

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli price sample_bond.json --yield 0.05
```

```text
Bond: (unnamed)
Face 100.00  Coupon 5.000%  Freq 2  30/360
Settlement 2022-08-30  Yield 5.000%

Cash flows:
#  Payment Date      Amount     Exp n
-  ------------  ----------  --------
1  2023-01-15      2.500000  0.750000
...
5  2025-01-15    102.500000  4.750000

Clean price:    99.994225
Dirty price:    100.619225
Accrued:        0.625000
Accrued (0.01): 0.62
Settlement amt: 100.62
```

Exit code 0. A bad spec exits 2, for example `error: invalid instrument spec: unknown day count 'ACT/999'`.

### yield

Same flags. `--price` gives the target dirty price to solve against.

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli yield sample_bond.json --price 102.5
```

```text
Solved yield: 4.160551%  [newton, 3 iters, residual 2.84e-14]
```

Exit code 0. A non-positive target exits 2: `error: target price must be finite and > 0, got -5.0`.

### schedule

Same flags. Prints every period: payment date, coupon, principal, total, year fraction, remaining notional.

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli schedule sample_bond.json
```

```text
Bond: (unnamed)
#   Payment Date    Coupon   Principal       Total        YF    Notional
--  ------------  --------  ----------  ----------  --------  ----------
1   2020-07-15    2.500000    0.000000    2.500000  0.500000  100.000000
2   2021-01-15    2.500000    0.000000    2.500000  0.500000  100.000000
...
10  2025-01-15    2.500000  100.000000  102.500000  0.500000    0.000000
```

Exit code 0. Payment dates are rolled by the business-day convention (rows 4, 6 and 7 above move off the grid date).

### risk

Same flags. Prints the risk metrics for the settlement date and yield.

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli risk sample_bond.json
```

```text
Bond: (unnamed)
Settlement 2022-08-30  Yield 5.000%

Metric                    Value
------------------  -----------
Dirty price          100.619225
Macaulay (years)       2.255987
Modified duration      2.200963
dP/dy               -221.459193
Convexity              6.075703
DV01                   0.022146
Effective duration     2.200963
Elasticity            -0.110048
```

Exit code 0.

### batch

Same flags. `file` is a JSON array of batch items (see [DATA_FORMATS.md](DATA_FORMATS.md#batch-item)).

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli batch sample_batch.json
```

```text
#  ID         Face  Coupon  Maturity     Yield        Dirty        Clean  Status
-  ------  -------  ------  ----------  ------  -----------  -----------  ------
1  sample   100.00  5.000%  2025-01-15  5.000%   100.619225    99.994225  ok    
2  bond-b   100.00  4.000%  2026-03-15  4.500%    99.899652    98.732985  ok    
3  bond-c  1000.00  6.000%  2027-01-15  5.500%  1018.468219  1013.358329  ok    

Count: 3   Failures: 0   Total time: 0.0004 s
```

Exit code 0. A failing bond is reported in the Status column with its reason instead of aborting the batch.

### curve-price

Flags: positional `file`, `--format {table,json}`, `--curve` (required; `.csv` or `.json`), `--settlement`, `--interp {linear_zero,loglinear_df}`, `--spread` (decimal).

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli curve-price sample_bond.json --curve data/sample/curve.csv
```

```text
Bond: (unnamed)
Face 100.00  Coupon 5.000%  Freq 2  30/360
Settlement 2022-08-30  Interp linear_zero  Spread 0.000%

Cash flows:
#  Payment Date      Amount     Exp n
-  ------------  ----------  --------
1  2023-01-15      2.500000  0.750000
...
5  2025-01-15    102.500000  4.750000

Clean price:    103.812915
Dirty price:    104.437915
Accrued:        0.625000
Accrued (0.01): 0.62
Settlement amt: 104.44
```

Exit code 0. The curve file mixes units (`data/sample/curve.csv` has percent rows); the loader scales every rate to a decimal before interpolation.

### z-spread

Flags: positional `file`, `--format {table,json}`, `--curve` (required), `--settlement`, `--interp {linear_zero,loglinear_df}`, `--target-dirty` (required).

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli z-spread sample_bond.json --curve data/sample/curve.csv --target-dirty 104.4379148336468
```

```text
Solved z-spread: 0.000000%  [newton, 0 iters, residual 0.00e+00]
```

Exit code 0. The target above is the dirty price `curve-price` just produced, so the solved spread is zero.

### ingest

Flags: `--bonds`, `--quotes`, `--curve` (each `.csv` or `.json`), `--as-of` (required with `--quotes`), `--max-age-days` (default 5).

```bash
PYTHONPATH=src .venv/bin/python -m yubi_bond.cli ingest --bonds data/sample/bonds.csv --quotes data/sample/quotes.csv --curve data/sample/curve.csv --as-of 2026-12-15 --max-age-days 30
```

```text
bonds: data/sample/bonds.csv -> 4 rows
quotes: data/sample/quotes.csv -> 4 rows
curve: data/sample/curve.csv -> 4 rows
```

Exit code 0. Validation failures exit 2 with the typed error and a file/row coordinate, for example:

```text
error: quotes_stale.csv: row 2: quote 2020-01-01 is 2540 days old (max 30 relative to as-of 2026-12-15)
```

## See also

- [Architecture](ARCHITECTURE.md)
- [API](API.md)
- [Data formats](DATA_FORMATS.md)
- [Web app](WEBAPP.md)