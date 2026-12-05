"""Isotonic calibration, fitted offline on dev and applied at runtime with numpy only.

The fitted step function is stored as its breakpoints; between them the probability is interpolated
linearly, outside them it is held constant, as scikit-learn's IsotonicRegression does.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class Calibrator:
    """Maps a raw score to a calibrated probability. Monotone non-decreasing."""

    x: tuple[float, ...]
    y: tuple[float, ...]

    def __post_init__(self) -> None:
        """Refuse breakpoints that would not give a monotone map into [0, 1]."""
        if len(self.x) != len(self.y) or not self.x:
            raise ValueError("one probability per breakpoint")
        if any(b < a for a, b in zip(self.x, self.x[1:], strict=False)):
            raise ValueError("breakpoints must increase")
        if any(b < a for a, b in zip(self.y, self.y[1:], strict=False)):
            raise ValueError("probabilities must not decrease")
        if not all(0 <= p <= 1 for p in self.y):
            raise ValueError("probabilities must be in [0, 1]")

    def __call__(self, score: float) -> float:
        """Return the calibrated probability of a raw score."""
        return float(np.interp(score, self.x, self.y))

    @classmethod
    def from_json(cls, data: Mapping[str, Sequence[float]]) -> "Calibrator":
        """Build from ``{"x": [...], "y": [...]}``."""
        return cls(tuple(float(v) for v in data["x"]), tuple(float(v) for v in data["y"]))
