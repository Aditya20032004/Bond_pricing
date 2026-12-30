"""Documentation tests for the documentation set (DOCS_SPEC.md section 7).

Runs checks 1-7 from tools/check_docs.py against the real repository, verifies each
check catches a deliberately broken fixture in a temporary directory, and executes the
four ``# doc-run`` examples from docs/EXTENDING.md. Standard library and pytest only.

Run with: .venv/bin/python -m pytest tests/test_docs.py -q
"""
import contextlib
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))   # import check_docs
sys.path.insert(0, str(ROOT / "src"))     # so the doc-run examples can import yubi_bond
import check_docs as cd                   # noqa: E402


def _files_in(root, relpaths):
    """Build the {relpath: parsed} mapping the check_* functions expect."""
    return {rp: cd.parse_file(rp, root) for rp in relpaths}


def _msgs(problems):
    return [m for _rp, _line, m in problems]


def _write(root, relpath, text):
    """Write a fixture file, creating parent directories as needed."""
    p = root / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


# ---------------------------------------------------------------------------
# Checks 1-7 pass on the real repository (non-strict; images are check 8 only).
# ---------------------------------------------------------------------------

def test_repo_passes_checks_1_to_7():
    files = cd.collect(ROOT)
    problems, warnings = cd.run_checks(files, ROOT, strict=False)
    assert problems == [], problems


# ---------------------------------------------------------------------------
# One broken-fixture test per check (1-7), each in a temporary directory.
# ---------------------------------------------------------------------------

def test_check1_broken_link_target(tmp_path):
    (tmp_path / "README.md").write_text("[gone](missing.md)\n")
    msgs = _msgs(cd.check_links(_files_in(tmp_path, ["README.md"]), tmp_path))
    assert any("link target does not exist" in m for m in msgs)


def test_check2_readme_over_word_limit(tmp_path):
    for rp in cd.LIMITS:                      # every required file exists and is small
        p = tmp_path / rp
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("ok\n")
    (tmp_path / "README.md").write_text("word " * 1300 + "\n")   # over the 1200 limit
    msgs = _msgs(cd.check_required(cd.collect(tmp_path), tmp_path))
    assert any("word limit exceeded" in m for m in msgs)


def test_check3_missing_navigation_line(tmp_path):
    _write(tmp_path, "docs/A.md", "no navigation here\n")
    msgs = _msgs(cd.check_nav(_files_in(tmp_path, ["docs/A.md"]), tmp_path))
    assert any("missing navigation line" in m for m in msgs)


def test_check4_bare_code_fence(tmp_path):
    _write(tmp_path, "docs/X.md", "text\n```\ncode\n```\n")
    msgs = _msgs(cd.check_fences(_files_in(tmp_path, ["docs/X.md"]), tmp_path))
    assert any("code fence language not allowed" in m for m in msgs)


def test_check5_forbidden_string(tmp_path):
    _write(tmp_path, "docs/X.md", "see /home/aditya/secret\n")
    msgs = _msgs(cd.check_strings(_files_in(tmp_path, ["docs/X.md"]), tmp_path))
    assert any("forbidden string" in m for m in msgs)


def test_check6_stale_phrase(tmp_path):
    _write(tmp_path, "docs/X.md", "the engine has 13 invariants\n")
    msgs = _msgs(cd.check_strings(_files_in(tmp_path, ["docs/X.md"]), tmp_path))
    assert any("stale phrase" in m for m in msgs)


def test_check7_too_many_external_links(tmp_path):
    body = "".join(f"[l{i}](https://example.com/{i})\n" for i in range(6))
    (tmp_path / "README.md").write_text(body)
    msgs = _msgs(cd.check_external(_files_in(tmp_path, ["README.md"]), tmp_path))
    assert any("exceeds 5" in m or "excess external link" in m for m in msgs)


# ---------------------------------------------------------------------------
# The # doc-run examples execute cleanly and print their documented output.
# ---------------------------------------------------------------------------

def _doc_run_examples():
    """Code of every ```python block whose first line is the '# doc-run' marker."""
    lines = (ROOT / "docs" / "EXTENDING.md").read_text().split("\n")
    found, i = [], 0
    while i < len(lines):
        if lines[i].strip().startswith("```python"):
            body, i = [], i + 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1                                   # skip the closing fence
            if body and body[0].strip() == "# doc-run":
                found.append("\n".join(body[1:]))
        else:
            i += 1
    return found


def test_doc_run_examples_execute():
    examples = _doc_run_examples()
    assert len(examples) == 4, f"expected 4 # doc-run examples, found {len(examples)}"
    for idx, code in enumerate(examples, 1):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                exec(compile(code, f"<doc-run #{idx}>", "exec"), {})
        except Exception as exc:                     # surface failures with partial output
            pytest.fail(f"doc-run example #{idx} raised {exc!r}\noutput so far:\n{buf.getvalue()}")
        assert buf.getvalue().strip(), f"doc-run example #{idx} printed nothing"
