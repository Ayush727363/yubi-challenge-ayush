"""Model M0: recognises behaviour classes by the vocabulary in ``policies/lexicon.yaml``."""

from collections.abc import Mapping

from callguard.normalize import NormalizedText
from callguard.policy.models import Lexicon, Strength
from callguard.policy.params import SemanticClass
from callguard.policy.phrases import find_phrase
from callguard.semantic.model import Evidence

_WEAK_PROBABILITY = 0.6  # above any sensible review threshold, below any block threshold


class LexiconModel:
    """A vocabulary as a SemanticModel. It looks only at the agent's words, not at the context."""

    sha = "lexicon"  # the vocabulary itself is part of the policy sha

    def __init__(self, lexicon: Lexicon) -> None:
        """Use the vocabulary of a policy set."""
        self._entries = {
            label: sorted(entries, key=lambda entry: entry.strength is Strength.WEAK)
            for label, entries in lexicon.classes.items()
        }

    def classify(
        self, agent: NormalizedText, customer: NormalizedText | None
    ) -> Mapping[SemanticClass, Evidence]:
        """Return the classes whose wording occurs, preferring strong entries over weak ones."""
        found: dict[SemanticClass, Evidence] = {}
        for label, entries in self._entries.items():
            for entry in entries:
                if span := find_phrase(agent.numeric.text, entry):
                    is_strong = entry.strength is Strength.STRONG
                    found[label] = Evidence(
                        1.0 if is_strong else _WEAK_PROBABILITY,
                        is_strong,
                        *agent.numeric.to_original(*span),
                    )
                    break
        return found
