"""yubi_bond — deterministic, high-throughput bond pricing engine.

Precision boundary:
    - Hot path (pricing, risk, batch) runs in float64, vectorized.
    - Legal rounding (accrued interest, settlement amounts) uses
      decimal.Decimal with ROUND_HALF_EVEN to 0.01, applied only at the
      presentation/settlement boundary — never inside the float64 path.

This package never imports QuantLib; QuantLib is a test-only oracle.
"""

__version__ = "0.0.1"
