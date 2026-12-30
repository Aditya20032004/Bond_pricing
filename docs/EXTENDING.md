# Extending

[Back to README](../README.md) | [Documentation index](README.md)

How to add a day count, calendar, yield convention, instrument type, API endpoint, or web view. Every engine extension follows the same register / unregister / get / list pattern; every example below was executed in this phase and cleans up after itself.

## Contents

- [How extensions work](#how-extensions-work)
- [Add a day count](#add-a-day-count)
- [Add a calendar](#add-a-calendar)
- [Add a yield convention](#add-a-yield-convention)
- [Add an instrument type](#add-an-instrument-type)
- [Add an API endpoint](#add-an-api-endpoint)
- [Add a web view](#add-a-web-view)
- [Registry cleanup rules](#registry-cleanup-rules)

## How extensions work

Each registry exposes four functions: `register`, `unregister`, `get`, and `list_*`. `register` validates the type and name, rejects a redefinition of an existing name, and refuses built-ins. `get` returns the registered object or raises `KeyError`. Built-in names that cannot be unregistered are listed in CONVENTIONS §7. Every example wraps registration in `try` / `finally` so the registry returns to its prior state even if the body fails; `tests/test_docs.py` relies on this for isolation.

## Add a day count

Subclass `DayCount`, implement `year_fraction(d1, d2, **ctx)`, then register an instance. The example defines ACT/364 (actual days over a 364-day denominator) and prices nothing — it only checks the year fraction.

```python
# doc-run
from datetime import date
from yubi_bond.daycount import DayCount, register, unregister, get, actual_days

class Act364(DayCount):
    name = "ACT/364"
    def year_fraction(self, d1, d2, **ctx):
        return actual_days(d1, d2) / 364.0

register(Act364())
try:
    yf = get("ACT/364").year_fraction(date(2021, 1, 1), date(2022, 1, 1))
    print("ACT/364 year fraction 2021-01-01 -> 2022-01-01:", yf)
finally:
    unregister("ACT/364")
```

Output:

```text
ACT/364 year fraction 2021-01-01 -> 2022-01-01: 1.0027472527472527
```

2021 is not a leap year, so `actual_days` returns 365 and 365 / 364 gives the value above. The day count is now selectable by name in `Instrument.day_count`, schedules, pricing, and the web forms.

## Add a calendar

A `Calendar` is a frozen dataclass with `name` and `holiday_fn(d) -> bool`. Weekends are always off; the function adds holidays. Register it, then adjust a date under a convention.

```python
# doc-run
from datetime import date
from yubi_bond.calendars import (
    Calendar, register_calendar, unregister_calendar, get_calendar, FOLLOWING,
)

def only_dec25(d):
    return d.month == 12 and d.day == 25

register_calendar(Calendar(name="dec25", holiday_fn=only_dec25))
try:
    adjusted = get_calendar("dec25").adjust(date(2024, 12, 25), FOLLOWING)
    print("2024-12-25 Following ->", adjusted)
finally:
    unregister_calendar("dec25")
```

Output:

```text
2024-12-25 Following -> 2024-12-26
```

2024-12-25 is a Wednesday holiday under `only_dec25`; Following moves to the next business day, Thursday 2024-12-26. The four conventions are `Unadjusted`, `Following`, `Preceding`, `Modified Following` (CONVENTIONS §3).

## Add a yield convention

Subclass `YieldConvention` and implement both `to_street(y, f)` and `from_street(y_s, f)` as exact inverses, per the contract in CONVENTIONS §4. The example registers a convention that quotes half the street annual yield, so a 10.5% quote under it prices identically to street at 5.25%.

```python
# doc-run
from datetime import date
from yubi_bond.yields import YieldConvention, register, unregister
from yubi_bond.model import Instrument
from yubi_bond.pricing import price

class ScaledDemo(YieldConvention):
    name = "scaled_demo"
    def to_street(self, y, f):
        return y * 0.5
    def from_street(self, y_s, f):
        return y_s * 2.0

register(ScaledDemo())
try:
    inst = Instrument(face=100.0, coupon_rate=0.05, issue_date=date(2024, 1, 1),
                      maturity_date=date(2029, 1, 1), frequency=2)
    settle = date(2024, 7, 1)
    custom = price(inst, settle, 0.105, yield_convention="scaled_demo").dirty
    street = price(inst, settle, 0.0525).dirty
    print("scaled_demo @ 10.5% dirty:", custom)
    print("street @ 5.25% dirty:     ", street)
    print("equal:", custom == street)
finally:
    unregister("scaled_demo")
```

Output:

```text
scaled_demo @ 10.5% dirty: 99.009491568123
street @ 5.25% dirty:      99.009491568123
equal: True
```

`to_street(0.105) = 0.0525`, so the custom quote and the street quote reach the same periodic yield and the same dirty price. The convention is now selectable in `Instrument.yield_convention` and in `solve_yield`.

## Add an instrument type

Register a factory that takes keyword arguments and returns an `Instrument`. The example registers a `par_step` type whose factory fixes amortization to `bullet`.

```python
# doc-run
from datetime import date
from yubi_bond import instruments
from yubi_bond.model import Instrument

def par_step_factory(**params):
    return Instrument(amortization="bullet", **params)

instruments.register("par_step", par_step_factory)
try:
    print("par_step listed:", "par_step" in instruments.list_instrument_types())
    inst = instruments.get("par_step")(
        face=100.0, coupon_rate=0.05, issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1))
    print("built via factory: amortization =", inst.amortization)
finally:
    instruments.unregister("par_step")
```

Output:

```text
par_step listed: True
built via factory: amortization = bullet
```

Built-in types are `fixed_rate`, `zero_coupon`, `amortizing_equal`, `amortizing_custom` (CONVENTIONS §5). A new type is validated by `Instrument.__post_init__` and priced by the existing schedule and present-value code, so it needs no engine change.

## Add an API endpoint

Endpoints live in `src/yubi_web/routes_core.py` and use a Pydantic request schema from `src/yubi_web/schemas.py`. The pattern: define a schema with field limits, register a route under the `/api/v1` router, and call into the engine. This section is illustrative; it is not a `# doc-run` example because it needs fastapi, which is not importable on this machine.

```python
# illustrative — requires fastapi; not executed here
from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter()

class ScaleRequest(BaseModel):
    face: float = Field(gt=0, le=1e9)
    factor: float = Field(gt=0)

@router.post("/api/v1/demo/scale")
def demo_scale(req: ScaleRequest):
    return {"scaled": req.face * req.factor}
```

Body size is capped at 5 MiB (`MAX_BODY_BYTES = 5 * 1024 * 1024`), batches at `MAX_BATCH_BONDS = 10000`, and corpus generation at `MAX_CORPUS_N = 20000` (WEBAPP.md §6). Errors follow the envelope contract in [API.md](API.md): `error.code`, `error.message`, optional `error.details`.

## Add a web view

Views are ES modules under `src/yubi_web/static/js/`, registered in the module table keyed by the navigation `data-view` attribute (`pricer`, `yield`, `schedule`, `batch`, `curves`, `ingest`, `bench`, `about`). A new view renders its panel and calls existing endpoints via the shared `api()` helper. This section is illustrative; a browser is not available here.

```javascript
// illustrative — a new data-view="demo" module; not executed here
export function mount(root) {
  root.innerHTML = '<button id="go">Scale</button><pre id="out"></pre>';
  root.querySelector('#go').onclick = async () => {
    const r = await api('/api/v1/demo/scale', { face: 100, factor: 2 });
    root.querySelector('#out').textContent = JSON.stringify(r, null, 2);
  };
}
```

Add the module to the view table and a matching `<button data-view="demo">` in the navigation; the shell mounts it on click. The static mount is skipped when the directory is missing and served with `html=True` when present (WEBAPP.md §4).

## Registry cleanup rules

- Wrap every registration in `try` / `finally` and call the matching `unregister` in `finally`.
- Never unregister a built-in; `unregister` refuses built-ins and raises on unknown names.
- Do not redefine an existing name; `register` rejects it, which protects the engine's own definitions.
- The registry is process-global; examples that leak a registration can change later tests, so `tests/test_docs.py` runs each fence in isolation and re-checks cleanup.

## See also

- [CONVENTIONS.md](CONVENTIONS.md) — the registry rules, built-in names, and the yield contract.
- [API.md](API.md) — the endpoint envelope and limits.
- [WEBAPP.md](WEBAPP.md) — the web app contract and view shell.
- [VALIDATION.md](VALIDATION.md) — the tests that guard each extension point.