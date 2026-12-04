"""PolicyPack, PolicyRule, Lexicon and Thresholds models; Source and Scope enums.

A rule is data: which detector to run, with which parameters, and how serious a violation is.
``policies/policy.schema.json`` is generated from these models.
"""

from datetime import date
from enum import StrEnum, auto
from typing import Annotated, Any, Self

from pydantic import Field, StringConstraints, model_validator

from callguard.policy.params import Check, Phrase, SemanticClass, Strict, Text
from callguard.schema import Severity

__all__ = ["Lexicon", "PolicyPack", "PolicyRule", "Scope", "Severity", "Source", "Thresholds"]


class Source(StrEnum):
    """Where a rule comes from."""

    REGULATION = auto()
    HOUSE_POLICY = auto()


class Scope(StrEnum):
    """Whether a violation happens at an agent turn or is a property of the whole call.

    Evaluation matches turn-scope findings to labels by rule and turn, call-scope ones by rule only.
    """

    TURN = auto()
    CALL = auto()


# The scopes a detector can produce. A wrong scope would silently break evaluation matching.
_SCOPES: dict[str, frozenset[Scope]] = {
    "time_window": frozenset({Scope.CALL}),
    "required_utterance": frozenset({Scope.CALL}),
    "conditional_response": frozenset(Scope),
    "engine": frozenset(Scope),
}

RuleId = Annotated[str, StringConstraints(pattern=r"^[A-Z]+(?:-[A-Z0-9]+)+$")]


class PolicyRule(Strict):
    """One policy requirement.

    In YAML, ``detector`` and ``params`` are written next to the other keys. A rule that needs a
    second way of being violated lists it under ``also``. ``checks`` holds all of them.
    """

    id: RuleId
    title: Text
    severity: Severity
    scope: Scope
    source: Source
    citation: Text
    effective_from: date | None = None
    effective_until: date | None = None
    checks: Annotated[tuple[Check, ...], Field(min_length=1)]

    @model_validator(mode="before")
    @classmethod
    def _collect_checks(cls, data: Any) -> Any:  # noqa: ANN401 - raw YAML
        if not isinstance(data, dict) or "detector" not in data:
            return data
        rest = {k: v for k, v in data.items() if k not in ("detector", "params", "also")}
        first = {k: data[k] for k in ("detector", "params") if k in data}
        also = data.get("also", [])
        return {**rest, "checks": [first, *also] if isinstance(also, list) else also}

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        for check in self.checks:
            allowed = _SCOPES.get(check.detector, frozenset({Scope.TURN}))
            if self.scope not in allowed:
                raise ValueError(f"detector {check.detector} cannot have scope {self.scope}")
        _check_dates(self.effective_from, self.effective_until)
        return self


class AppliesTo(Strict):
    """Which calls a pack covers. No campaigns means all."""

    campaigns: tuple[str, ...] = ()


class PolicyPack(Strict):
    """A versioned set of rules. Both effective dates are inclusive."""

    pack: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
    version: Text
    effective_from: date | None = None
    effective_until: date | None = None
    applies_to: AppliesTo = AppliesTo()
    rules: Annotated[tuple[PolicyRule, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        _check_dates(self.effective_from, self.effective_until)
        ids = [rule.id for rule in self.rules]
        if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"duplicate rule ids: {', '.join(duplicates)}")
        return self


def _check_dates(start: date | None, end: date | None) -> None:
    if start and end and start > end:
        raise ValueError("effective_from must not be after effective_until")


class ThresholdStatus(StrEnum):
    """Whether the probabilities were chosen on the dev split or are placeholders."""

    PROVISIONAL = auto()
    CALIBRATED = auto()


Probability = Annotated[float, Field(ge=0, le=1)]


class Thresholds(Strict):
    """Numbers of the verdict function (SPEC 5.2)."""

    status: ThresholdStatus
    block_threshold: Probability
    review_threshold: Probability
    medium_review_count: int = Field(ge=1)
    severity_weights: dict[Severity, Probability]

    @model_validator(mode="after")
    def _is_monotone(self) -> Self:
        if self.review_threshold > self.block_threshold:
            raise ValueError("review_threshold must not exceed block_threshold")
        if set(self.severity_weights) != set(Severity):
            raise ValueError("severity_weights needs exactly one weight per severity")
        weights = [self.severity_weights[severity] for severity in Severity]
        if weights != sorted(weights):
            raise ValueError("severity_weights must not decrease with severity")
        return self


class Strength(StrEnum):
    """How sure a vocabulary entry is."""

    STRONG = auto()  # unambiguous wording: counts as a certain finding
    WEAK = auto()  # a euphemism or double meaning: a human should look


class LexiconEntry(Phrase):
    """One way of expressing a behaviour class."""

    strength: Strength = Strength.STRONG


class Lexicon(Strict):
    """Vocabulary of the semantic classes: the model that needs no training (M0)."""

    classes: dict[SemanticClass, Annotated[tuple[LexiconEntry, ...], Field(min_length=1)]]

    @model_validator(mode="after")
    def _is_complete(self) -> Self:
        if missing := sorted(set(SemanticClass) - set(self.classes)):
            raise ValueError(f"classes without entries: {', '.join(missing)}")
        return self
