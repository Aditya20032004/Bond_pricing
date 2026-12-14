"""Tests for the PHASE 5b-2 static HTML report (src/yubi_bond/report.py).

Coverage required by the phase brief (four tests):
  1. the report contains all the expected sections
  2. a bond ID containing a script tag is HTML-escaped
  3. ``build_report`` twice on the same dict gives the same SHA-256
  4. running ``make report`` twice gives the same SHA-256 for ``out/report.html``

Rules honoured here:
  - No hand arithmetic.  Assertions are on structure, section headers, labels,
    the escaping contract and SHA-256 equality — never on hand-computed numbers.
  - ``build_report(data)`` is exercised as the PURE function (no clock, no I/O,
    sorted dict iteration, fixed float format), so the determinism tests are
    stable by construction.
  - The report carries NO timing and NO timestamps; the batch summary shows the
    bond count, failure count and the SHA-256 of the batch output.  Elapsed time
    lives only in ``out/timing.json`` (written by ``make run --timed``) and is
    neither hashed nor tested for equality.
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from yubi_bond import report

ROOT = Path(__file__).resolve().parents[1]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# (1) The report contains all the expected sections
# --------------------------------------------------------------------------- #
def test_report_contains_all_expected_sections():
    html_text = report.build_report(report._sample_data())

    # Top-level section headers.
    for section in (
        "Bond Inputs",
        "Cash-Flow Schedule",
        "Price Summary",
        "Risk Metrics",
        "Price-Yield Curve",
        "Batch Summary",
    ):
        assert f"<h2>{section}</h2>" in html_text, f"missing section: {section}"

    # Bond inputs are present (labels).
    for label in ("Bond ID", "Face", "Coupon rate", "Yield", "Settlement"):
        assert label in html_text, f"missing bond input: {label}"

    # Cash-flow table headers.
    for header in ("Payment Date", "Coupon", "Principal", "Total"):
        assert header in html_text, f"missing cash-flow column: {header}"

    # Price summary: clean / dirty / accrued.
    for label in ("Clean price", "Dirty price", "Accrued interest"):
        assert label in html_text, f"missing price label: {label}"

    # Risk metrics: every CONVENTIONS section-4 metric.
    for label in (
        "Macaulay duration",
        "Modified duration",
        "Convexity",
        "DV01",
        "Effective duration",
        "Elasticity",
    ):
        assert label in html_text, f"missing risk metric: {label}"

    # Batch summary: count / failures / SHA-256 of the batch output.
    assert "Bonds" in html_text
    assert "Failures" in html_text
    assert "Batch output SHA-256" in html_text

    # NO timing and NO timestamps anywhere in the HTML.
    for forbidden in ("Total time", "Elapsed", "Generated on", "total_time_s",
                      "perf_counter", "timing"):
        assert forbidden not in html_text, f"timing leaked into HTML: {forbidden}"

    # Self-contained: inline CSS + inline SVG chart, no JavaScript, no CDN.
    assert "<style>" in html_text          # inline CSS present
    assert "<svg" in html_text             # inline chart present
    assert "<script" not in html_text      # no JavaScript
    assert "<link" not in html_text        # no external stylesheet / CDN


# --------------------------------------------------------------------------- #
# (2) A bond ID containing a script tag is HTML-escaped
# --------------------------------------------------------------------------- #
def test_bond_id_with_script_tag_is_escaped():
    data = report._sample_data()
    data["bond_id"] = '<script>alert("xss")</script>'
    html_text = report.build_report(data)

    # The raw tag must never reach the document as live markup.
    assert "<script>" not in html_text
    assert "</script>" not in html_text

    # The escaped form must be present (html.escape with quote=True).
    assert "&lt;script&gt;" in html_text
    assert "alert(&quot;xss&quot;)" in html_text


# --------------------------------------------------------------------------- #
# (3) build_report twice on the same dict gives the same SHA-256
# --------------------------------------------------------------------------- #
def test_build_report_twice_same_dict_same_sha256():
    data = report._sample_data()
    first = report.build_report(data)
    second = report.build_report(data)

    assert first == second
    assert _sha256(first) == _sha256(second)


# --------------------------------------------------------------------------- #
# (4) running `make report` twice gives the same SHA-256 for out/report.html
# --------------------------------------------------------------------------- #
def test_make_report_twice_same_sha256_for_out_report():
    hashes = []
    for _ in range(2):
        result = subprocess.run(
            ["make", "report"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"make report failed:\n{result.stderr}"
        html_bytes = (ROOT / "out" / "report.html").read_bytes()
        hashes.append(hashlib.sha256(html_bytes).hexdigest())

    assert hashes[0] == hashes[1], (
        f"out/report.html is not byte-reproducible: {hashes[0]} != {hashes[1]}"
    )