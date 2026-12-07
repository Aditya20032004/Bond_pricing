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
   **Decision:** engine package is `src/yubi_bond` (Makefile/Dockerfile reference
   `python -m src.yubi_bond.cli`). Flagging for confirmation; rename is trivial if a
   different name is preferred.
