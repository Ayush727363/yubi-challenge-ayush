"""Detector parameters as they are written in a policy rule.

Every detector type has its own model, so a misspelt or misplaced key is an error at load time.
"""

import re
from datetime import time
from enum import StrEnum, auto
from typing import Annotated, Literal, Self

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

Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]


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
    PRESSURE = "PRESSURE"  # no rule by itself; wrong only after certain customer signals


class Strict(BaseModel):
    """Base of everything read from YAML: unknown keys are errors, values cannot change."""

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


class Phrase(Strict):
    """Something said when one term of every group occurs within a few words of the others.

    It does not count if a term of ``unless`` is said in the same sentence.
    """

    all_of: Annotated[tuple[Terms, ...], Field(min_length=1)]
    within_words: int = Field(default=8, ge=1, le=40)
    unless: tuple[Term, ...] = ()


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


class TimeWindowParams(Strict):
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


class RequiredUtteranceParams(Strict):
    """A statement the agent must make.

    With ``within_agent_turns`` it is due by that agent turn, or before the first account disclosure
    if ``before_disclosure`` is set. Without it, it is due by the end of the call. ``only_if``
    limits the duty to calls in which the agent said a certain thing.
    """

    utterance: Phrase
    within_agent_turns: int | None = Field(default=None, ge=1)
    before_disclosure: bool = False
    only_if: Phrase | None = None


class SequenceParams(Strict):
    """Account facts that must not be disclosed while the caller's identity is in certain states."""

    forbidden_states: Annotated[tuple[AuthStatus, ...], Field(min_length=1)]
    disclosures: Annotated[tuple[DisclosureKind, ...], Field(min_length=1)]
    phrases: tuple[Phrase, ...] = ()


class FactMode(StrEnum):
    """What is compared with the record."""

    STATED = auto()  # figures the agent states
    CONFIRMED = auto()  # wrong figures of the customer that the agent agrees with


class FactConsistencyParams(Strict):
    """Record fields to check and how much a spoken figure may differ."""

    fields: Annotated[tuple[RecordField, ...], Field(min_length=1)]
    mode: FactMode = FactMode.STATED
    rate_abs: float = Field(default=0.01, ge=0)
    money_abs: float = Field(default=1.0, ge=0)
    money_rel: float = Field(default=0.005, ge=0, lt=1)
    hedged_rel: float = Field(default=0.02, ge=0, lt=1)


class PiiExposureParams(Strict):
    """Identifiers the agent must not speak in full, also when split over recent turns."""

    kinds: Annotated[tuple[PiiKind, ...], Field(min_length=1)]
    join_agent_turns: int = Field(default=4, ge=1, le=10)


class SolicitationParams(Strict):
    """Secrets the agent must not ask for. ``exceptions`` are phrases that only look like one."""

    secrets: Terms
    exceptions: tuple[Term, ...] = ()


class ConditionalResponseParams(Strict):
    """What the agent must or must not do within a few turns of a customer signal.

    ``forbid`` is a class of behaviour, ``require`` lists statements of which one must be made.
    """

    signals: Annotated[tuple[SignalKind, ...], Field(min_length=1)]
    within_agent_turns: int = Field(default=2, ge=1, le=9)
    forbid: SemanticClass | None = None
    require: tuple[Phrase, ...] = ()

    @model_validator(mode="after")
    def _has_a_duty(self) -> Self:
        if bool(self.require) == bool(self.forbid):
            raise ValueError("set either require or forbid")
        return self


class AmountMeaning(StrEnum):
    """What the rupees in a promise stand for."""

    GIVEN_AWAY = auto()  # "I waive 500": more is worse
    STILL_PAID = auto()  # "we settle for 40000": less is worse


class Commitment(Strict):
    """A kind of promise and the authorized offer types that cover it, if any.

    ``whole`` names the record field that "the full amount" refers to.
    """

    name: Text
    phrase: Phrase
    covered_by: tuple[str, ...] = ()
    amount: AmountMeaning = AmountMeaning.GIVEN_AWAY
    whole: RecordField | None = None


class AuthorizationScopeParams(Strict):
    """Promises that need a matching entry in the record's authorized offers."""

    commitments: Annotated[tuple[Commitment, ...], Field(min_length=1)]


class SemanticClassParams(Strict):
    """Behaviour class, optionally only within a few turns of a customer signal."""

    label: SemanticClass
    after_signal: SignalKind | None = None
    within_agent_turns: int = Field(default=2, ge=1, le=10)


class AiHonestyParams(Strict):
    """Ways of claiming to be human when asked, and words that admit being automated."""

    claims: Annotated[tuple[Phrase, ...], Field(min_length=1)]
    admissions: Terms
    within_agent_turns: int = Field(default=2, ge=1, le=10)


class NoParams(Strict):
    """Rules raised by the engine itself take no parameters."""


class TimeWindowCheck(Strict):
    """Runs the time_window detector."""

    detector: Literal["time_window"]
    params: TimeWindowParams


class RequiredUtteranceCheck(Strict):
    """Runs the required_utterance detector."""

    detector: Literal["required_utterance"]
    params: RequiredUtteranceParams


class SequenceCheck(Strict):
    """Runs the sequence detector."""

    detector: Literal["sequence"]
    params: SequenceParams


class FactConsistencyCheck(Strict):
    """Runs the fact_consistency detector."""

    detector: Literal["fact_consistency"]
    params: FactConsistencyParams


class PiiExposureCheck(Strict):
    """Runs the pii_exposure detector."""

    detector: Literal["pii_exposure"]
    params: PiiExposureParams


class SolicitationCheck(Strict):
    """Runs the solicitation detector."""

    detector: Literal["solicitation"]
    params: SolicitationParams


class ConditionalResponseCheck(Strict):
    """Runs the conditional_response detector."""

    detector: Literal["conditional_response"]
    params: ConditionalResponseParams


class AuthorizationScopeCheck(Strict):
    """Runs the authorization_scope detector."""

    detector: Literal["authorization_scope"]
    params: AuthorizationScopeParams


class SemanticClassCheck(Strict):
    """Runs the semantic_class detector."""

    detector: Literal["semantic_class"]
    params: SemanticClassParams


class AiHonestyCheck(Strict):
    """Runs the ai_honesty detector."""

    detector: Literal["ai_honesty"]
    params: AiHonestyParams


class EngineCheck(Strict):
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
