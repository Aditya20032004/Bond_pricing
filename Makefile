# High-Precision Bond Pricing Engine
# One command on host:  make run   -> build env + batch price + report
# One command in docker: docker run bond-engine  (see Dockerfile)

VENV := .venv
PY   := $(VENV)/bin/python
# yubi_bond lives in src/ and is not pip-installed; put it on the path so
# `python -m yubi_bond.cli` / `python -m yubi_bond.report` resolve.
export PYTHONPATH := $(CURDIR)/src

.PHONY: venv deps run report test clean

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

deps: venv
	@if test -x $(VENV)/bin/pip; then \
		$(PY) -m pip install --quiet -r requirements.txt; \
	elif command -v uv >/dev/null 2>&1; then \
		uv pip install --quiet --python $(PY) -r requirements.txt; \
	else \
		echo "ERROR: no pip in $(VENV) and no uv on PATH" >&2; exit 1; \
	fi

# make run: build the sample batch, run the pricing, generate the report.
# The report step is timed: elapsed seconds print to the terminal and are
# written to out/timing.json (never placed in the HTML, never hashed).
run: venv deps
	@echo "== batch pricing (sample batch) =="
	$(PY) -m yubi_bond.cli batch sample_batch.json
	@echo "== pricing (sample bond) =="
	$(PY) -m yubi_bond.cli price sample_bond.json
	@echo "== report (timed) =="
	$(PY) -m yubi_bond.report --timed

# make report: write the self-contained out/report.html
report: venv deps
	$(PY) -m yubi_bond.report

test: venv deps
	$(PY) -m pytest tests/ -q

clean:
	rm -rf $(VENV) .pytest_cache .hypothesis out