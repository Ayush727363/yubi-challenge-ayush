"""Wilson score intervals and bootstrap confidence intervals."""

import math
from collections.abc import Sequence

import numpy as np

Z_95 = 1.959963984540054


def wilson(successes: int, trials: int, z: float = Z_95) -> tuple[float, float]:
    """Return the Wilson score interval of a proportion.

    Unlike the normal approximation it stays inside [0, 1] and is useful for 0 or n successes,
    which is common for rare violations. With no trials nothing is known: (0, 1).
    """
    if trials <= 0:
        return 0.0, 1.0
    if not 0 <= successes <= trials:
        raise ValueError("successes must be between 0 and trials")
    p = successes / trials
    denominator = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denominator
    margin = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denominator
    # At 0 or n successes the bound is exactly 0 or 1; floating point would leave a tiny remainder.
    low = 0.0 if successes == 0 else max(0.0, centre - margin)
    high = 1.0 if successes == trials else min(1.0, centre + margin)
    return low, high


def ratio(numerator: int, denominator: int) -> float | None:
    """Return a proportion, or None when it is undefined (0 / 0)."""
    return numerator / denominator if denominator else None


def percentile(values: Sequence[float], q: float) -> float:
    """Return the q-th percentile (0-100) with linear interpolation."""
    if not values:
        raise ValueError("no values")
    return float(np.percentile(np.asarray(values, dtype=np.float64), q))


def bootstrap_ci(
    values: Sequence[float], q: float, iterations: int = 1000, seed: int = 0
) -> tuple[float, float]:
    """Return a 95 % percentile-bootstrap interval for the q-th percentile of ``values``.

    Seeded, so the same values always give the same interval.
    """
    data = np.asarray(values, dtype=np.float64)
    if data.size == 0:
        raise ValueError("no values")
    random = np.random.default_rng(seed)
    samples = random.choice(data, size=(iterations, data.size), replace=True)
    estimates = np.percentile(samples, q, axis=1)
    low, high = np.percentile(estimates, [2.5, 97.5])
    return float(low), float(high)
