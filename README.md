# yubi-challenge

yubi-challenge is a high-precision bond pricing engine with a command-line interface, a REST API, and a local web app. It prices fixed-income instruments, bootstraps zero curves, and runs a deterministic validation pipeline over a generated corpus.

![Pricer view showing the pricing form, result block, and risk metrics for bond-00003](docs/images/01-pricer.png)

*The Pricer view — the main pricing screen of the web app.*

## Highlights

- Fixed-income instruments with coupon schedules and amortization ([Instruments and schedules](docs/FEATURES.md#instruments-and-schedules)).
- Six day-count conventions and several yield conventions ([Instruments and schedules](docs/FEATURES.md#instruments-and-schedules)).
- Dirty and clean price, accrued interest, and yield solving ([Pricing, yields and risk](docs/FEATURES.md#pricing-yields-and-risk)).
- Risk metrics including duration, convexity, and sensitivities ([Pricing, yields and risk](docs/FEATURES.md#pricing-yields-and-risk)).
- Zero-curve bootstrapping from market-data curves ([Curves and market data](docs/FEATURES.md#curves-and-market-data)).
- Z-spread and curve analytics across a bond batch ([Curves and market data](docs/FEATURES.md#curves-and-market-data)).
- One deterministic engine exposed through the CLI, the REST API, and the web app ([Engine surfaces](docs/FEATURES.md#engine-surfaces)).

## Quick start

Every command runs from the repository root. Times were measured on the development machine during this documentation pass. Full instructions are in [docs/OPERATIONS.md](docs/OPERATIONS.md).

| Command | What it does | Measured time |
|---|---|---|
| `make run` | Build the environment, run the corpus pipeline and five self-checks, write out/report.html | ~13.6 s |
| `make test` | Run the pytest suite (unit and property-based tests) | ~2.4 min, 818 tests |
| `make web-deps` | Install the web-only dependencies into .venv | ~0.5 s when already installed |
| `make web` | Serve the frontend at / and the API under /api on 127.0.0.1:8000 | GET / returns 200 after ~1.9 s |
| `make ingest` | Validate the hand-written sample market-data files | ~0.6 s |
| `make bench` | Run the benchmarks and write out/bench.json | not re-run here; see docs/BENCHMARKS.md |

## Gallery

Each thumbnail links to the full image, and each caption links to the web UI documentation.

| | | |
|---|---|---|
| [![Pricer view](docs/images/01-pricer.png)](docs/images/01-pricer.png)<br>[Pricer](docs/WEB_UI.md) | [![Cash-flow chart](docs/images/02-cashflows.png)](docs/images/02-cashflows.png)<br>[Cash flows](docs/WEB_UI.md) | [![3D price surface](docs/images/04-price-surface-3d.png)](docs/images/04-price-surface-3d.png)<br>[Price surface](docs/WEB_UI.md) |
| [![Batch corpus](docs/images/07-batch-corpus.png)](docs/images/07-batch-corpus.png)<br>[Batch](docs/WEB_UI.md) | [![Curve analytics](docs/images/09-curve-analytics.png)](docs/images/09-curve-analytics.png)<br>[Curve analytics](docs/WEB_UI.md) | [![Bonds versus curve in 3D](docs/images/10-bonds-vs-curve-3d.png)](docs/images/10-bonds-vs-curve-3d.png)<br>[Bonds versus curve](docs/WEB_UI.md) |

## Documentation

The eight most useful documents, plus [docs/README.md](docs/README.md) for the full set.

| Document | What it covers |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Components, data flow, and design decisions |
| [Features](docs/FEATURES.md) | Instruments, pricing, curves, and engine surfaces |
| [CLI](docs/CLI.md) | Command-line commands and options |
| [API](docs/API.md) | REST endpoints and request and response shapes |
| [Web UI](docs/WEB_UI.md) | The web app views and the screenshot guide |
| [Validation](docs/VALIDATION.md) | Parity scope, invariants, and determinism |
| [Benchmarks](docs/BENCHMARKS.md) | Measured performance and the environment block |
| [Extending](docs/EXTENDING.md) | Adding day counts, calendars, and instruments |

## Project layout

The top two levels; details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```text
.
├── Makefile
├── README.md
├── SUBMISSION.md
├── AI_AUDIT_LOG.md
├── pyproject.toml
├── Dockerfile
├── requirements.txt          # runtime pins
├── requirements-dev.txt      # test and tool pins
├── requirements-web.txt      # web-only pins
├── bench/                    # benchmark harness
├── data/                     # sample inputs and generated corpus
├── docs/                     # documentation set
├── out/                      # report.html, timing.json, bench output
├── src/
│   ├── yubi_bond/            # core engine
│   └── yubi_web/             # FastAPI web app
└── tests/                    # pytest suite
```

## Validation snapshot

- Cash-flow parity for six day counts on 10,000 bonds; price, accrued and yield parity for 30/360 and 30E/360 only.
- Property-based tests check pricing invariants over randomly generated bonds.
- Runs are deterministic: a fixed seed and fixed as-of dates, with the report hash pinned by a test.

See [docs/VALIDATION.md](docs/VALIDATION.md) for the full parity scope and invariant list.

## Known limits

- The Numba kernel covers bullet and zero-coupon bonds.
- No India calendar.
- No floating-rate or callable bonds.
- Docker is not built on the development machine (simulated test only).
- The web app is local-only with no authentication.

See [docs/LIMITS.md](docs/LIMITS.md) for the complete list.

## Requirements

Python 3.10. Dependencies are pinned in three files: requirements.txt (runtime), requirements-dev.txt (tests and tools), and requirements-web.txt (web app). Setup details are in [docs/OPERATIONS.md](docs/OPERATIONS.md).

## Origin and AI-assisted development

This project started as engineering challenge Problem 1. It was built with the Hermes agent running a local Qwen3.8-27B model (IQ3_S GGUF) through llama.cpp, with Claude (Anthropic) used for prompts, specifications, and review. The submission summary is in [SUBMISSION.md](SUBMISSION.md) and the development log is in [AI_AUDIT_LOG.md](AI_AUDIT_LOG.md).
