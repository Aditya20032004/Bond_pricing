"""Numba fast path for bullet and zero-coupon batch pricing (PHASE 4).

The kernel mirrors the scalar reference path (``pricing.price``) operation
for operation so that fast == scalar can be bit-exact (CONVENTIONS §6,
invariant 11; PHASE 4 decision — exact equality, no tolerance):

- ``b = 1.0 + yield / frequency``   (mirrors pricing.py: ``b = 1.0 + yield_ / inst.frequency``)
- per remaining period j = 1..n, accumulated left to right from 0.0:

      amount = coupon_amount            (+ face on the last period — a
                                         bullet's principal is zero
                                         everywhere except maturity, see
                                         schedule.build_schedule)
      total += amount * b ** (-(w + j - 1))   (mirrors pricing.py: ``amount * b ** (-n)``)

``@njit(fastmath=False, parallel=False)``: no fast-math reassociation or
FMA contraction (IEEE semantics preserved), and a fixed summation order, so
repeated and concurrent runs are deterministic.

Zero-coupon bonds are bullets with ``coupon_rate == 0.0``; they need no
special case — their coupon amounts are zero and the flow structure falls
out of the same loop.

Requires NumPy and Numba (both pinned in requirements.txt).  batch.py guards
the import so the engine still works without them (scalar fallback).
"""
from __future__ import annotations

import numpy as np
from numba import njit


@njit(fastmath=False, parallel=False)
def bullet_dirty(w, coupons, faces, freqs, yields, ns):
    """Dirty price per bond (CONVENTIONS §3: Dirty = sum_i PV_i).

    Parallel arrays, one entry per bond:
      w        float64  D(settle, next_coupon) / D(prev_coupon, next_coupon)
      coupons  float64  coupon amount per period (uniform for bullets)
      faces    float64  face value (principal repaid at the last period)
      freqs    int64    coupon frequency f
      yields   float64  annual yield y
      ns       int64    number of remaining periods n

    Returns a float64 array of dirty prices.  Each bond's flows are summed
    left to right from 0.0, exactly like ``sum(...)`` in ``pricing.price``.
    """
    m = w.shape[0]
    out = np.empty(m, dtype=np.float64)
    for i in range(m):
        b = 1.0 + yields[i] / freqs[i]
        wi = w[i]
        c = coupons[i]
        f = faces[i]
        n = ns[i]
        total = 0.0
        for j in range(1, n + 1):
            if j == n:
                amount = c + f          # last period carries the face (bullet principal)
            else:
                amount = c + 0.0        # bullet principal is zero elsewhere
            total += amount * b ** (-(wi + (j - 1)))
        out[i] = total
    return out