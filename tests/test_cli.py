"""Tests for the PHASE 5b CLI (src/yubi_bond/cli.py).

Coverage required by the phase brief:
  - one test per subcommand  (price, yield, schedule, risk, batch)
  - one test per exit code   (0 success, 1 solver failure, 2 invalid input)
  - one test per --format    (table, json)

Rules honoured here:
  - No hand arithmetic.  Assertions are on structure, labels, exit codes and
    the engine's own output - never on numbers derived by hand.
  - Invalid input prints ONE line ``error: <message>`` to stderr, exit 2.
  - Solver failure prints one line to stderr, exit 1.
  - Success exits 0.  No traceback reaches the user (checked at both the
    function level via ``main()`` and the process level via a real subprocess).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from yubi_bond.cli import main


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_PATH = str(REPO_ROOT / "src")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _write_spec(tmp_path: Path, name: str = "bond.json", **overrides) -> str:
    """Write a bond-spec JSON file; return its absolute path."""
    data = {
        "id": "test-bond",
        "face": 100.0,
        "coupon_rate": 0.05,
        "issue_date": "2020-01-15",
        "maturity_date": "2025-01-15",
        "frequency": 2,
        "day_count": "30/360",
        "settlement_date": "2022-08-30",
        "yield": 0.05,
    }
    data.update(overrides)
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def _write_batch(tmp_path: Path, specs: list, name: str = "batch.json") -> str:
    p = tmp_path / name
    p.write_text(json.dumps(specs), encoding="utf-8")
    return str(p)


def _invoke(capsys, argv):
    """Run main(argv); return (exit_code, stdout, stderr)."""
    code = main(argv)
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def _proc(argv):
    """Run the CLI as a real subprocess; return the CompletedProcess."""
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC_PATH
    return subprocess.run(
        [sys.executable, "-m", "yubi_bond.cli", *argv],
        cwd=str(REPO_ROOT), env=env,
        capture_output=True, text=True, timeout=60,
    )


def _is_fixed_width_table(text: str) -> bool:
    """True when the output contains a fixed-width separator line.

    A separator line is one whose whitespace-separated tokens are all made
    of dashes (e.g. ``-  ------------  ----------  --------``) and which has
    at least two columns.  Data rows contain digits/letters and never match.
    """
    for ln in text.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and all(set(p) <= {"-"} for p in parts):
            return True
    return False


# --------------------------------------------------------------------------- #
# One test per subcommand
# --------------------------------------------------------------------------- #
def test_price_subcommand(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["price", path])
    assert code == 0
    assert err == ""
    assert "test-bond" in out
    assert "Cash flows:" in out
    assert "Clean price:" in out
    assert "Dirty price:" in out
    assert "Accrued:" in out


def test_yield_subcommand(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["yield", path, "--price", "100"])
    assert code == 0
    assert err == ""
    assert "Solved yield:" in out


def test_schedule_subcommand(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["schedule", path])
    assert code == 0
    assert err == ""
    assert "test-bond" in out
    assert "Payment Date" in out
    assert "Coupon" in out
    assert "Notional" in out


def test_risk_subcommand(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["risk", path])
    assert code == 0
    assert err == ""
    assert "Metric" in out
    assert "Macaulay" in out
    assert "Modified duration" in out
    assert "Convexity" in out
    assert "DV01" in out
    assert "Effective duration" in out
    assert "Elasticity" in out


def test_batch_subcommand(tmp_path, capsys):
    spec = {
        "id": "b1",
        "face": 100.0,
        "coupon_rate": 0.05,
        "issue_date": "2020-01-15",
        "maturity_date": "2025-01-15",
        "frequency": 2,
        "day_count": "30/360",
        "settlement_date": "2022-08-30",
        "yield": 0.05,
    }
    path = _write_batch(tmp_path, [spec])
    code, out, err = _invoke(capsys, ["batch", path])
    assert code == 0
    assert err == ""
    assert "b1" in out
    assert "Status" in out
    assert "ok" in out
    assert "Count:" in out
    assert "Failures:" in out


# --------------------------------------------------------------------------- #
# One test per exit code (real process exit codes, no traceback)
# --------------------------------------------------------------------------- #
def test_exit_code_success(tmp_path):
    path = _write_spec(tmp_path)
    r = _proc(["price", path])
    assert r.returncode == 0
    assert r.stderr == ""
    assert "Traceback" not in r.stdout + r.stderr


def test_exit_code_solver_failure(tmp_path):
    # settle == maturity  ->  price is flat at settlement  ->  yield is
    # indeterminate  ->  solver returns converged=False  ->  exit 1.
    path = _write_spec(
        tmp_path, maturity_date="2022-08-30", settlement_date="2022-08-30"
    )
    r = _proc(["yield", path, "--price", "100"])
    assert r.returncode == 1
    assert r.stderr.startswith("error:")
    assert "Traceback" not in r.stdout + r.stderr


def test_exit_code_invalid_input(tmp_path):
    r = _proc(["price", str(tmp_path / "does_not_exist.json")])
    assert r.returncode == 2
    assert r.stderr.startswith("error:")
    assert "Traceback" not in r.stdout + r.stderr


# --------------------------------------------------------------------------- #
# One test per --format
# --------------------------------------------------------------------------- #
def test_format_table(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["price", path, "--format", "table"])
    assert code == 0
    assert _is_fixed_width_table(out)
    # table output is not JSON
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


def test_format_json(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["price", path, "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    assert {"clean", "dirty", "accrued", "flows", "settlement"} <= set(payload)
    assert payload["settlement"] == "2022-08-30"
    assert isinstance(payload["flows"], list) and payload["flows"]


# --------------------------------------------------------------------------- #
# Error contract: one clear line to stderr, no traceback (function level)
# --------------------------------------------------------------------------- #
def test_error_is_single_line_no_traceback(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    code, out, err = _invoke(capsys, ["price", str(bad)])
    assert code == 2
    assert err.startswith("error:")
    assert len(err.strip().splitlines()) == 1   # exactly one line
    assert "Traceback" not in err
    assert "Traceback" not in out


def test_invalid_format_choice_is_exit_2(tmp_path, capsys):
    path = _write_spec(tmp_path)
    code, out, err = _invoke(capsys, ["price", path, "--format", "yaml"])
    assert code == 2
    assert err.startswith("error:")
    assert "Traceback" not in err