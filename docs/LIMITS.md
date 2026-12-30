# Limits

[Back to README](../README.md) | [Documentation index](README.md)

Known limits of the engine and the documented paths past them. The fixed wording below is binding; do not soften it.

> Numba kernel covers bullet and zero-coupon bonds; no India calendar; no floating-rate or callable bonds; Docker not built on the development machine (simulated test only); the web app is local-only with no authentication.

## Known limits

| Limit | Where it is enforced | Why |
|---|---|---|
| Numba kernel covers bullet and zero-coupon bonds | `src/yubi_bond/fast_kernels.py` dispatch; amortizing bonds route through the scalar path (`tests/test_fast_kernels.py`) | The vectorised kernel mirrors the scalar reference operation order for constant-principal bullets; amortizing schedules vary per bond, so they stay scalar to keep fast == scalar bit-identical |
| No India calendar | `src/yubi_bond/calendars.py` built-ins are weekends-only, test, US, TARGET | Only these four calendars exist; an India calendar was never added, so no test references one |
| No floating-rate or callable bonds | `src/yubi_bond/instruments.py` built-ins are fixed_rate, zero_coupon, amortizing_equal, amortizing_custom | CONVENTIONS §8 scopes the MVP to bullet, zero-coupon and amortizing; floating and callable are stretch items, not implemented |
| Docker not built on the development machine | `tests/test_dockerfile.py` parses the Dockerfile and runs the CMD with the venv interpreter | Docker is not installed here, so the image build and pip layer are simulated, not exercised |
| The web app is local-only with no authentication | `src/yubi_web/app.py` binds 127.0.0.1; no auth endpoints, middleware, cookies, sessions or CSRF tokens | A local tool, not for deployment (WEBAPP.md §5/§7) |

## Roadmap

- Extension paths are documented in [EXTENDING.md](EXTENDING.md): day counts, calendars, yield conventions, instrument types, API endpoints and web views all follow the register/unregister/get/list pattern.
- The twelve screenshots in [SCREENSHOTS.md](SCREENSHOTS.md) are captured by the owner; `docs/images/` is filled from that guide, then `make docs-check` passes in strict mode.
- QuantLib is a test-only oracle (`quantlib==1.44` in `requirements-dev.txt`); the engine never imports it at runtime.

## Out of scope

Per DOCS_SPEC §10, this documentation set does not cover changing code behaviour, editing SUBMISSION.md, translations, a documentation website, generated API reference pages, or badges and CI.

## See also

- [VALIDATION.md](VALIDATION.md) — what the test suite proves.
- [ARCHITECTURE.md](ARCHITECTURE.md) — module layout and scaling limits.
- [EXTENDING.md](EXTENDING.md) — the documented extension paths.
- [OPERATIONS.md](OPERATIONS.md) — install, Docker and security posture.