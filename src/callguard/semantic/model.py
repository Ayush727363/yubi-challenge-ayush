"""The interface through which rules see the meaning of an agent turn.

Detectors only know ``SemanticModel``. The vocabulary (``lexicon.LexiconModel``) implements it
today; a classifier, or an ensemble of both, can take its place without a change to rules or
detectors.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from callguard.normalize import NormalizedText
from callguard.policy.params import SemanticClass


@dataclass(frozen=True, slots=True)
class Evidence:
    """Why a turn belongs to a class.

    ``probability`` is calibrated. ``deterministic`` marks evidence that counts as certain whatever
    the thresholds are. The span indexes the original text.
    """

    probability: float
    deterministic: bool
    start: int
    end: int


class SemanticModel(Protocol):
    """Assigns behaviour classes to an agent turn. Must be pure and safe to share between calls."""

    @property
    def sha(self) -> str:
        """Identify the model in every verdict."""
        ...

    def classify(
        self, agent: NormalizedText, customer: NormalizedText | None
    ) -> Mapping[SemanticClass, Evidence]:
        """Return the classes of an agent turn, given the customer turn before it.

        Classes without any evidence are left out.
        """
        ...
