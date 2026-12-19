"""Seeded corpus generation for the end-to-end run (PHASE 6a).

``generate(n, seed)`` returns ``n`` bond dicts drawn from a seeded
``random.Random`` — the same seed always yields the same corpus
(determinism, invariant 11 at the corpus level).  No unseeded randomness
anywhere in ``src/``.

Fields per bond (PHASE 6a decisions):
  face            100 or 1000
  coupon_rate     0% .. 12% (uniform)
  frequency       1, 2, 4 or 12
  day_count       any registered day count
  term            1 .. 30 years (issue -> maturity)
  settlement      strictly between issue and maturity
  yield           -1% .. 15% (uniform)

PHASE 2b addition:
  amortization    "equal" for a fraction ``amortizing_share`` of bonds,
                  "bullet" otherwise.  The default is 0.0, so the default
                  corpus stays bullet-only and the output hashes recorded
                  in AI_AUDIT_LOG.md entry 19 remain valid; at share 0.0 the
                  per-bond amortization draw is skipped entirely, keeping the
                  seeded RNG stream identical to the pre-Phase-2b generator.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List

from .daycount import list_day_counts

DEFAULT_N = 10000
DEFAULT_SEED = 12345
DEFAULT_AMORTIZING_SHARE = 0.0

FACES = (100.0, 1000.0)
FREQUENCIES = (1, 2, 4, 12)
COUPON_MIN = 0.0
COUPON_MAX = 0.12
YIELD_MIN = -0.01
YIELD_MAX = 0.15
TERM_MIN_YEARS = 1
TERM_MAX_YEARS = 30

# Issue dates spread over 2015-01-01 .. 2029-12-31 so issue + 30y maturity
# stays inside the datetime.date range.
_ISSUE_START = date(2015, 1, 1)
_ISSUE_WINDOW_DAYS = (date(2030, 1, 1) - _ISSUE_START).days


def _add_years(d: date, years: int) -> date:
    """Calendar-year addition; a Feb 29 source falls back to Feb 28."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29 -> non-leap target year
        return date(d.year + years, 2, 28)


def generate(
    n: int = DEFAULT_N,
    seed: int = DEFAULT_SEED,
    amortizing_share: float = DEFAULT_AMORTIZING_SHARE,
) -> List[Dict[str, Any]]:
    """Return ``n`` bond dicts, deterministic in ``seed``.

    ``amortizing_share`` is the fraction of bonds drawn as equal-principal
    amortizing; the rest are bullets.
    """
    rng = random.Random(seed)
    day_counts = list_day_counts()
    bonds: List[Dict[str, Any]] = []
    for i in range(n):
        face = rng.choice(FACES)
        coupon_rate = rng.uniform(COUPON_MIN, COUPON_MAX)
        frequency = rng.choice(FREQUENCIES)
        day_count = rng.choice(day_counts)
        # Share 0.0 skips the draw entirely so the default corpus keeps the
        # exact pre-Phase-2b RNG stream (recorded hashes stay valid).
        amortizing = amortizing_share > 0.0 and rng.random() < amortizing_share
        issue = _ISSUE_START + timedelta(days=rng.randrange(_ISSUE_WINDOW_DAYS))
        maturity = _add_years(issue, rng.randint(TERM_MIN_YEARS, TERM_MAX_YEARS))
        span_days = (maturity - issue).days
        # settle in (issue, maturity), strictly
        settle = issue + timedelta(days=rng.randrange(1, span_days))
        y = rng.uniform(YIELD_MIN, YIELD_MAX)
        bonds.append(
            {
                "id": f"bond-{i:05d}",
                "face": face,
                "coupon_rate": coupon_rate,
                "issue_date": issue.isoformat(),
                "maturity_date": maturity.isoformat(),
                "settlement_date": settle.isoformat(),
                "frequency": frequency,
                "day_count": day_count,
                "amortization": "equal" if amortizing else "bullet",
                "yield": y,
            }
        )
    return bonds