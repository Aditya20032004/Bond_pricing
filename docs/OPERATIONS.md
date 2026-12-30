# Operations

[Back to README](../README.md) | [Documentation index](README.md)

Install, run, and maintain the project: requirements files, make targets, the web app, Docker, troubleshooting, and the security posture. Commands are repository-relative.

## Contents

- [Install](#install)
- [Requirements files](#requirements-files)
- [Make targets](#make-targets)
- [Run and report](#run-and-report)
- [Web app](#web-app)
- [Docker](#docker)
- [Troubleshooting](#troubleshooting)
- [Security posture](#security-posture)

## Install

Create an environment and install the runtime dependencies. The project targets Python 3.10 (`python_version = ">=3.10"` in `pyproject.toml`).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

`make venv` creates `.venv`; `make deps` installs the runtime and dev pins; `make web-deps` adds the web layer. The engine imports only the standard library, `numpy`, and `numba`.

## Requirements files

| file | role | contents |
|---|---|---|
| `requirements.txt` | runtime | numpy 2.2.6, numba 0.68.1, llvmlite 0.50.0 |
| `requirements-dev.txt` | tests and parity | pytest 9.2.0, hypothesis 6.168.5, quantlib 1.44 (test-only oracle) |
| `requirements-web.txt` | web layer | fastapi 0.162.5, uvicorn 0.54.0, httpx 0.29.0 |

Runtime imports need only `requirements.txt`. QuantLib is a test-only oracle; the engine never imports it at runtime. `tests/test_requirements.py` checks the pins against installed distributions.

## Make targets

| target | effect |
|---|---|
| `make venv` | create `.venv` (Python 3.10+) |
| `make deps` | install runtime + dev pins into `.venv` |
| `make run` | `python -m yubi_bond.run`; price every bond and write `out/report.json`, `out/report.csv`, `out/run.txt` |
| `make report` | `python -m yubi_bond.report`; write the self-contained `out/report.html` |
| `make test` | `pytest tests/ -q` (includes `tests/web`) |
| `make ingest` | validate `data/sample/*.csv` with a fixed `--as-of 2026-12-15 --max-age-days 30` |
| `make bench` | run `bench/run_bench.py`; writes `out/bench.json` + `out/bench.md` |
| `make web-deps` | add the web layer (`requirements-web.txt`) via pip or uv |
| `make web` | serve the app on 127.0.0.1:8000 |
| `make web-test` | run `tests/web` only (skips without fastapi) |
| `make clean` | remove `.venv`, caches and `out/` |

`make run` never runs the benchmark, so recorded run hashes stay unchanged across bench runs. The documentation checker (`make docs-check`, `tools/check_docs.py`) and `tests/test_docs.py` are added with the R3 tooling per DOCS_SPEC §7–8; they are not in the Makefile yet.

## Run and report

```bash
make run          # full pipeline -> out/report.{json,csv} + out/run.txt
make report       # render the self-contained out/report.html
make ingest       # validate data/sample/*.csv against --as-of 2026-12-15
```

`run.py` enforces five self-checks on every run: dirty == clean + accrued; accrued within [0, coupon]; price decreases at +1 bp; yield round trip on a seeded sample of 1,000 bonds; identical runs giving the same hash. Exit code is 0 only when every check passes. See [VALIDATION.md](VALIDATION.md) for the invariant mapping.

## Web app

```bash
make web-deps
make web          # http://127.0.0.1:8000
```

The app serves a single-page UI over the `/api/v1` router and is bound to loopback only. The eight navigation views are Pricer, Yield solver, Schedule, Batch, Curves, Data ingest, Benchmarks, About; each is described with its screenshot and endpoint in [WEB_UI.md](WEB_UI.md). The static mount is skipped when the directory is missing and served with `html=True` when present.

## Docker

The image is a two-stage build: stage 1 installs `requirements.txt` into a venv; stage 2 copies the venv and the package into `python:3.10-slim`, drops to a non-root user, binds loopback only, and runs the pricing command.

```bash
docker build -t yubi-bond .
docker run --rm yubi-bond                     # full pipeline -> report.json
docker run --rm -p 127.0.0.1:8000:8000 yubi-bond serve   # web UI
```

Docker was not built on the development machine; `tests/test_dockerfile.py` simulates the image contents by parsing the Dockerfile and running the CMD with the venv interpreter, so pip-layer behaviour is not exercised here. The image contains neither `requirements-dev.txt` nor `requirements-web.txt`.

## Troubleshooting

| symptom | cause and fix |
|---|---|
| `ImportError` for fastapi or pydantic_core | the web layer is not installed or the venv is broken; run `make web-deps`, or rebuild `.venv` |
| QuantLib parity tests skip | `quantlib` is not installed; the oracle is test-only via `importorskip`, so skips are expected, not failures |
| `numba` fails to compile on a new platform | the kernel falls back to the scalar path; fast == scalar still holds because the fallback returns the reference directly |
| Docker build fails | Docker is not required for development; use `make run`. The image was never built here |
| `make ingest` exits nonzero | a CSV row failed validation against the as-of date; check `error.details` for the offending row |

## Security posture

The web app is a local tool, not for deployment. It binds 127.0.0.1 and has no authentication: no auth endpoints, no middleware, no cookies, no sessions, no CSRF tokens. Every response carries exactly three security headers — `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` — and there is no `X-Frame-Options`. POST bodies are capped at 5 MiB (`MAX_BODY_BYTES = 5 * 1024 * 1024`), batches at 10,000 bonds, and corpus generation at 20,000 bonds. Do not expose this service beyond loopback.

## See also

- [CLI.md](CLI.md) — the subcommands behind the make targets.
- [WEBAPP.md](WEBAPP.md) — the full web contract and security notes.
- [API.md](API.md) — endpoint routes, limits, and the error envelope.
- [VALIDATION.md](VALIDATION.md) — what `make test` proves.