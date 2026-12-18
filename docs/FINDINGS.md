# FINDINGS.md — Step 2d: QuantLib parity findings (AI_AUDIT_LOG.md entries 21–28)

From AI_AUDIT_LOG.md entries 21–28 only; one bullet per finding (found / verified / decision). No code changed.

- **Termination-aware 30E/360 ISDA oracle (entry 21).** Found: plain
  `ql.Thirty360(Thirty360.ISDA)` has no termination exception and does not match our
  30E/360 ISDA; the termination-aware `ql.Thirty360(Thirty360.ISDA,
  ql.Date(maturity.day, maturity.month, maturity.year))` matches exactly. Verified:
  owner-verified finding, adopted as-is (not re-verified in this step). Decision:
  supersedes CONVENTIONS §1.2's "no direct QuantLib equivalent" note for 30E/360 ISDA —
  use this constructor as the parity oracle; CONVENTIONS.md itself is final, unedited.

- **Per-period rates needed for QL coupons (entries 22–24).** Found: annual-rate
  semantics break cash-flow parity because QL pays `rate * face * yf_i` while ours is
  flat `notional * rate / f`; they agree only when every yf_i = 1/f. Verified:
  `tests/test_ql_parity_scale.py` FAILED (exit 1): overall max_abs_err 1.997e+00 over
  737,315 flows (ACT/360 1.997e+00, ACT/365F 7.924e-01, ACT/ACT ISDA 7.944e-01,
  30E/360 ISDA 5.312e-01; 30/360 family passes at 2.274e-13); worst case bond-09234
  reproduced field-by-field. Decision (owner correction, supersedes "annual rates"):
  per-period rates `rate_i = coupon_rate / (f * yf_i)`, yf_i from our own day-count
  module (same ctx build_schedule supplies, termination = maturity; QL's counter never
  used for yf_i). Corrected rerun PASSED first attempt: max 2.274e-13, all six day counts.

- **QL prices per 100; cash-flow amounts currency-scale (entries 26, 28).** Found: QL
  pricing methods quote per 100 of face while `cashflows()` amounts are currency-scale
  (face-1000 bond → coupon ~25.0, redemption 1000.0; QL accrued 0.625 vs our 6.25).
  Verified: scale probe — QL dirty ≈ 100.619 for face 1000 and face 100 (ratios 10.0/1.0)
  confirms `price * 100 / face`; a run subtracting per-100 QL accrued from the
  currency-scale oracle before normalizing failed clean@y* at ~6.5 (bond-07736/07791).
  Decision: normalize `price * 100 / face`; normalize the manual oracle FIRST, compare.

- **`cashflows()` not filtered by evaluation date (entry 28).** Found: `bond.cashflows()`
  returns the whole schedule regardless of evaluation date. Verified: `dir(bond)` probe
  confirmed method names (cashflows / cf.date / cf.amount; counter exposes yearFraction).
  Decision: manual oracle filters `cf.date() > settle` itself; with issue day ≤ 28 a
  day-31 settlement can never equal a coupon date, so strict-after has no boundary case.

- **30/360 day-31 settlement divergence; two-group oracle method (entries 26–28).**
  Found: QL's yield-based pricing helpers apply the UNADJUSTED D1=31 in the discount
  exponent under BondBasis (dirty = ours(normalized) × (1+y/f)^(f/360)) — a QL-side quirk,
  not an engine or test bug. Verified: failure class is exactly {30/360 AND settle DOM
  = 31}: 38/1,667 bonds, max err 3.337e-02; every other 30/360 bucket ≤ 3.695e-12; all
  30E/360 pass incl. day-31 (≤ 3.226e-12); accrued unaffected (coupon dates ≤ 28). Probe
  regenerated the corpus via the test module's own generator (`T._make_bond`, `T.SEED`);
  corpus[7406] matches bond-07406 exactly; QL's Thirty360(BondBasis) counter agrees with
  our engine at 1e-12 on day-31 pairs (`tests/test_daycount_parity.py`); predicted worst
  case P·ln(1+y/f)·f/360 ≈ 0.0334 matches observed 3.337e-02. Decision (owner, final —
  two-group rule): settle day ≠ 31 compares dirty and clean@y* directly against QL
  bond.dirtyPrice/cleanPrice; settle day == 31 compares against a manual oracle (QL
  cashflows discounted CF·(1+y/f)^(−f·yf), yf from the QL counter's yearFraction of
  (settlement, cf date)); accrued direct in both groups; yield via round trip only (QL
  bondYield never called). PASS: all group max ≤ 1e-8 (day-31 dirty 1.961e-12), solver failures 0.

- **Parity scope (entries 22, 25, 26, 28).** Cash flows: 10,000 seeded bullet bonds
  (seed 20261217; issue day ≤ 28; maturity = issue + n whole coupon steps, no stubs or
  month-end clamping; day counts cycled i % 6; settle strictly between issue and
  maturity), tol 1e-12, no exclusions, all six day counts — max 2.274e-13 / 737,315 flows.
  Prices (dirty/accrued/clean@y*): owner-scoped to 30/360 + 30E/360 only (3,334 bonds;
  day≠31/day=31 groups: 1629+38 and 1636+31), tol 1e-8 after per-100 normalization.

## Calendar rules (Step 1b-2, entries 44–49)

- **US and TARGET settlement calendars.** Registered in
  src/yubi_bond/calendars.py through the unchanged Calendar protocol; rule
  primitives in src/yubi_bond/holiday_rules.py (stdlib only): Gauss Gregorian
  Easter computus (verified against QuantLib TARGET for every year
  2002–2199), nth/last-weekday helpers, US weekend-observation rule
  (Sat → prev Fri, Sun → next Mon, crossing month/year boundaries). "US" =
  federal-holiday settlement calendar matching ql.UnitedStates(Settlement) —
  chosen over FederalReserve because QL's FederalReserve omits Saturday→Friday
  moves; Juneteenth observed from 2022 (QL gate). "TARGET" = euro settlement
  calendar matching ql.TARGET(): New Year, Good Friday, Easter Monday, May 1,
  Dec 25/26, no observation. Coverage 2002–2200; outside raises
  CalendarCoverageError. QuantLib parity: 21,550 dates per calendar
  (2002-01-01..2060-12-31), 0 mismatches both — first attempt.