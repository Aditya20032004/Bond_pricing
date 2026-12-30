"""Corpus z-spread analytics for /api/curve-price-batch (WEBAPP.md §12b).

Pure statistics over the engine's outputs -- the addendum mandates them
server-side ("All statistics are computed server-side; the frontend never
computes them"), so no financial math lives here beyond those aggregates.
Percentiles use linear interpolation (the numpy default, pinned by tests
against numpy.percentile at 1e-12); std is the population standard
deviation (numpy's ddof=0 default).  Empty inputs yield nulls -- NaN or
infinity is never emitted (section 3).  Deterministic: fixed formulas, no
randomness, no I/O; identical inputs give identical outputs.
"""
from __future__ import annotations

import math

# §12b maturity buckets: [lo, hi), the last open-ended; labels verbatim.
BUCKET_RANGES = ((0.0, 2.0), (2.0, 5.0), (5.0, 10.0), (10.0, 20.0), (20.0, None))
BUCKET_LABELS = ("[0,2)", "[2,5)", "[5,10)", "[10,20)", "[20, inf)")
HISTOGRAM_BINS = 30


def mean(values: list) -> float | None:
    """Arithmetic mean; None for empty input."""
    if not values:
        return None
    return sum(values) / len(values)


def median(values: list) -> float | None:
    """Median; None for empty input."""
    if not values:
        return None
    s = sorted(values)
    mid = len(s) // 2
    if len(s) % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def std(values: list) -> float | None:
    """Population standard deviation (numpy's default, ddof=0)."""
    if not values:
        return None
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / len(values))


def percentile(values: list, p: float) -> float | None:
    """Linear interpolation between closest ranks -- numpy.percentile's
    default method ('linear'), pinned by tests at 1e-12."""
    if not values:
        return None
    s = sorted(values)
    pos = (p / 100.0) * (len(s) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return s[int(pos)]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def numeric_stats(values: list) -> dict:
    """summary.z_spread's statistic group (§12b); all None when empty."""
    if not values:
        return {k: None for k in ("mean", "median", "std", "min", "max",
                                  "p05", "p25", "p75", "p95")}
    return {"mean": mean(values), "median": median(values), "std": std(values),
            "min": min(values), "max": max(values),
            "p05": percentile(values, 5.0), "p25": percentile(values, 25.0),
            "p75": percentile(values, 75.0), "p95": percentile(values, 95.0)}


def diff_stats(values: list) -> dict:
    """summary.price_diff's statistic group (§12b); all None when empty."""
    if not values:
        return {k: None for k in ("mean", "median", "min", "max")}
    return {"mean": mean(values), "median": median(values),
            "min": min(values), "max": max(values)}


def histogram(values: list, bins: int = HISTOGRAM_BINS) -> dict:
    """§12b: 30 equal-width bins over [min, max] -- edges + counts.

    Bin i covers [edges[i], edges[i+1]); the last bin is closed at max, so
    counts sum to len(values).  Degenerate input (all values equal) puts
    everything in the last bin.  Empty input -> empty arrays.
    """
    if not values:
        return {"edges": [], "counts": []}
    lo, hi = min(values), max(values)
    width = (hi - lo) / bins
    edges = [lo + width * i for i in range(bins + 1)]
    edges[-1] = hi
    counts = [0] * bins
    for v in values:
        idx = bins - 1
        for i in range(bins):
            if v < edges[i + 1]:
                idx = i
                break
        counts[idx] += 1
    return {"edges": edges, "counts": counts}


def buckets(rows) -> list:
    """§12b maturity buckets from (maturity_years, z_spread) pairs of ok rows.

    Five fixed ranges [0,2), [2,5), [5,10), [10,20), [20, inf) -- count plus
    mean/median/min/max z_spread; an empty bucket keeps count 0 with null
    statistics.  Priced bonds always have maturity_years >= 0 (settlement is
    never after maturity), so every row lands in exactly one range.
    """
    per_bucket: list = [[] for _ in BUCKET_RANGES]
    for maturity_years, z_spread in rows:
        for i, (lo, hi) in enumerate(BUCKET_RANGES):
            if maturity_years >= lo and (hi is None or maturity_years < hi):
                per_bucket[i].append(z_spread)
                break
    return [{"range": label, "count": len(values), **diff_stats(values)}
            for label, values in zip(BUCKET_LABELS, per_bucket)]