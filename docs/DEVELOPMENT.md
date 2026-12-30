# Development

[Back to README](../README.md) | [Documentation index](README.md)

How to work on this repository: the local workflow, the binding conventions, how the documentation set is checked, and the AI-assisted practice behind every change.

## Workflow

```bash
make venv && make deps     # create .venv, install runtime + dev pins
make test                  # pytest tests/ -q (web group skips without fastapi)
make run                   # full pipeline -> out/report.* + out/run.txt
make bench                 # optional; writes out/bench.json + out/bench.md
```

`make web-deps` adds the web layer, and `make web-test` runs `tests/web` only. The engine imports only the standard library, `numpy` and `numba`; QuantLib is a test-only oracle guarded by `importorskip`. `make run` never runs the benchmark, so recorded run hashes stay stable. See [OPERATIONS.md](OPERATIONS.md) for every target and [VALIDATION.md](VALIDATION.md) for what the tests prove.

## Conventions

[CONVENTIONS.md](CONVENTIONS.md) holds the binding definitions: day counts, calendars and settlement rules, yield conventions, the twelve invariants, edge cases, and scope. The engine implements these, and the tests assert them; a change to a convention is a change to both. [DATA_FORMATS.md](DATA_FORMATS.md) fixes the bond spec, batch item and CSV/JSON shapes. Do not restate these in new documents — link to them.

## How docs are checked

The documentation set is specified by [DOCS_SPEC.md](DOCS_SPEC.md). Section 7 defines a checker, `tools/check_docs.py` (standard library only, under 300 lines), run two ways: `make docs-check` in strict mode including images, and `tests/test_docs.py` without images. It verifies that every relative link and `#anchor` resolves, required files exist and respect their word limits, the navigation line and index links are present, code fences declare an allowed language, forbidden strings are absent, external links stay at most five, and (strict) every referenced image exists with a valid PNG header, width 1,000–2,000 px, at most 800 KB, and non-empty alt text. `tests/test_docs.py` also runs each `# doc-run` example with registry cleanup.

This tooling lands in R3. In this phase the `# doc-run` examples in [EXTENDING.md](EXTENDING.md) were executed directly to verify their outputs; `tools/check_docs.py`, `tests/test_docs.py` and `make docs-check` are not in the tree yet.

## AI-assisted development

Every phase appends an entry to [AI_AUDIT_LOG.md](../AI_AUDIT_LOG.md); entries are never rewritten. Each entry records, under fixed headings:

- **Scope** — what the phase touched, and confirmation that nothing under `src/` or existing tests changed when it was documentation-only.
- **Verified** — every number, command and output in the documents, with the command or file it came from in this phase. No value is written from memory.
- **Conflicts found** — discrepancies between documents and code, listed for the owner; SUBMISSION.md is not edited.
- **Tests after** — what was run, or an explicit note that a documentation-only phase ran none.
- **Commit scope** — whether anything was committed. The agent never commits; the owner does.

Documentation-only phases touch nothing under `src/` and no existing test; the only code added across the whole effort is the R3 tooling named above. This practice keeps every claim in the docs traceable to a command run or a file read in the same phase.

## See also

- [CONVENTIONS.md](CONVENTIONS.md) — the binding definitions.
- [DOCS_SPEC.md](DOCS_SPEC.md) — the documentation set specification.
- [../AI_AUDIT_LOG.md](../AI_AUDIT_LOG.md) — the per-phase audit entries.
- [VALIDATION.md](VALIDATION.md) — the test suite that guards changes.