"""QuantLib parity grid for the five conventions that have a direct
QuantLib equivalent (docs/CONVENTIONS.md §1.2).

Grid: 2015..2030 x months 1..12 x days {1, 15, 28, 29, 30, 31}
(valid dates only), with forward spans of a fixed 28-day offset list.
Fully deterministic — no randomness, so no seed is needed.
Tolerance: absolute error <= 1e-12 (CONVENTIONS §0.3).

30E/360 ISDA (termination date) and ACT/ACT ICMA (reference period) have
no direct QuantLib equivalent and are tested against hand-written
pure-Python reference formulas in tests/test_daycount.py.
"""
from datetime import date, timedelta

import pytest

pytest.importorskip("QuantLib")
import QuantLib as ql  # noqa: E402

from yubi_bond import daycount as dc

TOL = 1e-12
MIN_PAIRS = 10_000  # sanity floor; the grid below produces ~24k pairs

YEARS = range(2015, 2031)
DAYS = (1, 15, 28, 29, 30, 31)
SPANS = (
    1, 2, 3, 7, 14, 28, 29, 30, 31, 32, 60, 90, 91, 92, 181,
    182, 183, 184, 273, 364, 365, 366, 367, 368, 730, 731, 1825, 3652,
)

CONVENTIONS = [
    ("ACT/360", ql.Actual360()),
    ("ACT/365F", ql.Actual365Fixed()),
    ("30/360", ql.Thirty360(ql.Thirty360.BondBasis)),
    ("30E/360", ql.Thirty360(ql.Thirty360.EurobondBasis)),
    ("ACT/ACT ISDA", ql.ActualActual(ql.ActualActual.ISDA)),
]


def _anchors():
    """All (year, month, day) grid dates in 2015..2030, valid dates only."""
    for y in YEARS:
        for m in range(1, 13):
            for d in DAYS:
                try:
                    yield date(y, m, d)
                except ValueError:
                    pass


def _pairs():
    for a in _anchors():
        for span in SPANS:
            yield a, a + timedelta(days=span)


@pytest.mark.parametrize(
    "name,counter", CONVENTIONS, ids=[c[0] for c in CONVENTIONS]
)
def test_quantlib_parity(name, counter):
    mine = dc.get(name)
    compared = 0
    worst = 0.0
    mismatches = []
    for a, b in _pairs():
        q = counter.yearFraction(
            ql.Date(a.day, a.month, a.year),
            ql.Date(b.day, b.month, b.year),
        )
        m = mine.year_fraction(a, b)
        compared += 1
        diff = abs(m - q)
        if diff > worst:
            worst = diff
        if diff > TOL:
            if len(mismatches) < 5:
                mismatches.append((a, b, m, q))
    assert compared >= MIN_PAIRS, f"grid unexpectedly small: {compared} pairs"
    assert not mismatches, (
        f"{name}: mismatches with abs error > {TOL} "
        f"(worst {worst:.3e}); first: {mismatches}"
    )
