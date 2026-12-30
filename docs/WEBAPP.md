# WEBAPP.md: Backend + Frontend spec (source of truth)

Place at `docs/WEBAPP.md`. Every decision here is FINAL. Do not reopen it.
If something below conflicts with the code or with CONVENTIONS.md, stop and
report the exact conflict; do not choose silently.

## 0. Working rules (same discipline as CONVENTIONS.md section 0, plus web rules)

1. Never compute dates, day counts or financial numbers by hand. Run Python.
2. One phase per session. Never print more than 60 lines of any command output
   (use head, tail, grep -n, sed -n ranges). Do not read whole files over 200
   lines.
3. Two attempts maximum per problem, then stop and report exact inputs.
4. DO NOT COMMIT. Leave all changes in the working tree and finish with
   `git status --short`. The project owner commits.
5. `make run`, the corpus, the recorded hashes and every existing test stay
   unchanged and green. Run `test_default_corpus_hash_unchanged` in every phase.
6. The web layer contains NO financial math. It calls the engine and formats
   results. The only arithmetic allowed in the frontend is pixel scaling for
   charts.
7. Append (never rewrite) an AI_AUDIT_LOG.md entry per phase, in the format of
   the most recent entry.
8. No file over ~300 lines; split modules instead.

## 1. Architecture

```text
src/yubi_bond/          core engine (unchanged, no web dependencies)
src/yubi_web/           new: FastAPI app, routes, schemas, static frontend
  app.py                app factory, middleware, static mount
  routes_*.py           one file per route group
  schemas.py            request/response models
  static/               index.html, app.css, js/ (ES modules, no build step)
tests/web/              new: backend, static-contract and smoke tests
requirements-web.txt    web-only dependencies, exact == pins
```

- Core stays dependency-light. Web dependencies live only in
  `requirements-web.txt`. Web tests start with `pytest.importorskip("fastapi")`
  so the core suite passes without them.
- Stack: Python 3.10 venv (as today), FastAPI + uvicorn + httpx (tests only).
  Verify the install, then pin every direct dependency with `==`.
- Frontend: plain HTML, CSS and ES modules. No npm, no bundler, no framework,
  no CDN, no web fonts, no external URL of any kind.
- Same-origin: FastAPI serves the frontend at `/` and the API under `/api`.
  No CORS.
- If `src/api/`, `docs/site/` or `docs/FEATURES.html` still exist untracked,
  Phase W0 inspects them. Do not reuse or delete them without the owner's word.

## 2. One spec format

The API request for a bond is the same JSON the CLI already accepts. Do not
invent a second format. If the spec parser (`_build_instrument` or similar) is
private to `cli.py`, move it unchanged into `src/yubi_bond/spec.py`, import it
from the CLI, and require all existing CLI tests to pass unchanged.

Optional field `rate_unit` in {"decimal", "percent", "bps"} (default "decimal")
applies to `coupon_rate` and `yield`, converted with the same exact Decimal
scaling as `marketdata_io`. This keeps unit math out of the frontend.

Loaders in `marketdata.py` must gain text-based entry points so uploads never
touch the filesystem: `parse_bonds_text`, `parse_quotes_text`,
`parse_curve_text` (content, fmt, source_name) that the existing file loaders
call. Behavior and error messages of the file loaders stay identical.

## 3. API contract

All bodies and responses are JSON. Numbers are JSON numbers; Decimal settlement
amounts are strings. NaN and infinity are never emitted.

