"""Node tests for the chart foundation maths (WEBAPP.md section 14).

The maths modules are DOM-free ES modules, so node runs them directly --
same portability pattern as the static contract's `node --check` sweep, but
executing: tests/web/charts/math.test.js pins niceTicks (at most 7 ticks,
ends covering the range, 1-2-5 steps), linear scales, bisect/nearestIndex,
the percent/bps formatters ("3.250" / "25.0"), margin fitting for the
longest axis label, H5a thinTicks (first label kept, minimum edge gap,
bounded count) and the locale-free formatYearMonth date labels, and the
scatter grid index against a brute-force scan on 5,000 seeded points.
tests/web/charts/geom3d.test.js pins the H3 3D geometry: cube centre to
canvas centre, a full turn within 1e-9, depth order, the projected hit test
(including null when far away), normalisation onto the unit-cube faces, and
the colormap endpoints.  Skipping when node is absent keeps the suite
portable (section 8 pattern).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_JS = REPO_ROOT / "src" / "yubi_web" / "static" / "js"
CHARTS_DIR = STATIC_JS / "charts"
MATH_TEST = Path(__file__).resolve().parent / "charts" / "math.test.js"
GEOM3D_TEST = Path(__file__).resolve().parent / "charts" / "geom3d.test.js"


def test_chart_modules_exist_and_stay_under_300_lines() -> None:
    """Section 14: one module per chart kind, each file under 300 lines."""
    expected = {"core.js", "line.js", "bars.js", "scatter.js", "view3d.js",
                "geom3d.js", "surface3d.js", "scatter3d.js",
                "cashflow.js", "marker.js"}  # H5a: stacked cash flows + marker
    actual = {path.name for path in CHARTS_DIR.glob("*.js")}
    assert expected <= actual, f"missing chart modules: {sorted(expected - actual)}"
    for name in sorted(actual):
        lines = len((CHARTS_DIR / name).read_text(encoding="utf-8").splitlines())
        assert lines <= 300, f"{name} is {lines} lines (section 14: under 300)"


def test_charts_math_node_tests_pass() -> None:
    """Run the node maths suite; its last line is the pass marker."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available -- skipping JS chart-maths execution")
    completed = subprocess.run(
        [node, str(MATH_TEST)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(REPO_ROOT),
    )
    assert completed.returncode == 0, (
        f"node exited {completed.returncode}\n"
        f"stdout tail: {completed.stdout[-2000:]}\n"
        f"stderr tail: {completed.stderr[-2000:]}"
    )
    assert "charts-math-ok" in completed.stdout


def test_geom3d_node_tests_pass() -> None:
    """Run the 3D geometry node suite; its last line is the pass marker."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available -- skipping JS geom3d execution")
    completed = subprocess.run(
        [node, str(GEOM3D_TEST)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(REPO_ROOT),
    )
    assert completed.returncode == 0, (
        f"node exited {completed.returncode}\n"
        f"stdout tail: {completed.stdout[-2000:]}\n"
        f"stderr tail: {completed.stderr[-2000:]}"
    )
    assert "charts-geom3d-ok" in completed.stdout


def test_format_js_exports_percent_and_bps() -> None:
    """Section 14 keeps percent/bps display formatting in format.js."""
    source = (STATIC_JS / "format.js").read_text(encoding="utf-8")
    assert "export function formatPercent" in source
    assert "export function formatBps" in source