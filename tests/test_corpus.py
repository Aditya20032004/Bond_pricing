"""Tests for the PHASE 6a corpus (src/yubi_bond/corpus.py) and `make run`.

The corpus is the deterministic input set behind `make run`: a seeded
generator (determinism, invariant 11 at the corpus level), every bond valid
for the Instrument model, settlement strictly inside the issue-maturity
window, and the end-to-end pipeline exiting 0 on the default corpus.

No hand arithmetic: determinism is checked by re-running the seeded
generator, validation by the model itself, and the pipeline by its real
exit code.
"""
from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

from yubi_bond.corpus import DEFAULT_N, DEFAULT_SEED, generate
from yubi_bond.model import Instrument

REPO_ROOT = Path(__file__).resolve().parents[1]


def _instrument_of(bond: dict) -> Instrument:
    """Map a corpus bond dict onto an Instrument (raises if invalid)."""
    return Instrument(
        face=float(bond["face"]),
        coupon_rate=float(bond["coupon_rate"]),
        issue_date=date.fromisoformat(bond["issue_date"]),
        maturity_date=date.fromisoformat(bond["maturity_date"]),
        frequency=int(bond["frequency"]),
        day_count=bond["day_count"],
    )


def test_same_seed_gives_same_corpus() -> None:
    a = generate(1000, seed=DEFAULT_SEED)
    b = generate(1000, seed=DEFAULT_SEED)
    assert a == b


def test_different_seeds_give_different_corpora() -> None:
    a = generate(1000, seed=DEFAULT_SEED)
    b = generate(1000, seed=DEFAULT_SEED + 1)
    assert a != b


def test_every_generated_bond_passes_model_validation() -> None:
    bonds = generate(1000, seed=DEFAULT_SEED)
    assert len(bonds) == 1000
    for bond in bonds:
        inst = _instrument_of(bond)          # Instrument.__post_init__ validates
        issue = date.fromisoformat(bond["issue_date"])
        maturity = date.fromisoformat(bond["maturity_date"])
        settle = date.fromisoformat(bond["settlement_date"])
        assert issue < settle < maturity     # settlement strictly between
        assert inst.maturity_date > inst.issue_date
        assert bond["frequency"] in (1, 2, 4, 12)
        assert bond["face"] in (100.0, 1000.0)


def test_make_run_exits_zero_on_default_corpus() -> None:
    proc = subprocess.run(
        ["make", "run"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, (
        f"make run failed (exit {proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
    )
    assert (REPO_ROOT / "out" / "report.html").is_file()
    assert (REPO_ROOT / "out" / "timing.json").is_file()