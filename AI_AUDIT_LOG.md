# AI Audit Log

Format: date | what | diagnosis | fix/decision.

## 2026-12-07 — Step 0: environment and scaffold

1. **What:** `~/projject` and its venv did not exist; system Python is 3.14.9 only.
   **Diagnosis:** fresh host; the specified "final" environment was not yet materialized.
   **Fix:** created project root and a CPython 3.10.22 venv (`uv venv --python 3.10`);
   installed and import-verified numpy/numba/pytest/hypothesis/QuantLib; pinned all
   14 packages (incl. transitive) with `==` in requirements.txt.

2. **What:** docker is not installed on this host.
   **Diagnosis:** no docker CLI available locally.
   **Decision:** Dockerfile delivered (FROM `python:3.10.22-slim`, tag verified live on
   Docker Hub, HTTP 200) but `docker run` cannot be verified here; `make run` is the
   path verified on this host.

3. **What:** Assumed legacy QuantLib API (`QuantLib.DayCount` enum).
   **Error:** `ImportError: cannot import name 'DayCount' from 'QuantLib'`.
   **Diagnosis:** installed `quantlib==1.44` is the modern binding: day-count classes are
   top-level (`ql.Actual360`, `ql.Thirty360`, `ql.ActualActual`, ...); variants are
   class-level enum members (`Thirty360.BondBasis/EurobondBasis/ISDA`, `ActualActual.ISDA/ISMA/...`);
   `Date.yearFraction` does NOT exist — use `dayCounter.yearFraction(d1, d2)`;
   actual calendar days via `ql.daysBetween(d1, d2)`.
   **Fix:** verified mapping against installed enum names; see README parity table.

4. **What:** QuantLib's ACT/ACT (ISMA) — its "ICMA" — does not match the spec's reference-period ICMA.
   **Evidence:** 2020-12-31 -> 2021-01-31: QuantLib ISMA = 0.08333333333333333;
   spec reference (1/366 + 30/365) = 0.08492402125907628.
   **Decision:** per final definitions, ICMA (reference period) and 30E/360 ISDA
   (termination date) have no exact QuantLib equivalent -> parity tests use
   hand-computed references for those two. ACT/ACT ISDA matches QuantLib ISDA exactly
   (verified 0.08492402125907628 = 1/366 + 30/365), so it gets a direct QuantLib parity test.

5. **What:** Package name not specified in the brief.
   **Decision:** engine lives in `src/` with flat module names (`daycount`, `calendars`,
   ...); `PYTHONPATH=src` in Makefile/pyproject/Dockerfile, entry `python -m cli`.
   (Originally scaffolded as `src/yubi_bond/` package; flattened on 2026-12-08 per
   phase messages specifying `src/<module>.py` paths.)

## 2026-12-08 — Phase 1: day counts + calendar

6. **What:** 8 tests failed on first run (5 day-count, 3 calendar).
   **Diagnosis:** all 8 were wrong *test expectations*, not engine bugs:
   (a) `actual_days(d1, d2) = (d2 - d1).days`, so d1 > d2 is negative — I wrote
   `-365` for 2021-01-01 -> 2020-01-01 (actual: `-366`; 2020 is a leap year).
   (b) 30/360 spans: for Dec -> Jan, 360*(Y2-Y1) + 30*(M2-M1) = 360 - 330 = +30,
   so the fractions are 30/360 (Dec 31 2019 -> Jan 31 2020) and 32/360
   (Dec 29 2019 -> Jan 31 2020, D2 stays 31 since adj D1 < 30); Eurobond gives
   31/360 and 30/360 for the same pairs. I had written 390/360, 420/360, 391/360 —
   an extra 360 from sign confusion on 30*(M2-M1) when M2 < M1.
   (c) `test_preceding`/`test_following`: Jan 5 2024 is a Friday, Jan 8 2024 a
   Monday — both business days; I had treated both as weekend.
   (d) `test_preceding_over_holiday_run`: Dec 31 2023 is a Monday and NOT in the
   TEST calendar, so Jan 3 2024 (Wed, holiday) -> Jan 2 (hol) -> Jan 1 (hol) ->
   Dec 31 2023 (Mon, business day) is the answer, not Dec 29 2023.
   (e) ICMA reference period: 2020-01-01 -> 2020-04-01 is 91 days (2020 leap year),
   not 90 — reference moved to 2021 (90 days); added a leap-year reference case.
   (f) Hypothesis bound `v < 2.0` was arbitrary and wrong: a 30/360 fraction can
   exceed actual/360 by up to ~31 days; replaced with span-relative bounds
   (ACT families: v <= days/350; 30/360 families: v <= (days+31)/360).
   **Fix:** rewrote the 8 tests with hand-computed values (arithmetic shown in the
   test bodies). No engine code changed. A QuantLib spot-probe was blocked (command
   timed out without approval) — hand computation stands in; phase 1a adds the
   dense-grid QuantLib parity test as the cross-check.

7. **What:** Dockerfile CMD pointed at `src.yubi_bond.cli` while the Makefile used
   `yubi_bond.cli` with `PYTHONPATH=src`; the container would fail because
   `yubi_bond` is not importable from `/app`.
   **Fix:** unified on the flat `src/` layout; Dockerfile sets `PYTHONPATH=/app/src`
   and CMD `python -m cli`; pyproject.toml is copied into the image so `pytest`
   inside the container reads `pythonpath = ["src"]`.
