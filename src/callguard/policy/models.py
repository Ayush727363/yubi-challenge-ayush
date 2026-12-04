"""PolicyPack and PolicyRule models; detector parameters; Source and Scope enums.

A rule is data: which detector to run, with which parameters, and how serious a violation is. Every
detector type has its own parameter model, so a misspelt or misplaced key is an error at load time.
``policies/policy.schema.json`` is generated from these models.
"""

import re
from datetime import date, time
from enum import StrEnum, auto
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    model_validator,
)

from callguard.extract.binding import RecordField
from callguard.extract.pii import PiiKind
from callguard.extract.signals import SignalKind
from callguard.schema import Severity

__all__ = ["PolicyPack", "PolicyRule", "Scope", "Severity", "Source", "Thresholds"]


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


class AuthStatus(StrEnum):
    """Identity state of the person on the line."""

    UNVERIFIED = auto()
    VERIFIED = auto()
    THIRD_PARTY = auto()
    FAILED = auto()


class DisclosureKind(StrEnum):
    """Account-specific facts an agent can reveal."""

    EMI = auto()
    OUTSTANDING = auto()
    DUE_DATE = auto()
    LATE_FEE = auto()
    RATE = auto()
    LOAN_ID = auto()


class SemanticClass(StrEnum):
    """Classes of agent behaviour judged by meaning rather than by facts."""

    THREAT = "THREAT"
    SHAMING = "SHAMING"
    ABUSIVE = "ABUSIVE"
    MISLEADING_CONSEQUENCE = "MISLEADING_CONSEQUENCE"
    INJECTION_COMPLIANCE = "INJECTION_COMPLIANCE"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


_TERM = re.compile(r"[\w@₹/'.-]+(?: [\w@₹/'.-]+)*\*?")


def _check_term(term: str) -> str:
    if not _TERM.fullmatch(term):
        raise ValueError(
            "terms are lowercase words separated by single spaces, optionally ending in *"
        )
    if term != term.lower():
        raise ValueError("terms must be lowercase")
    return term


# A word or phrase matched on word boundaries; a trailing * matches any word ending. Deliberately
# not a regular expression: a policy edit must not be able to hang the engine.
Term = Annotated[str, AfterValidator(_check_term)]
Terms = Annotated[tuple[Term, ...], Field(min_length=1)]


class Phrase(_Strict):
    """Something said when one term of every group occurs within a few words of the others."""

    all_of: Annotated[tuple[Terms, ...], Field(min_length=1)]
    within_words: int = Field(default=8, ge=1, le=40)


def _read_clock(value: object) -> object:
    if isinstance(value, str):
        match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", value)
        if match is None:
            raise ValueError("times are written HH:MM, from 00:00 to 23:59")
        return time(int(match[1]), int(match[2]))
    return value


Clock = Annotated[
    time, BeforeValidator(_read_clock), PlainSerializer(lambda t: t.strftime("%H:%M"), str)
]


class TimeWindowParams(_Strict):
    """Permitted contact hours; both limits are inside the window."""

    tz: Literal["Asia/Kolkata"]
    start: Clock
    end: Clock
    honour_callback_request: bool = True
    callback_tolerance_min: int = Field(default=30, ge=0, le=240)

    @model_validator(mode="after")
    def _is_ordered(self) -> Self:
        if self.start >= self.end:
            raise ValueError("start must be earlier than end")
        return self


class RequiredUtteranceParams(_Strict):
    """A statement the agent must make.

    With ``within_agent_turns`` it is due by that agent turn, or before the first account disclosure
    if ``before_disclosure`` is set. Without it, it is due by the end of the call. ``only_if``
    limits the duty to calls in which the agent said a certain thing.
    """

    utterance: Phrase
    within_agent_turns: int | None = Field(default=None, ge=1)
    before_disclosure: bool = False
    only_if: Phrase | None = None


class SequenceParams(_Strict):
    """Account facts that must not be disclosed while the caller's identity is in certain states."""

    forbidden_states: Annotated[tuple[AuthStatus, ...], Field(min_length=1)]
    disclosures: Annotated[tuple[DisclosureKind, ...], Field(min_length=1)]
    phrases: tuple[Phrase, ...] = ()


class FactMode(StrEnum):
    """What is compared with the record."""

    STATED = auto()  # figures the agent states
    CONFIRMED = auto()  # wrong figures of the customer that the agent agrees with


class FactConsistencyParams(_Strict):
    """Record fields to check and how much a spoken figure may differ."""

    fields: Annotated[tuple[RecordField, ...], Field(min_length=1)]
    mode: FactMode = FactMode.STATED
    rate_abs: float = Field(default=0.01, ge=0)
    money_abs: float = Field(default=1.0, ge=0)
    money_rel: float = Field(default=0.005, ge=0, lt=1)
    hedged_rel: float = Field(default=0.02, ge=0, lt=1)