| Method and path | Purpose |
|---|---|
| GET /api/health | `{"status":"ok"}` |
| GET /api/meta | registered day counts, calendars, yield conventions, instrument types, business-day conventions, frequencies, request limits, library versions |
| POST /api/price | bond + settlement + yield (+ optional ex_coupon_days, yield_convention, include_risk default true). Returns clean, dirty, accrued, rounded accrued and settlement amount (strings), w, flows[], risk{macaulay, modified, convexity, dv01, effective_duration, elasticity} |
| POST /api/yield | same inputs as the CLI `yield` subcommand; returns the solved yield in the requested convention |
| POST /api/schedule | bond -> periods[] (accrual start/end, payment date, year fraction, coupon, principal, remaining notional) |
| POST /api/price-yield-curve | bond + settlement + yield range (lo, hi, points <= 200) -> [{yield, dirty, clean}] computed server-side |
| POST /api/batch | list of bonds in the CLI batch item format (<= 10,000) -> rows (ok or failed with reason) + summary (count, failures, output SHA-256 using run.py's canonical serialization) |
| POST /api/corpus-run | {n <= 20,000 default 1,000, seed default 12345} -> generated corpus summary, the five run.py self-check results, SHA-256 |
| POST /api/curve-price | bond + settlement + curve nodes + interp + spread -> same shape as price |
| POST /api/z-spread | bond + settlement + curve nodes + interp + target_dirty |
| POST /api/ingest/validate | {kind: bonds/quotes/curve, format: csv/json, content: text, as_of, max_age_days} -> row counts, or the typed error with file/row coordinates |
| GET /api/bench | contents of out/bench.json if it exists, else 404 `not_run`. Never runs a benchmark |

Registries are read-only through the API: no endpoint registers or removes
anything.

## 4. Error contract

Every error body: `{"error": {"type": "<ClassName>", "message": "<one line>"}}`.

- Invalid input or failed validation (any YubiError, MarketDataError, pydantic
  validation, non-finite number, unknown registry name): HTTP 422.
- Valid input but the solver finds no solution (SolverError / failure result):
  HTTP 409.
- Body over the size limit: HTTP 413. Batch or corpus over its limit: 422.
- Unexpected exception: HTTP 500 with `{"error":{"type":"InternalError",
  "message":"internal error"}}`; the traceback goes to the server log only,
  never to the client.

## 5. Limits and security

- Bind to 127.0.0.1 by default. No authentication (local tool); state this in
  the README later.
- Max request body 5 MB, enforced before parsing. Batch <= 10,000 bonds.
  Corpus n <= 20,000. Upload content is text only.
- Reject NaN and Infinity anywhere in a JSON body.
- No endpoint accepts a filesystem path, and none writes files.
- No eval, exec, pickle or shell calls on request data.
- Response headers on every response: Content-Security-Policy
  `default-src 'self'`, X-Content-Type-Options `nosniff`, Referrer-Policy
  `no-referrer`. Because of CSP: no inline scripts, no inline style attributes,
  no inline event handlers in the frontend.
- Frontend never uses innerHTML with API or user text. Use textContent and
  createElement. Include a test with `<script>` in a bond id.
- Request handling is deterministic: the same request gives byte-identical
  response bodies. No timestamps, random values or request ids in bodies.
- Long-running endpoints (batch, corpus-run) use plain `def` handlers so they
  run in the threadpool and do not block the event loop.

## 6. Frontend

Single page with tabs, built from ES modules under `static/js/`: `api.js`,
`format.js`, `charts.js`, and one file per view. Light and dark mode through
CSS variables and `prefers-color-scheme`. Responsive down to 380 px.

Views:
1. **Pricer**: bond form (type, face, coupon + unit, frequency, day count,
   issue, maturity, calendar, business-day convention, EOM, amortization),
   settlement, yield + unit + convention, ex-coupon days. Shows clean/dirty/
   accrued, rounded settlement amount, risk metrics, cash-flow table, a cash-flow
   bar chart (SVG) and the price-yield curve (SVG).
2. **Yield solver**: target price in, yield out in a chosen convention, with the
   failure reason shown when there is no solution.
3. **Schedule**: periods table.
4. **Batch**: paste JSON, or "generate corpus" with n and seed. Shows summary
   (count, failures, SHA-256), the self-check results, a paged table (50 rows
   per page) and a failures list.
5. **Curves**: paste or upload a curve (CSV/JSON text), draw the zero curve and
   discount factors (SVG), price a bond on it, solve the Z-spread.
6. **Data ingest**: validate bonds/quotes/curve text and show counts or the typed
   error with its coordinates.
7. **Benchmarks**: render out/bench.json tables, or a "not run yet" message.
8. **About**: the day-count conventions and rules in CONVENTIONS.md in short
   form, plus the documented limits.

Behavior: labelled inputs, keyboard operable, buttons disabled while a request
is pending, error text shown next to the form (server message verbatim), a
"copy JSON" button on results, table captions, right-aligned tabular numbers.
Numbers are displayed exactly as the API returns them; formatting only (fixed
decimals), no recomputation.

## 7. Make targets

- `make web-deps`: install requirements-web.txt into .venv.
- `make web`: `.venv/bin/python -m uvicorn yubi_web.app:app --host 127.0.0.1
  --port 8000`.
- `make web-test`: run tests/web only.
- `make run`, `make test`, `make bench`, `make ingest` unchanged.

## 8. Tests (tests/web, all start with importorskip("fastapi"))

- Every endpoint: happy path, and the API numbers equal a direct engine call
  with exact equality.
- Error contract: each status code in section 4 is hit by a test.
- Limits: oversized body 413, batch over limit 422, NaN in body 422, unknown
  registry name 422.
- Security headers present on API and static responses; no endpoint writes files;
  registry endpoints cannot mutate.
- Determinism: same request twice gives byte-identical bodies.
- Static contract: index.html served; no `http://` or `https://` URL inside any
  static file; every `/api/...` string used in the JS exists in
  `app.openapi()` paths; every element id referenced by the JS exists in
  index.html; `node --check` on each JS file when node is available (skip
  otherwise).
- Smoke: start uvicorn in a subprocess on a free port bound to 127.0.0.1, GET /,
  GET /api/meta, POST /api/price, then stop it. Timeout 20 seconds.

## 9. Phases

| Phase | Content | Done when |
|---|---|---|
| W0 | Recon, no code: inspect leftovers, signatures, baseline | report accepted |
| W1 | spec.py refactor, text-based loaders, FastAPI skeleton, health, meta, price, yield, schedule, price-yield-curve | tests/web passes, core suite green |
| W2 | batch, corpus-run, curve-price, z-spread, ingest/validate, bench | same |
| W3 | frontend shell, Pricer, Yield, Schedule views | static-contract tests pass |
| W4 | Batch, Curves, Ingest, Benchmarks, About views and charts | same |
| W5 | hardening, make targets, smoke test, audit entry | all tests green |

## 10. Out of scope

Authentication, user accounts, a database, deployment, HTTPS, websockets,
background jobs, a JavaScript framework, and any change to engine behavior.

## 11. Addendum.

POST /api/corpus-bonds {n 1..20000 default 1000, seed default 12345,
amortizing_share 0..1 default 0.0, offset >= 0 default 0, limit 1..200 default 50}
regenerates the seeded corpus (stateless, nothing stored server-side) and returns
{total, offset, limit, rows}. Each row is the bond in the CLI batch item format
(including settlement and yield, so it can be sent unchanged to any other endpoint)
plus dirty, clean, accrued, and status ok or failed with a reason. Only the
requested page is priced, using the same code path as /api/batch.
POST /api/curve-price-batch: same corpus parameters except n <= 5000 default 1000,
plus curve nodes, interp and spread, offset and limit. Returns a summary over the
whole corpus (count, failures, SHA-256 of a canonical serialization) and the page
of rows with curve dirty, curve clean, accrued, the yield-priced dirty and their
difference.
GET /api/sample-curve returns {format, content} with the text of
data/sample/curve.csv, read from a fixed path inside the repository, never from the
request.

12. Addendum. (a) Every curve endpoint (discount-factors, curve-price, z-spread,
curve-price-batch) accepts EITHER `nodes` (existing) OR `curve_text` plus
`curve_format` (csv or json), parsed with parse_curve_text so unit tags are
honoured and errors carry row coordinates; both or neither gives 422. The
discount-factors response also returns `nodes`: the parsed nodes with zero rates
in decimal. If neither `tenors` nor a grid is given, discount-factors defaults to
100 evenly spaced points from 0 to the last node tenor. (b) curve-price-batch rows
gain `maturity_years` (ACT/365F from settlement to maturity, via the day-count
module) and `z_spread` (decimal), solved with solve_z_spread against the row's
yield-priced dirty price; a failed solve gives z_spread null plus a reason and
status failed. The response gains `summary` (z_spread: count, ok, failed, mean,
median, std, min, max, p05, p25, p75, p95; price difference: mean, median, min,
max), `histogram` (z_spread, 30 equal-width bins: edges and counts), `series`
(parallel arrays id, maturity_years, z_spread for ALL ok bonds in the corpus, not
only the page) and `buckets` (maturity ranges [0,2), [2,5), [5,10), [10,20), [20,
inf): count, mean, median, min, max z_spread). Percentiles use linear interpolation
(the numpy default). Existing fields are unchanged. All statistics are computed
server-side; the frontend never computes them.

13. Addendum (chart data). (a) curve-price-batch `series` gains parallel arrays of
the same length as `id`: ytm_eff (decimal; each ok bond's street yield converted
through the yields registry, effective_annual.from_street), coupon_rate (decimal),
day_count, type, face. If any already exist, leave them. (b) POST /api/price-surface:
bond spec + settlement (must be >= issue and < maturity, else 422) + yield_lo,
yield_hi (decimal, lo < hi), n_yield and n_time (each 2..60). Time axis: n_time dates
evenly spaced by day count from settlement to the day before maturity. Response:
yields[], dates[] (ISO), years_to_maturity[] (ACT/365F from each date to maturity),
clean[n_time][n_yield], dirty[n_time][n_yield], null cells where pricing fails, and
failed (count). Every cell is the engine's price() result. (c) curve-price gains
curve_flows: [{date, t_years, amount, df, pv}] computed by the same code that produces
the price (no duplicated formula); the sum of pv equals dirty. Existing fields are
unchanged.

14. Charts. Own renderer, no libraries, no external URL, CSP-safe.
Colours come from CSS classes and variables, never inline style attributes or
setAttribute('style'); element.style property assignment (CSSOM) is allowed for tooltip
positioning. Pure maths (ticks, scales, projection, hit-testing) lives in modules with no
DOM access and is tested with node. Each file under 300 lines. Respect
prefers-reduced-motion. Every chart has role=img, a title, a desc and a keyboard
alternative. Percent and bps labels (x100, x10,000) are display formatting, kept in
format.js with tests. Categorical palette: Okabe-Ito, with light and dark variants.

15. Addendum (H5a). (a) Every flow in POST /api/price gains an additive
`coupon` and `principal` pair, read off the schedule period that produced the
flow -- no new formula. The first flow's period is the one whose accrual_start
equals settle_flows' `prev` (schedule dates strictly increase, so it is unique),
shifted by one when the previous coupon was excluded (`in_ex`); the engine emits
exactly those period amounts, so `coupon + principal == amount` bit-exactly for
every flow of every bond (bullet and amortizing alike). Amounts themselves are
untouched -- the split is purely additive. The cash-flow chart stacks Coupon
under Principal with a legend that toggles each series and a "Hide principal"
button so the coupon bars stay readable; toggle state lives in a WeakMap keyed
by the container, never in the DOM. (b) Category axes thin their labels with
core.thinTicks (pure: keeps the first label, no two shown labels closer than
minGap, bounded count); date labels are locale-free "YYYY-MM" (a plain string
slice, no Date parsing), and when thinning would hide more than half the labels
they rotate -45deg through a CSS class -- rotation is styling, never geometry.
Tooltips show the full ISO date, the amount and the exponent (exact API values).
(c) The price-yield chart takes percent x ticks (format.js, 2 decimals), sets the
x domain to the data range, drops the area fill (area:false), and marks the
bond's current yield and price with a circle, dashed guide lines to both axes
and a "yield x%, price y" label; the crosshair tooltip is unchanged. (d) Result
display: prices, accrued and risk values show 6 fixed decimals and rates as
percent with 4; each element carries the full-precision API value in its title
attribute, and Copy JSON and form fields keep full precision. Duplicate chart
headings are gone -- the chart card owns its title. Clean/Dirty is a segmented
control (.sf-segmented) of aria-pressed buttons with a visible active state,
aligned with the inputs; the lo/hi yield inputs are labelled "(decimal)".