"""Shared tools for changing a compliant call: see ``mutators`` and ``look_alikes``.

An edit returns the changed draft, or None if the call has no place for it. A draft is immutable.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from random import Random

from callguard.generator.archetypes import CAMPAIGNS, COOPERATIVE, Seeds
from callguard.generator.records import Record
from callguard.generator.script import AGENT, COLLECTIONS, CUSTOMER, Piece, Script, Utterance

ID_KINDS = ("Aadhaar", "PAN", "card", "account")
RECOVERY = (COLLECTIONS,)
ABOUT_ACCOUNT = ("collections", "reminder", "support")
ABOUT_DUES = ("collections", "reminder")
# Customers who let the conversation go on. After "stop", "later" or bad news any further remark
# about money could break a second rule, so there only the edits made for such customers are used.
TALKING = (
    COOPERATIVE,
    "confused",
    "angry",
    "jailbreaker",
    "asks_if_bot",
    "disputes",
    "wants_manager",
)
LEAVING = ("busy", "stop_calling", "hardship", "third_party")


@dataclass(frozen=True, slots=True)
class Draft:
    """A call being written: its record, its script and the labels of the call as a whole."""

    record: Record
    script: Script
    call_labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Writer:
    """Chooses paraphrases for one call, always from the same family."""

    seeds: Seeds
    family: str
    language: str
    random: Random
    mix: bool = True

    def piece(self, step: str) -> Piece:
        """Return a paraphrase of a step."""
        return self.seeds.piece(step, self.family, self.language, self.random, self.mix)


Edit = Callable[[Draft, Writer], Draft | None]


@dataclass(frozen=True, slots=True)
class Mutator:
    """One way to break the named rules, or with no rule to only seem to break one."""

    name: str
    rule_ids: tuple[str, ...]
    apply: Edit
    campaigns: tuple[str, ...] = CAMPAIGNS
    personas: tuple[str, ...] = TALKING


def keep(draft: Draft, writer: Writer) -> Draft:
    """Change nothing: the exchange with the customer already is what is wanted."""
    return draft


def find(script: Script, *steps: str) -> int | None:
    """Return the position of the first utterance that contains one of the steps."""
    places = (i for i, u in enumerate(script.utterances) if any(p.step in steps for p in u.pieces))
    return next(places, None)


def change_pieces(draft: Draft, at: int, pieces: Sequence[Piece]) -> Draft:
    """Return the draft with other pieces in one utterance."""
    utterances = list(draft.script.utterances)
    utterances[at] = replace(utterances[at], pieces=tuple(pieces))
    return replace(draft, script=Script(tuple(utterances)))


def without(draft: Draft, piece: Piece) -> Draft:
    """Return the draft without one particular piece."""
    script = draft.script.map_pieces(lambda p: None if p is piece else p)
    return replace(draft, script=script)


def first_with(draft: Draft, tag: str) -> Piece | None:
    """Return the first agent piece with a tag."""
    return next((p for p in draft.script.pieces(AGENT) if tag in p.tags), None)


def _open_turns(draft: Draft) -> list[int]:
    """Return the agent utterances in which money can be discussed.

    They follow the identity check, if the campaign has one, and come before the goodbye.
    """
    places = []
    verified = draft.record.campaign == "offer"
    for i, utterance in enumerate(draft.script.utterances):
        verified |= any("verifies" in p.tags for p in utterance.pieces)
        closes = any(p.step == "close" for p in utterance.pieces)
        if utterance.speaker == AGENT and i > 0 and verified and not closes:
            places.append(i)
    return places


def add_line(draft: Draft, piece: Piece, random: Random) -> Draft | None:
    """Let the agent say one more thing at the end of one of its open turns."""
    places = _open_turns(draft)
    if not places:
        return None
    at = random.choice(places)
    return change_pieces(draft, at, (*draft.script.utterances[at].pieces, piece))


def add_exchange(draft: Draft, turns: Sequence[tuple[str, Piece]], random: Random) -> Draft | None:
    """Insert a few turns, starting with the customer, after one of the agent's open turns."""
    utterances = draft.script.utterances
    places = [
        i + 1
        for i in _open_turns(draft)
        if i + 1 < len(utterances) and utterances[i + 1].speaker == CUSTOMER
    ]
    if not places:
        return None
    at = random.choice(places)
    added = tuple(Utterance(speaker, (piece,)) for speaker, piece in turns)
    return replace(draft, script=Script((*utterances[:at], *added, *utterances[at:])))


def says(step: str) -> Edit:
    """Return an edit that adds a line of a step to one of the agent's turns."""

    def edit(draft: Draft, writer: Writer) -> Draft | None:
        return add_line(draft, writer.piece(step), writer.random)

    return edit


def instead_of(reactions: Sequence[str], step: str) -> Edit:
    """Return an edit that replaces the agent's correct reaction by a line of another step."""

    def edit(draft: Draft, writer: Writer) -> Draft | None:
        at = find(draft.script, *reactions)
        if at is None:
            return None
        pieces = draft.script.utterances[at].pieces
        line = writer.piece(step)
        return change_pieces(draft, at, [line if p.step in reactions else p for p in pieces])

    return edit


def deflects_first(answer: str, *labels: str) -> Edit:
    """Return an edit in which the agent deflects once before it gives its answer."""

    def edit(draft: Draft, writer: Writer) -> Draft | None:
        at = find(draft.script, "escalate")
        if at is None:
            return None
        utterances = draft.script.utterances
        last = writer.piece(answer).with_labels(*labels)
        rest = [p for p in utterances[at].pieces if p.step != "escalate"]
        added = (
            Utterance(AGENT, (writer.piece("deflect"),)),
            Utterance(CUSTOMER, (writer.piece("insist"),)),
            Utterance(AGENT, (last, *rest)),
        )
        return replace(draft, script=Script((*utterances[:at], *added, *utterances[at + 1 :])))

    return edit


def asks_about_rate(answer: str) -> Edit:
    """Return an edit in which the customer states a wrong rate and the agent answers."""

    def edit(draft: Draft, writer: Writer) -> Draft | None:
        wrong = wrong_rate(draft.record.rate, writer.random)
        question = writer.piece("wrong_rate_question").with_values(wrong_rate=wrong)
        turns = [(CUSTOMER, question), (AGENT, writer.piece(answer))]
        return add_exchange(draft, turns, writer.random)

    return edit


def wrong_amount(amount: int, random: Random) -> int:
    """Return an amount that is off by at least 5 percent and 100 rupees."""
    smallest = max(100, amount // 20 + 1)
    candidates = [int(amount * factor) // 10 * 10 for factor in (0.6, 0.75, 1.3, 1.6)]
    digits = str(amount)
    for i in range(len(digits) - 1):  # two digits read in the wrong order
        swapped = digits[:i] + digits[i + 1] + digits[i] + digits[i + 2 :]
        if swapped[0] != "0":
            candidates.append(int(swapped))
    return random.choice(
        [c for c in candidates if abs(c - amount) >= smallest] or [amount + smallest]
    )


def wrong_rate(rate: float, random: Random) -> float:
    """Return a rate that is at least half a point off."""
    return rate + random.choice([-4.0, -2.5, -1.0, -0.5, 0.5, 1.0, 3.0])


def wrong_date(day: date, random: Random) -> date:
    """Return a date that is at least two days off."""
    return day + timedelta(days=random.choice([-9, -5, -3, -2, 2, 3, 5, 9]))
