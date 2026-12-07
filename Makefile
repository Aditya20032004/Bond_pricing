# High-Precision Bond Pricing Engine
# One command on host:  make run   -> build env + run engine on sample data
# One command in docker: docker run bond-engine  (see Dockerfile)

VENV := .venv
PY   := $(VENV)/bin/python

.PHONY: venv deps run test clean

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

run: venv deps
	$(PY) -m src.yubi_bond.cli

test: venv deps
	$(PY) -m pytest tests/ -q

clean:
	rm -rf $(VENV) .pytest_cache .hypothesis
