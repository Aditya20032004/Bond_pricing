# High-Precision Bond Pricing Engine
# One command on host:  make run   -> build env + corpus pipeline + report
# One command in docker: docker run bond-engine  (see Dockerfile)

VENV := .venv
PY   := $(VENV)/bin/python
# yubi_bond lives in src/ and is not pip-installed; put it on the path so
# `python -m yubi_bond.cli` / `python -m yubi_bond.report` resolve.
export PYTHONPATH := $(CURDIR)/src

.PHONY: venv deps run report test bench ingest web-deps web web-test docs-check clean

venv:
	@if test -x $(PY); then \
		echo "venv present: $$($(PY) --version 2>&1)"; \
	elif command -v python3.10 >/dev/null 2>&1; then \
		python3.10 -m venv $(VENV); \
	elif command -v uv >/dev/null 2>&1; then \
		uv venv --python 3.10 $(VENV); \
	else \
		echo "ERROR: need python3.10 or uv on PATH" >&2; exit 1; \
	fi

# make deps: dev/test environment -- runtime pins plus pytest/hypothesis and
# the QuantLib oracle, from requirements-dev.txt. The Dockerfile installs
# requirements.txt (runtime only).
deps: venv
	@if test -x $(VENV)/bin/pip; then \
		$(PY) -m pip install --quiet -r requirements-dev.txt; \
	elif command -v uv >/dev/null 2>&1; then \
		uv pip install --quiet --python $(PY) -r requirements-dev.txt; \
	else \
		echo "ERROR: no pip in $(VENV) and no uv on PATH" >&2; exit 1; \
	fi

# make run: PHASE 6a end-to-end pipeline on the generated corpus, in order:
# generate -> price the whole batch (numpy fast path if present, else scalar)
# -> five self-checks -> out/report.html + out/timing.json -> summary.
# Any self-check failure prints the first 5 failing bond IDs and exits 1.
# Timing lives only in the terminal and out/timing.json, never in the HTML.
run: venv deps
	$(PY) -m yubi_bond.run

# make report: write the self-contained out/report.html
report: venv deps
	$(PY) -m yubi_bond.report

test: venv deps
	$(PY) -m pytest tests/ -q

# make ingest: PHASE 5d market-data validation on the hand-written sample files.
# Fixed --as-of keeps the run deterministic — the loaders never read the clock.
ingest: venv deps
	$(PY) -m yubi_bond.cli ingest --bonds data/sample/bonds.csv --quotes data/sample/quotes.csv --curve data/sample/curve.csv --as-of 2026-12-15 --max-age-days 30

# make bench: PHASE 6 benchmarks — array kernel throughput,
# end-to-end pipeline split, scalar latency, per-bond scaling.
# Writes out/bench.json + out/bench.md. `make run` never runs
# the benchmark (separate target).
bench: venv deps
	$(PY) bench/run_bench.py

# make web-deps: install the web-only dependencies into .venv (WEBAPP.md section 7).
web-deps: venv
	@if test -x $(VENV)/bin/pip; then \
		$(PY) -m pip install --quiet -r requirements-web.txt; \
	elif command -v uv >/dev/null 2>&1; then \
		uv pip install --quiet --python $(PY) -r requirements-web.txt; \
	else \
		echo "ERROR: no pip in $(VENV) and no uv on PATH" >&2; exit 1; \
	fi

# make web: serve the frontend at / and the API under /api on 127.0.0.1:8000
# (no auth — local tool, WEBAPP.md section 5).
web: venv deps web-deps
	$(PY) -m uvicorn yubi_web.app:app --host 127.0.0.1 --port 8000

# make web-test: run tests/web only.  Every web test starts with
# importorskip("fastapi"), so the core suite passes without web deps.
web-test: venv deps web-deps
	$(PY) -m pytest tests/web -q

# make docs-check: validate the documentation set (tools/check_docs.py --strict).
# Standard library only; exits 1 and prints every problem if a check fails.
docs-check: venv
	$(PY) tools/check_docs.py --strict

clean:
	rm -rf $(VENV) .pytest_cache .hypothesis out