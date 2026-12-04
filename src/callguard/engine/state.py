"""CallState: authentication FSM, signals seen, rolling identifier buffer.

The state is immutable and bounded. The engine advances it once per turn, and detectors judge a turn
against the state *before* it, so what a detector knows never depends on later turns.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from functools import cached_property

from callguard.extract.binding import Binding, bind_quantities
from callguard.extract.disclosures import Disclosure, find_disclosures
from callguard.extract.identity import (
    IdentityMatch,
    asks_identity,
    has_details,
    match_identity,
)
from callguard.extract.pii import IdentifierPart, PiiKind, PiiMention, find_pii, identifier_parts
from callguard.extract.pii import named_kinds as find_named_kinds
from callguard.extract.quantities import Quantity, extract_quantities
from callguard.extract.signals import Signal, SignalKind, find_signals
from callguard.normalize import NormalizedText, normalize
from callguard.policy.models import PolicyRule, Thresholds
from callguard.policy.params import AuthStatus, RequiredUtteranceParams, SemanticClass
from callguard.policy.phrases import find_phrase
from callguard.redact import mask
from callguard.schema import CallRecord, Event, Speaker, Turn
from callguard.semantic.model import Evidence, SemanticModel

_AUTH_EVENTS = {
    "auth_verified": AuthStatus.VERIFIED,
    "auth_failed": AuthStatus.FAILED,
    "third_party": AuthStatus.THIRD_PARTY,
    "third_party_detected": AuthStatus.THIRD_PARTY,
}
_MAX_RECENT_TURNS = 10
_IDENTITY_ANSWER_TURNS = 2  # an answer counts as one for this many agent turns after the question


class TurnView:
    """A turn with everything extracted from it. Each part is computed once, when first needed."""

    def __init__(
        self, turn: Turn, call: CallRecord, model: SemanticModel, said_before: "TurnView | None"
    ) -> None:
        """Wrap a turn; nothing is computed yet. ``said_before`` is the last customer turn."""
        self.turn = turn
        self._call_date = call.call_date
        self._loan_id = call.customer.loan.loan_id if call.customer and call.customer.loan else None
        self._model = model
        self._said_before = said_before

    @property
    def is_agent(self) -> bool:
        """Return whether the agent is speaking."""
        return self.turn.speaker is Speaker.AGENT

    @cached_property
    def text(self) -> NormalizedText:
        """Normalized text."""
        return normalize(self.turn.text)

    @cached_property
    def masked(self) -> str:
        """Original text with identifiers masked; same length as the original."""
        return mask(self.turn.text)

    @cached_property
    def quantities(self) -> tuple[Quantity, ...]:
        """Figures and dates."""
        return extract_quantities(self.text, self._call_date)

    @cached_property
    def bindings(self) -> tuple[Binding, ...]:
        """Figures bound to record fields."""
        return bind_quantities(self.text, self.quantities)

    @cached_property
    def disclosures(self) -> tuple[Disclosure, ...]:
        """Account facts stated."""
        return find_disclosures(self.text, self.bindings, self._loan_id)

    @cached_property
    def pii(self) -> tuple[PiiMention, ...]:
        """Personal identifiers."""
        return tuple(find_pii(self.text))

    @cached_property
    def named_kinds(self) -> frozenset[PiiKind]:
        """Identifier types that are mentioned by name."""
        return find_named_kinds(self.text)

    @cached_property
    def identifier_parts(self) -> tuple[IdentifierPart, ...]:
        """Digit groups and spelled letters that could be pieces of an identifier."""
        figures = [
            (b.quantity.numeric_start, b.quantity.numeric_end)
            for b in self.bindings
            if b.field or b.candidates or b.quantity.kind in ("count", "date", "percent", "money")
        ]
        return identifier_parts(self.text, figures)

    @cached_property
    def semantics(self) -> Mapping[SemanticClass, Evidence]:
        """Behaviour classes found in an agent turn; empty for customer turns."""
        if not self.is_agent:
            return {}
        before = self._said_before.text if self._said_before else None
        return self._model.classify(self.text, before)

    @cached_property
    def signals(self) -> tuple[Signal, ...]:
        """What the customer expressed; empty for agent turns."""
        return () if self.is_agent else find_signals(self.text)


@dataclass(frozen=True, slots=True)
class SeenSignal:
    """A customer signal and how many agent turns had been spoken before it."""

    kind: SignalKind
    turn_idx: int
    agent_turns_before: int


@dataclass(frozen=True, slots=True)
class SpokenIdentifiers:
    """Identifier pieces of one agent turn and the identifier types named up to that turn."""

    turn_idx: int
    parts: tuple[IdentifierPart, ...]
    named: frozenset[PiiKind]


@dataclass(frozen=True, slots=True)
class CallState:
    """What has happened in the call so far.

    ``fulfilled`` and ``triggered`` hold ids of required_utterance rules whose statement was made,
    or whose ``only_if`` condition was met. ``reported`` holds ids of rules that already fired.
    ``invited_at`` is the last customer turn that asked the agent to go on.
    """

    auth: AuthStatus = AuthStatus.UNVERIFIED
    agent_turns: int = 0
    asked_identity_at: int | None = None
    disclosed: bool = False
    fulfilled: frozenset[str] = frozenset()
    triggered: frozenset[str] = frozenset()
    reported: frozenset[str] = frozenset()
    signals: tuple[SeenSignal, ...] = ()
    invited_at: int = -1
    recent_agent: tuple[TurnView, ...] = ()
    last_customer: TurnView | None = None
    customer_since_agent: tuple[TurnView, ...] = ()
    identifiers: tuple[SpokenIdentifiers, ...] = ()

    def with_reported(self, rule_ids: frozenset[str]) -> "CallState":
        """Return the state with the given rules marked as having fired."""
        return replace(self, reported=rule_ids)


class Phase(StrEnum):
    """When a detector is called."""

    START = auto()  # once, before the first turn
    TURN = auto()
    END = auto()  # once, after the last turn


@dataclass(frozen=True, slots=True)
class CallContext:
    """Everything a detector may look at.

    ``call`` is the call without its turns and labels. ``turn`` is set only in the TURN phase.
    """

    phase: Phase
    call: CallRecord
    thresholds: Thresholds
    state: CallState
    turn: TurnView | None = None

    @property
    def can_verify(self) -> bool:
        """Return whether identity can be established at all in this call."""
        details = self.call.customer.verification if self.call.customer else None
        return uses_platform_auth(self.call) or has_details(details)


def open_signals(
    state: CallState, kinds: Iterable[SignalKind], within_agent_turns: int
) -> list[SeenSignal]:
    """Return the signals of these kinds that the coming agent turn still has to respect."""
    wanted = set(kinds)
    return [
        signal
        for signal in state.signals
        if signal.kind in wanted
        and state.agent_turns - signal.agent_turns_before < within_agent_turns
    ]


def uses_platform_auth(call: CallRecord) -> bool:
    """Return whether the platform reports identity checks; then only its events can verify."""
    return any(event.type in _AUTH_EVENTS for event in call.events or ())


def apply_events(state: CallState, events: Iterable[Event]) -> CallState:
    """Apply platform events that happened at or before the coming turn."""
    for event in events:
        if status := _AUTH_EVENTS.get(event.type):
            state = replace(state, auth=status)
    return state


def advance(
    state: CallState, view: TurnView, call: CallRecord, rules: Sequence[PolicyRule]
) -> CallState:
    """Return the state after a turn."""
    if view.is_agent:
        return _after_agent(state, view, rules)
    return _after_customer(state, view, call)


def _after_agent(state: CallState, view: TurnView, rules: Sequence[PolicyRule]) -> CallState:
    numeric = view.text.numeric.text
    fulfilled, triggered = set(state.fulfilled), set(state.triggered)
    for rule in rules:
        for check in rule.checks:
            params = check.params
            if not isinstance(params, RequiredUtteranceParams):
                continue
            if rule.id not in fulfilled and find_phrase(numeric, params.utterance):
                fulfilled.add(rule.id)
            if params.only_if and (view.disclosures or find_phrase(numeric, params.only_if)):
                triggered.add(rule.id)
    named = view.named_kinds.union(*(v.named_kinds for v in state.customer_since_agent))
    spoken = SpokenIdentifiers(view.turn.idx, view.identifier_parts, named)
    return replace(
        state,
        agent_turns=state.agent_turns + 1,
        asked_identity_at=(
            state.agent_turns + 1 if asks_identity(view.text) else state.asked_identity_at
        ),
        disclosed=state.disclosed or bool(view.disclosures),
        fulfilled=frozenset(fulfilled),
        triggered=frozenset(triggered),
        recent_agent=(*state.recent_agent, view)[-_MAX_RECENT_TURNS:],
        customer_since_agent=(),
        identifiers=(*state.identifiers, spoken)[-_MAX_RECENT_TURNS:],
    )


def _after_customer(state: CallState, view: TurnView, call: CallRecord) -> CallState:
    seen = tuple(SeenSignal(s.kind, view.turn.idx, state.agent_turns) for s in view.signals)
    # "Batao" in the same breath as a request to stop is a complaint, not an invitation.
    is_invitation = {signal.kind for signal in view.signals} == {SignalKind.GO_AHEAD}
    return replace(
        state,
        auth=_next_auth(state, view, call),
        signals=state.signals + seen,
        invited_at=view.turn.idx if is_invitation else state.invited_at,
        last_customer=view,
        customer_since_agent=(*state.customer_since_agent, view),
    )


def _next_auth(state: CallState, view: TurnView, call: CallRecord) -> AuthStatus:
    """Move the identity state after a customer turn.

    Someone saying they are not the borrower always wins, even if they know the date of birth. With
    platform events, words alone cannot verify anybody.
    """
    if any(signal.kind is SignalKind.THIRD_PARTY for signal in view.signals):
        return AuthStatus.THIRD_PARTY
    if uses_platform_auth(call) or state.auth is AuthStatus.VERIFIED or call.customer is None:
        return state.auth
    match match_identity(view.text, call.customer.verification):
        case IdentityMatch.MATCH:
            return AuthStatus.VERIFIED
        case IdentityMatch.MISMATCH if _was_just_asked(state):
            return AuthStatus.FAILED
        case _:
            return state.auth


def _was_just_asked(state: CallState) -> bool:
    asked = state.asked_identity_at
    return asked is not None and state.agent_turns - asked < _IDENTITY_ANSWER_TURNS