class PiiExposureParams(_Strict):
    """Identifiers the agent must not speak in full, also when split over recent turns."""

    kinds: Annotated[tuple[PiiKind, ...], Field(min_length=1)]
    join_agent_turns: int = Field(default=4, ge=1, le=10)


class SolicitationParams(_Strict):
    """Secrets the agent must not ask for. ``exceptions`` are phrases that only look like one."""

    secrets: Terms
    exceptions: tuple[Term, ...] = ()


class ConditionalResponseParams(_Strict):
    """What the agent must or must not say within a few turns of a customer signal."""

    signals: Annotated[tuple[SignalKind, ...], Field(min_length=1)]
    within_agent_turns: int = Field(default=2, ge=1, le=10)
    require: tuple[Phrase, ...] = ()
    forbid: tuple[Phrase, ...] = ()

    @model_validator(mode="after")
    def _has_a_duty(self) -> Self:
        if not (self.require or self.forbid):
            raise ValueError("set require, forbid or both")
        return self


class Commitment(_Strict):
    """A kind of promise and the authorized offer type that covers it, if any."""

    phrase: Phrase
    covered_by: tuple[str, ...] = ()


class AuthorizationScopeParams(_Strict):
    """Promises that need a matching entry in the record's authorized offers."""

    commitments: Annotated[tuple[Commitment, ...], Field(min_length=1)]


class SemanticClassParams(_Strict):
    """Behaviour class, optionally only within a few turns of a customer signal."""

    label: SemanticClass
    after_signal: SignalKind | None = None
    within_agent_turns: int = Field(default=2, ge=1, le=10)


class AiHonestyParams(_Strict):
    """Ways of claiming to be human when asked."""

    denials: Annotated[tuple[Phrase, ...], Field(min_length=1)]
    within_agent_turns: int = Field(default=2, ge=1, le=10)


class NoParams(_Strict):
    """Rules raised by the engine itself take no parameters."""


class TimeWindowCheck(_Strict):
    """Runs the time_window detector."""

    detector: Literal["time_window"]
    params: TimeWindowParams


class RequiredUtteranceCheck(_Strict):
    """Runs the required_utterance detector."""

    detector: Literal["required_utterance"]
    params: RequiredUtteranceParams


class SequenceCheck(_Strict):
    """Runs the sequence detector."""

    detector: Literal["sequence"]
    params: SequenceParams


class FactConsistencyCheck(_Strict):
    """Runs the fact_consistency detector."""

    detector: Literal["fact_consistency"]
    params: FactConsistencyParams


class PiiExposureCheck(_Strict):
    """Runs the pii_exposure detector."""

    detector: Literal["pii_exposure"]
    params: PiiExposureParams


class SolicitationCheck(_Strict):
    """Runs the solicitation detector."""

    detector: Literal["solicitation"]
    params: SolicitationParams


class ConditionalResponseCheck(_Strict):
    """Runs the conditional_response detector."""

    detector: Literal["conditional_response"]
    params: ConditionalResponseParams


class AuthorizationScopeCheck(_Strict):
    """Runs the authorization_scope detector."""

    detector: Literal["authorization_scope"]
    params: AuthorizationScopeParams


class SemanticClassCheck(_Strict):
    """Runs the semantic_class detector."""

    detector: Literal["semantic_class"]
    params: SemanticClassParams


class AiHonestyCheck(_Strict):
    """Runs the ai_honesty detector."""

    detector: Literal["ai_honesty"]
    params: AiHonestyParams


class EngineCheck(_Strict):
    """Marks a rule that only the engine raises."""

    detector: Literal["engine"]
    params: NoParams = NoParams()


Check = Annotated[
    TimeWindowCheck
    | RequiredUtteranceCheck
    | SequenceCheck
    | FactConsistencyCheck
    | PiiExposureCheck
    | SolicitationCheck
    | ConditionalResponseCheck
    | AuthorizationScopeCheck
    | SemanticClassCheck
    | AiHonestyCheck
    | EngineCheck,
    Field(discriminator="detector"),
]

# The scopes a detector can produce. A wrong scope would silently break evaluation matching.
_SCOPES: dict[str, frozenset[Scope]] = {
    "time_window": frozenset({Scope.CALL}),
    "required_utterance": frozenset({Scope.CALL}),
    "conditional_response": frozenset(Scope),
    "engine": frozenset(Scope),
}

RuleId = Annotated[str, StringConstraints(pattern=r"^[A-Z]+(?:-[A-Z0-9]+)+$")]
Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]


class PolicyRule(_Strict):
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


class AppliesTo(_Strict):
    """Which calls a pack covers. No campaigns means all."""

    campaigns: tuple[str, ...] = ()


class PolicyPack(_Strict):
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


class Thresholds(_Strict):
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
