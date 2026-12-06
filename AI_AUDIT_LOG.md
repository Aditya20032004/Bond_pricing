# AI Audit Log

Running log of every bug, wrong assumption, or design mistake made during
build, with diagnosis and fix. Dates are IST (UTC+05:30).

## 2026-12-06 — Python version conflict (spec 3.12 vs requested 3.9/3.10)
- Wrong assumption: initial plan assumed the default stack (Python 3.12) would
  be available. Probe of the host showed only Python 3.14.9 present
  (`python3 --version`); 3.9/3.10/3.11/3.12 all absent.
- Diagnosis: `command -v` sweep over candidate interpreters.
- Fix: user directive takes precedence over the spec default; uv fetched a
  standalone CPython 3.10.22 and the venv is pinned to it
  (`uv venv --python 3.10`). All dependencies resolved and import-verified
  under 3.10 (numpy 2.2.6, numba 0.68.1, llvmlite 0.50.0, pytest 9.2.0,
  hypothesis 6.168.5, quantlib-python 1.18 → QuantLib 1.44).
- Status: resolved. Docker base image will be pinned to python:3.10-slim.

## 2026-12-06 — Docker absent on dev host
- Observation: `command -v docker` → not found. The spec allows `make run`
  OR `docker run`; with docker unavailable locally, `make run` is the
  verifiable one-command path. The Dockerfile will still be shipped (pinned)
  but cannot be smoke-tested on this host — flagged in README/SUBMISSION.
- Status: open (environmental, not a code bug).

## 2026-12-06 — QuantLib binding version newer than typical docs
- Observation: pip resolved quantlib-python 1.18, whose wheel binds
  QuantLib 1.44 (newer than the 1.3x line most reference material covers).
- Mitigation: per protocol, no API signature will be assumed from memory —
  every QuantLib call in tests will be verified against the installed
  library (inspect/signatures) before use.
- Status: open until Phase 13 parity tests pass.
