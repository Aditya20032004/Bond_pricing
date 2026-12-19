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


# --------------------------------------------------------------------------- #
# PHASE 5c: optional "type" and "yield_convention" spec fields
# --------------------------------------------------------------------------- #
def test_price_accepts_type_and_yield_convention(tmp_path, capsys):
    from yubi_bond.yields import get as get_convention

    base = _write_spec(tmp_path, "base.json")
    code, out, err = _invoke(capsys, ["price", base, "--format", "json"])
    assert code == 0
    base_dirty = json.loads(out)["dirty"]

    # explicit defaults are identical to omitting the fields
    path = _write_spec(tmp_path, "defaults.json", type="fixed_rate",
                       yield_convention="street")
    code, out, err = _invoke(capsys, ["price", path, "--format", "json"])
    assert code == 0
    assert json.loads(out)["dirty"] == base_dirty

    # an equivalent effective-annual yield prices the same bond at 1e-10
    y_ea = get_convention("effective_annual").from_street(0.05, 2)
    path = _write_spec(tmp_path, "ea.json", **{"yield": y_ea},
                       yield_convention="effective_annual")
    code, out, err = _invoke(capsys, ["price", path, "--format", "json"])
    assert code == 0
    assert abs(json.loads(out)["dirty"] - base_dirty) <= 1e-10


def test_zero_coupon_type_forces_zero_and_rejects_nonzero(tmp_path, capsys):
    path = _write_spec(tmp_path, "zc.json", type="zero_coupon", coupon_rate=0.0)
    code, out, err = _invoke(capsys, ["price", path, "--format", "json"])
    assert code == 0
    payload = json.loads(out)
    assert payload["coupon_rate"] == 0.0

    # identical to a fixed_rate bond with coupon_rate 0.0 (forced, not special-cased)
    ref = _write_spec(tmp_path, "zc_ref.json", coupon_rate=0.0)
    code2, out2, _ = _invoke(capsys, ["price", ref, "--format", "json"])
    assert code2 == 0
    assert payload["dirty"] == json.loads(out2)["dirty"]

    # a nonzero coupon_rate is rejected: exit 2, one clear line
    bad = _write_spec(tmp_path, "zc_bad.json", type="zero_coupon", coupon_rate=0.05)
    code3, _, err3 = _invoke(capsys, ["price", bad])
    assert code3 == 2
    assert err3.startswith("error:")
    assert "zero_coupon" in err3
    assert len(err3.strip().splitlines()) == 1


def test_unknown_type_is_exit_2(tmp_path, capsys):
    path = _write_spec(tmp_path, "bad_type.json", type="swaption")
    code, out, err = _invoke(capsys, ["price", path])
    assert code == 2
    assert err.startswith("error:")
    assert "unknown instrument type" in err
    assert "Traceback" not in err


def test_unknown_yield_convention_is_exit_2(tmp_path, capsys):
    path = _write_spec(tmp_path, "bad_conv.json", yield_convention="magic")
    code, out, err = _invoke(capsys, ["price", path])
    assert code == 2
    assert err.startswith("error:")
    assert "unknown yield convention" in err
    assert "Traceback" not in err


def test_yield_subcommand_round_trips_through_convention(tmp_path, capsys):
    base = _write_spec(tmp_path, "base.json")
    code, out, err = _invoke(capsys, ["price", base, "--format", "json"])
    assert code == 0
    target = json.loads(out)["dirty"]

    # solve under effective_annual; the reported yield is in that convention
    conv_spec = _write_spec(tmp_path, "conv.json",
                            yield_convention="effective_annual")
    code, out, err = _invoke(
        capsys, ["yield", conv_spec, "--price", repr(target), "--format", "json"]
    )
    assert code == 0
    y_ea = json.loads(out)["yield"]

    # re-pricing through the same convention recovers the target at 1e-10
    re_spec = _write_spec(tmp_path, "re.json", **{"yield": y_ea},
                          yield_convention="effective_annual")
    code, out, err = _invoke(capsys, ["price", re_spec, "--format", "json"])
    assert code == 0
    assert abs(json.loads(out)["dirty"] - target) <= 1e-10