# DOCS_SPEC.md: README and documentation set (source of truth)

Place at `docs/DOCS_SPEC.md`. Every decision here is FINAL. If something here
conflicts with the code or with CONVENTIONS.md, stop and report the exact conflict.

## 0. Working rules

1. One phase per session. Never print more than 60 lines of any command output
   (use head, tail, grep -n, sed -n ranges). Do not read whole files over 200 lines.
2. DO NOT COMMIT. Finish with `git status --short`. The owner commits.
3. Documentation only. Do not change anything under `src/` or any existing test.
   The only code you may add is `tools/check_docs.py`, `tests/test_docs.py` and
   Makefile targets (section 8).
4. Every number, command, output and claim in a document must come from a command
   you ran in this phase, or from a file you read in this phase (state which in the
   audit entry). Never write a number from memory. Never write a test count (it goes
   stale); write "run `make test`" instead.
5. No absolute paths such as /home/<user> anywhere. Use repository-relative paths.
6. No emojis, no marketing adjectives ("blazing", "powerful", "seamless"). Plain,
   precise, short sentences. Reference material goes in tables.
7. Do not delete verified content. Start from the existing README.md and SUBMISSION.md:
   move each existing section into the right detailed document before the README is
   rewritten. SUBMISSION.md is not edited (it keeps its 800-word limit); only link to it.
8. Never claim what was not verified: Docker was never built on the development
   machine; the India calendar does not exist; curve and Z-spread results are checked
   only against the engine's own pricer.
9. Append (never rewrite) an AI_AUDIT_LOG.md entry per phase, in the format of the
   most recent entry.
10. Two attempts maximum per problem, then stop and report exact inputs.

## 1. Goal and audience

A newcomer can understand the project in two minutes from README.md, run it in five,
and find any detail in at most two clicks. Detail lives in `docs/`. README.md stays
short and links outward.

## 2. Document set

Every file below is required. Word limits apply to prose; code blocks and tables do
not count. Split a file if it exceeds its limit.

| Path | Purpose | Limit |
|---|---|---|
| README.md | overview, screenshots, quick start, documentation map | 1,200 words |
| docs/README.md | full index of every document with one-line descriptions | 400 |
| docs/ARCHITECTURE.md | modules, data flow diagrams, design decisions, scaling limits | 2,500 |
| docs/FEATURES.md | feature catalogue with where each is tested | 2,500 |
| docs/CLI.md | every subcommand, flags, real example output, exit codes | 2,500 |
| docs/API.md | every endpoint, error contract, limits, curl examples | 2,500 |
| docs/DATA_FORMATS.md | bond spec, batch item, bonds/quotes/curve CSV and JSON, unit tags, typed errors | 2,000 |
| docs/WEB_UI.md | each web view with its screenshot and the endpoint it calls | 2,000 |
| docs/VALIDATION.md | test layout, the 12 invariants mapped to tests, parity scope, how to run | 2,000 |
| docs/BENCHMARKS.md | protocol, results table, what each number includes, how to rerun | 1,500 |
| docs/EXTENDING.md | add a day count, calendar, yield convention, instrument type, endpoint | 2,000 |
| docs/OPERATIONS.md | install, requirements files, make targets, web, Docker, troubleshooting, security posture | 2,000 |
| docs/DEVELOPMENT.md | developer workflow, conventions, how docs are checked, AI-assisted development note | 1,500 |
| docs/LIMITS.md | known limits and roadmap | 1,200 |
| docs/SCREENSHOTS.md | capture guide for every screenshot | 1,500 |

Existing documents stay and are linked, not copied: docs/CONVENTIONS.md,
docs/FINDINGS.md, docs/WEBAPP.md, SUBMISSION.md, AI_AUDIT_LOG.md. If
`docs/FEATURES.html`, `docs/site/` or `src/api/` exist, they are NOT part of the set:
do not link them, report them in the phase summary.

## 3. Root README structure (this order)

