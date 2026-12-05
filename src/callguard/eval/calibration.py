"""Reliability bins and expected calibration error."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Bin:
    """Predictions whose probability fell into [low, high)."""

    low: float
    high: float
    count: int
    mean_probability: float | None
    observed_rate: float | None


def reliability(
    probabilities: Sequence[float], outcomes: Sequence[bool], bins: int = 10
) -> list[Bin]:
    """Group predictions into equal-width bins. The last bin includes 1.0."""
    if len(probabilities) != len(outcomes):
        raise ValueError("one outcome per probability")
    grouped: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
    for p, outcome in zip(probabilities, outcomes, strict=True):
        if not 0 <= p <= 1:
            raise ValueError("probabilities must be in [0, 1]")
        grouped[min(int(p * bins), bins - 1)].append((p, outcome))
    result = []
    for i, members in enumerate(grouped):
        n = len(members)
        result.append(
            Bin(
                low=i / bins,
                high=(i + 1) / bins,
                count=n,
                mean_probability=sum(p for p, _ in members) / n if n else None,
                observed_rate=sum(o for _, o in members) / n if n else None,
            )
        )
    return result


def expected_calibration_error(
    probabilities: Sequence[float], outcomes: Sequence[bool], bins: int = 10
) -> float:
    """Return the count-weighted mean gap between predicted probability and observed rate."""
    total = len(probabilities)
    if total == 0:
        raise ValueError("no predictions")
    return sum(
        b.count / total * abs(b.mean_probability - b.observed_rate)
        for b in reliability(probabilities, outcomes, bins)
        if b.mean_probability is not None and b.observed_rate is not None
    )
