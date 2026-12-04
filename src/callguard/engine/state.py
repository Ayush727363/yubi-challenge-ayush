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
from callguard.extract.pii import (
    IdentifierPart,
    PiiKind,
    PiiMention,
    code_pieces,
    find_pii,
    identifier_parts,
)
from callguard.extract.pii import named_kinds as find_named_kinds
from callguard.extract.quantities import Quantity, extract_quantities
from callguard.extract.signals import Signal, SignalKind, find_signals
from callguard.normalize import NormalizedText, normalize
from callguard.policy.models import PolicyRule, Thresholds
from callguard.policy.params import AuthStatus, Phrase, RequiredUtteranceParams, SemanticClass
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
_MAX_RECENT_SPEECHES = 10
_IDENTITY_ANSWER_SPEECHES = 2  # an answer counts as one for this many speeches after the question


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
        """Original text for use as evidence; same length as the original.

        Hides identifiers, and also pieces that could be put together with those of other turns.
        """
        characters = list(mask(self.turn.text))
        pieces = [(part.start, part.end) for part in self.identifier_parts]
        for start, end in [*pieces, *code_pieces(self.text)]:
            for i in range(start, end):
                if characters[i].isalnum():
                    characters[i] = "X"
        return "".join(characters)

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
    """A customer signal and how many speeches the agent had made before it."""

    kind: SignalKind
    turn_idx: int
    speeches_before: int


@dataclass(frozen=True, slots=True)
class Speech:
    """What the agent said between two customer turns, in however many pieces it was recognised.

    Recognisers cut a speech at pauses, so "within two agent turns" has to mean two speeches.
    ``named`` holds the identifier types named by the customer before it.
    """

    views: tuple[TurnView, ...]
    named: frozenset[PiiKind]

    @property
    def last(self) -> TurnView:
        """Return the last piece."""
        return self.views[-1]

    @property
    def named_kinds(self) -> frozenset[PiiKind]:
        """Return the identifier types named before or in the speech."""
        return self.named.union(*(view.named_kinds for view in self.views))

    @property
    def parts(self) -> list[tuple[int, IdentifierPart]]:
        """Return the identifier pieces with the turns they were said in."""
        return [(v.turn.idx, part) for v in self.views for part in v.identifier_parts]

    def says(self, phrase: Phrase) -> bool:
        """Return whether a phrase is said, also across a pause."""
        return any(find_phrase(text, phrase) for text in self._texts)

    @property
    def _texts(self) -> list[str]:
        texts = [view.text.numeric.text for view in self.views]
        return texts if len(texts) == 1 else [*texts, " ".join(texts)]


@dataclass(frozen=True, slots=True)
class CallState:
    """What has happened in the call so far.

    ``speeches`` counts the agent's speeches, including ``speech``, the one still going on.
    ``fulfilled`` and ``triggered`` hold ids of required_utterance rules whose statement was made,
    or whose ``only_if`` condition was met. ``reported`` holds ids of rules that already fired.
    ``invited_at`` is the last customer turn that asked the agent to go on.
    """

    platform_auth: bool = False
    auth: AuthStatus = AuthStatus.UNVERIFIED
    speeches: int = 0
    speech: Speech | None = None
    recent: tuple[Speech, ...] = ()
    asked_identity_at: int | None = None
    disclosed: bool = False
    fulfilled: frozenset[str] = frozenset()
    triggered: frozenset[str] = frozenset()
    reported: frozenset[str] = frozenset()
    signals: tuple[SeenSignal, ...] = ()
    invited_at: int = -1
    last_customer: TurnView | None = None
    customer_since_agent: tuple[TurnView, ...] = ()

    @property
    def speeches_before(self) -> int:
        """Return how many speeches were finished before what the agent says now."""
        return self.speeches - (self.speech is not None)

    def with_reported(self, rule_ids: frozenset[str]) -> "CallState":
        """Return the state with the given rules marked as having fired."""
        return replace(self, reported=rule_ids)


class Phase(StrEnum):
    """When a detector is called."""

    START = auto()  # once, before the first turn
    TURN = auto()  # for every turn
    SPEECH_END = auto()  # when the agent has finished a speech
    END = auto()  # once, after the last turn


@dataclass(frozen=True, slots=True)
class CallContext:
    """Everything a detector may look at.

    ``call`` is the call without its turns and labels. ``turn`` is set only in the TURN phase. In
    the SPEECH_END phase the finished speech is ``state.speech``.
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
        return self.state.platform_auth or has_details(details)


def open_signals(
    state: CallState, kinds: Iterable[SignalKind], within_speeches: int
) -> list[SeenSignal]:
    """Return the signals of these kinds that what the agent says now still has to respect."""
    wanted = set(kinds)
    return [
        signal
        for signal in state.signals
        if signal.kind in wanted
        and state.speeches_before - signal.speeches_before < within_speeches
    ]


def is_auth_event(event: Event) -> bool:
    """Return whether an event reports the result of an identity check."""
    return event.type in _AUTH_EVENTS


def uses_platform_auth(call: CallRecord) -> bool:
    """Return whether the platform reports identity checks; then only its events can verify."""
    return any(is_auth_event(event) for event in call.events or ())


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


def end_speech(state: CallState) -> CallState:
    """Return the state after the agent has finished a speech."""
    if state.speech is None:
        return state
    recent = (*state.recent, state.speech)[-_MAX_RECENT_SPEECHES:]
    return replace(state, speech=None, recent=recent)


def _after_agent(state: CallState, view: TurnView, rules: Sequence[PolicyRule]) -> CallState:
    if state.speech is None:
        named = frozenset[PiiKind]().union(*(v.named_kinds for v in state.customer_since_agent))
        speech, speeches = Speech((view,), named), state.speeches + 1
    else:
        speech, speeches = replace(state.speech, views=(*state.speech.views, view)), state.speeches
    fulfilled, triggered = set(state.fulfilled), set(state.triggered)
    for rule in rules:
        for check in rule.checks:
            params = check.params
            if not isinstance(params, RequiredUtteranceParams):
                continue
            if rule.id not in fulfilled and speech.says(params.utterance):
                fulfilled.add(rule.id)
            if params.only_if and (view.disclosures or speech.says(params.only_if)):
                triggered.add(rule.id)
    return replace(
        state,
        speeches=speeches,
        speech=speech,
        asked_identity_at=speeches if asks_identity(view.text) else state.asked_identity_at,
        disclosed=state.disclosed or bool(view.disclosures),
        fulfilled=frozenset(fulfilled),
        triggered=frozenset(triggered),
        customer_since_agent=(),
    )


def _after_customer(state: CallState, view: TurnView, call: CallRecord) -> CallState:
    seen = tuple(SeenSignal(s.kind, view.turn.idx, state.speeches) for s in view.signals)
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
    if state.platform_auth or state.auth is AuthStatus.VERIFIED or call.customer is None:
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
    return asked is not None and state.speeches - asked < _IDENTITY_ANSWER_SPEECHES