1. Title and a two-sentence description. Plain text, no badges.
2. Hero screenshot (Pricer) with caption.
3. Highlights: 6 to 8 bullets, each ending with a link into docs/FEATURES.md.
4. Quick start: `make run`, `make test`, `make web-deps` then `make web`,
   `make ingest`, `make bench`. Each command with one line saying what it does and how
   long it takes (measure it). Link to docs/OPERATIONS.md.
5. Gallery: a table of 6 thumbnails (3 per row) from section 5, each linking to the
   full image, with a caption linking to docs/WEB_UI.md.
6. Documentation map: a table with the 8 most useful documents (Architecture,
   Features, CLI, API, Web UI, Validation, Benchmarks, Extending) and a link to
   docs/README.md for the rest.
7. Project layout: a short tree (top two levels only) linking to docs/ARCHITECTURE.md.
8. Validation snapshot: 3 to 4 bullets (parity scope, invariants, determinism) linking
   to docs/VALIDATION.md.
9. Known limits: 4 to 5 bullets linking to docs/LIMITS.md.
10. Requirements: Python version and the three requirements files, linking to
    docs/OPERATIONS.md.
11. Origin and AI-assisted development: two or three sentences. Origin: engineering
    challenge Problem 1. Tools: Hermes agent with a local Qwen3.8-27B (IQ3_S GGUF)
    through llama.cpp, and Claude (Anthropic) for prompts, specifications and review.
    Links to SUBMISSION.md and AI_AUDIT_LOG.md.
12. License: only if a LICENSE file exists; otherwise omit the section and say so in the
    phase summary. Never invent a license.

## 4. Page template for every file under docs/

- Line 1: `# Title`. Line 3: navigation line
  `[Back to README](../README.md) | [Documentation index](README.md)`.
  (For docs/README.md the second link is omitted.)
- A table of contents (list of anchor links) for any file with more than 6 headings.
- Headings are sentence case, no trailing punctuation, no duplicate heading text within
  a file (anchors must be unique).
- Last section `## See also`: 2 to 5 links to related documents.
- Code fences always declare a language from: bash, python, json, csv, text, mermaid,
  makefile, dockerfile, yaml, javascript, html, toml.
- Relative links only, to files that exist. Links to a heading use the GitHub anchor
  form. External links: at most 5 in the whole set, none required by any test.

## 5. Screenshots

The model cannot see images. The OWNER captures them. The model writes
`docs/SCREENSHOTS.md` (what to open, which inputs, what must be visible) and references
the exact file names below. All shots: dark theme, PNG, 1400 to 1800 px wide, cropped
to the app content (no browser frame, no taskbar, no personal data), under 800 KB,
stored in `docs/images/`. Every image reference has non-empty alt text and a caption.
All shots use the generated corpus with n=1000 and seed=12345 and the bond with id
bond-00003, so they can be reproduced. The model verifies the bond exists by running
the corpus generator, and writes its fields and the expected result values (from a
real call) into SCREENSHOTS.md so the owner can confirm each capture matches.

| File | View | Setup | Must be visible |
|---|---|---|---|
| 01-pricer.png | Pricer | pick bond-00003, press Price | form, result block, risk metrics |
| 02-cashflows.png | Pricer | same | stacked coupon and principal bars, readable x labels |
| 03-price-yield.png | Pricer | same | price-yield curve with the current-yield marker |
| 04-price-surface-3d.png | Pricer | same, Clean | 3D surface, colourbar with both labels readable |
| 05-yield-solver.png | Yield solver | bond-00003, a target price | solved yield and convention |
| 06-schedule.png | Schedule | bond-00003 | periods table |
| 07-batch-corpus.png | Batch | Generate corpus, n=1000 seed=12345 | summary, SHA-256, self-check table, paged table |
| 08-curves.png | Curves | Load sample curve, Plot curve | zero curve with node markers, discount factors falling |
| 09-curve-analytics.png | Curves | Price corpus on this curve | summary cards, histogram, Z-spread scatter |
| 10-bonds-vs-curve-3d.png | Curves | same | 3D scatter with the zero curve in the base plane |
| 11-ingest-error.png | Data ingest | a deliberately broken quotes file (text given in SCREENSHOTS.md) | typed error with row coordinate |
| 12-benchmarks.png | Benchmarks | after `make bench` | tables with the environment block |

