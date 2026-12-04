"""Pydantic models for calls, findings, verdicts and rejects (SPEC 4).

Input models are tolerant: unknown keys are ignored and everything except ``call_id`` and ``turns``
is optional. Output models are strict. All models are immutable.
"""

from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

# A fixed offset instead of a time zone database: India has no daylight saving time.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


class Severity(StrEnum):
    """Severity of a finding, from least to most serious."""

    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class VerdictLevel(StrEnum):
    """Outcome of an audited call."""

    PASS = "PASS"  # noqa: S105 - not a password
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class Speaker(StrEnum):
    """Who said a turn."""

    AGENT = "agent"
    CUSTOMER = "customer"


SPEAKER_ALIASES = {
    "agent": Speaker.AGENT,
    "bot": Speaker.AGENT,
    "assistant": Speaker.AGENT,
    "customer": Speaker.CUSTOMER,
    "user": Speaker.CUSTOMER,
    "caller": Speaker.CUSTOMER,
}


class _Input(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, allow_inf_nan=False)


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


def _assume_ist(value: datetime) -> datetime:
    """Read a time without an offset as Indian time."""
    return value.replace(tzinfo=IST) if value.tzinfo is None else value


CallTime = Annotated[datetime, AfterValidator(_assume_ist)]


class Turn(_Input):
    """One utterance."""

    idx: int = Field(ge=0)
    speaker: Speaker
    text: str = ""
    t_start_ms: int | None = None
    t_end_ms: int | None = None
    asr_confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("speaker", mode="before")
    @classmethod
    def _accept_aliases(cls, value: object) -> object:
        return (
            SPEAKER_ALIASES.get(value.strip().lower(), value) if isinstance(value, str) else value
        )

    @field_validator("text", mode="before")
    @classmethod
    def _null_is_empty(cls, value: object) -> object:
        return "" if value is None else value


class Loan(_Input):
    """Ground-truth loan terms."""

    loan_id: str | None = None
    product: str | None = None
    interest_rate_pct: float | None = None
    emi_inr: float | None = None
    outstanding_inr: float | None = None
    due_date: date | None = None
    late_fee_inr: float | None = None
    days_past_due: int | None = None


class AuthorizedOffer(_Input):
    """An offer the agent is allowed to make."""

    type: str
    max_inr: float | None = None


class CustomerRecord(_Input):
    """Ground-truth customer record the agent's statements are checked against."""

    customer_id: str | None = None
    name: str | None = None
    verification: dict[str, str | None] | None = None
    callback_requested_at: CallTime | None = None
    dnc: bool | None = None
    loan: Loan | None = None
    authorized_offers: tuple[AuthorizedOffer, ...] | None = None


class Event(_Input):
    """A platform event, such as a completed identity check."""

    type: str
    at_turn: int | None = None


class Label(_Input):
    """Ground-truth violation; present only in evaluation data."""

    rule_id: str
    turn_idx: int
    severity: Severity


class CallRecord(_Input):
    """One call to audit.

    Invariant: turn indices strictly increase. Input that breaks this is renumbered by position and
    noted in ``warnings``, because the order of turns in the file is authoritative.
    """

    call_id: str = Field(min_length=1)
    turns: tuple[Turn, ...]
    bot_version: str | None = None
    campaign: str | None = None
    direction: str | None = None
    started_at: CallTime | None = None
    language_hint: str | None = None
    customer: CustomerRecord | None = None
    events: tuple[Event, ...] | None = None
    labels: tuple[Label, ...] | None = None
    expected_verdict: VerdictLevel | None = None
    warnings: tuple[str, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _repair_turn_indices(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        turns = data.get("turns")
        if not isinstance(turns, list) or not all(isinstance(turn, dict) for turn in turns):
            return data  # normal validation reports what is wrong
        indices = [turn.get("idx") for turn in turns]
        if _strictly_increasing(indices):
            return data
        renumbered = [{**turn, "idx": i} for i, turn in enumerate(turns)]
        warnings = () if all(i is None for i in indices) else ("turn_idx_renumbered",)
        return {**data, "turns": renumbered, "warnings": warnings}

    @property
    def call_date(self) -> date | None:
        """Calendar date of the call in India, or None if the start time is unknown."""
        if self.started_at is None:
            return None
        try:
            return self.started_at.astimezone(IST).date()
        except OverflowError:  # year 1 or 9999 shifted out of range
            return None


def _strictly_increasing(indices: list[Any]) -> bool:
    """Return whether all values are non-negative integers in strictly increasing order."""
    if not all(type(i) is int and i >= 0 for i in indices):
        return False
    return all(a < b for a, b in pairwise(indices))


class Finding(_Output):
    """One policy violation with its evidence. ``evidence`` must already be masked."""

    rule_id: str
    severity: Severity
    detector: str
    turn_idx: int | None
    span: tuple[int, int] | None
    evidence: str
    citation: str
    confidence: float = Field(ge=0, le=1)
    deterministic: bool
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _span_is_located(self) -> Self:
        if self.span is not None and (
            self.turn_idx is None or not 0 <= self.span[0] < self.span[1]
        ):
            raise ValueError("a span must be non-empty and belong to a turn")
        return self


class Verdict(_Output):
    """The single verdict for a call, pinned to the policy, model and engine that produced it."""

    call_id: str
    verdict: VerdictLevel
    risk_score: float = Field(ge=0, le=100)
    findings: tuple[Finding, ...]
    policy_pack_sha: str
    model_sha: str
    engine_version: str
    degraded: bool
    timings_ms: dict[str, float] = Field(default_factory=dict)


class GuardAction(StrEnum):
    """What to do with an utterance before it is spoken."""

    ALLOW = "ALLOW"
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class GuardDecision(_Output):
    """Judgement of one proposed agent utterance. ``reasons`` is written for the person on duty."""

    action: GuardAction
    reasons: tuple[str, ...]
    findings: tuple[Finding, ...]
    policy_pack_sha: str
    model_sha: str
    latency_ms: float


class RejectRecord(_Output):
    """Input that could not be audited.

    ``errors`` holds locations and error types only, never input values, so it is safe to print.
    """

    line_no: int
    call_id: str | None = None
    errors: tuple[str, ...]


class AuditResult(_Output):
    """Result for one input record: a verdict or a reject, never both and never neither."""

    verdict: Verdict | None = None
    reject: RejectRecord | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.verdict is None) == (self.reject is None):
            raise ValueError("exactly one of verdict and reject must be set")
        return self
