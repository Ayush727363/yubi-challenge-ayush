"""Maps a rule's detector type to its detector function."""

from collections.abc import Callable, Mapping
from typing import Any

from callguard.detectors import (
    ai_honesty,
    authorization_scope,
    conditional_response,
    fact_consistency,
    pii_exposure,
    required_utterance,
    semantic_class,
    sequence,
    solicitation,
    time_window,
)
from callguard.engine.state import CallContext
from callguard.policy.models import PolicyRule
from callguard.schema import Finding

# A detector is a pure function of the call so far, the rule and the rule's parameters. The policy
# models guarantee that the parameters have the type the detector expects.
Detector = Callable[[CallContext, PolicyRule, Any], list[Finding]]

# Rules of this type are raised by the engine itself and have no detector function.
ENGINE = "engine"

DETECTORS: Mapping[str, Detector] = {
    "time_window": time_window.detect,
    "required_utterance": required_utterance.detect,
    "sequence": sequence.detect,
    "fact_consistency": fact_consistency.detect,
    "pii_exposure": pii_exposure.detect,
    "solicitation": solicitation.detect,
    "conditional_response": conditional_response.detect,
    "authorization_scope": authorization_scope.detect,
    "semantic_class": semantic_class.detect,
    "ai_honesty": ai_honesty.detect,
}