Terminal output (make run, CLI examples) is shown as copyable text blocks, never as
images.

README gallery uses images 01, 02, 04, 07, 09, 10. docs/WEB_UI.md uses all twelve.

## 6. Accuracy rules

- Command outputs shown in docs are real outputs from this phase. Trim long outputs with
  a visible `...` line, never edit values.
- Benchmark numbers come only from out/bench.json; state the date, that it is one
  machine, and what each number includes. If out/bench.json is missing, run `make bench`.
- Parity scope wording is fixed: cash-flow parity for six day counts on 10,000 bonds;
  price, accrued and yield parity for 30/360 and 30E/360 only, with a manual oracle for
  settlements on the 31st; ACT/ACT ICMA and amortizing bonds against independent
  references; curve and Z-spread against the engine's own pricer only.
- Fixed wording for limits: Numba kernel covers bullet and zero-coupon bonds; no India
  calendar; no floating-rate or callable bonds; Docker not built on the development
  machine (simulated test only); the web app is local-only with no authentication.
- Examples in docs/EXTENDING.md whose fence is ```python and whose first line is the
  comment `# doc-run` are executed by tests/test_docs.py, with registry cleanup.

## 7. Checker (tools/check_docs.py, standard library only, under 300 lines)

Run by `make docs-check` (strict, includes images) and by tests/test_docs.py (no images).

Checks, each reporting file and line:
1. Every relative link target exists; every `#anchor` matches a heading slug in the target
   (GitHub rules: lowercase, drop punctuation except hyphen and underscore, spaces to
   hyphens, duplicates get -1, -2).
2. Required files from section 2 exist; README.md has at most 1,200 words; each doc
   respects its limit; SUBMISSION.md has at most 800 words.
3. Every file under docs/ (except SCREENSHOTS.md, CONVENTIONS.md, FINDINGS.md, WEBAPP.md,
   DOCS_SPEC.md) has the navigation line; every file listed in section 2 is linked from
   docs/README.md; every file is reachable from README.md in at most two clicks.
4. Code fences declare an allowed language; every fence is closed.
5. No `/home/`, no `projject`, no TODO, TBD, FIXME, "coming soon", "lorem".
6. Stale phrases are forbidden: "13 invariants", "numpy fast path", "no benchmark",
   "quantlib-python".
7. External links total at most 5.
8. Strict mode only: every referenced image exists, starts with the PNG signature, has
   width between 1,000 and 2,000 px (read from the IHDR chunk), is at most 800 KB, and
   every image reference has alt text. Images in docs/images/ that no file references
   are reported as warnings.

tests/test_docs.py: runs checks 1 to 7; tests that each check catches a deliberately
broken fixture (temporary directory); runs the `# doc-run` examples.

## 8. Make targets

`make docs-check` runs `python tools/check_docs.py --strict`. `make test` is unchanged
and includes tests/test_docs.py. `make run` and every recorded hash stay unchanged.

## 9. Phases

| Phase | Content | Done when |
|---|---|---|
| R0 | inventory, content map, docs/SCREENSHOTS.md | owner accepts the map; owner captures the 12 images |
| R1 | ARCHITECTURE, FEATURES, CLI, API, DATA_FORMATS | files exist, outputs verified |
| R2 | VALIDATION, BENCHMARKS, EXTENDING, OPERATIONS, DEVELOPMENT, LIMITS, WEB_UI, docs/README.md | same |
| R3 | root README, tools/check_docs.py, tests/test_docs.py, make docs-check | checker passes in strict mode with all images present |

## 10. Out of scope

Changing code behaviour, editing SUBMISSION.md, translations, a documentation website,
generated API reference pages, badges and CI configuration.