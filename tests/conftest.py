"""Shared fixtures: deterministic hypothesis profile and seeded RNG helpers."""
import random

from hypothesis import settings as hypothesis_settings

FIXED_SEED = 20261207

# Deterministic: same test sequence every run, no flaky deadline, no example DB.
hypothesis_settings.register_profile(
    "deterministic", derandomize=True, deadline=None, database=None
)
hypothesis_settings.load_profile("deterministic")


def seeded_rng(seed: int = FIXED_SEED) -> random.Random:
    """Explicitly seeded RNG for any test that needs pseudo-random values."""
    return random.Random(seed)
