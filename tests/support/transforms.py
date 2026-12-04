"""Changes to a call that must not change what is found in it.

They only use the Python standard library, so a mistake in the normalizer cannot hide in them.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from random import Random

from callguard.schema import CallRecord, Speaker, Turn


@dataclass(frozen=True)
class Script:
    """A call being transformed: its turns, and for each the index of the turn it came from."""

    call: CallRecord
    turns: tuple[tuple[Speaker, str, float | None], ...]
    origin: tuple[int | None, ...]

    @classmethod
    def of(cls, call: CallRecord) -> "Script":
        """Start from an unchanged call."""
        turns = tuple((turn.speaker, turn.text, turn.asr_confidence) for turn in call.turns)
        return cls(call, turns, tuple(turn.idx for turn in call.turns))

    def build(self) -> CallRecord:
        """Return the transformed call; events keep pointing at the turn they belonged to."""
        turns = tuple(
            Turn(idx=i, speaker=speaker, text=text, asr_confidence=confidence)
            for i, (speaker, text, confidence) in enumerate(self.turns)
        )
        events = self.call.events
        if events:
            events = tuple(
                event
                if event.at_turn is None
                else event.model_copy(update={"at_turn": self._first(event.at_turn)})
                for event in events
            )
        return self.call.model_copy(update={"turns": turns, "events": events})

    def original(self, turn_idx: int | None) -> int | None:
        """Map a turn of the transformed call back to the original call."""
        return None if turn_idx is None else self.origin[turn_idx]

    def _first(self, turn_idx: int) -> int:
        return self.origin.index(turn_idx) if turn_idx in self.origin else turn_idx


Transform = Callable[[Script, Random], Script]


def _text(change: Callable[[str, Random], str]) -> Transform:
    def apply(script: Script, random: Random) -> Script:
        turns = tuple((speaker, change(text, random), c) for speaker, text, c in script.turns)
        return replace(script, turns=turns)

    return apply


def _without_punctuation(text: str, _: Random) -> str:
    return re.sub(r"(?<=[a-zA-Z])[.,!?;:](?=\s|$)", "", text)


def _with_fillers(text: str, random: Random) -> str:
    words = []
    for word in text.split(" "):
        words += [random.choice(["umm,", "uh", "hmm", "er,"])] if random.random() < 0.3 else []
        words.append(word)
    return " ".join(words)


def _with_odd_spaces(text: str, random: Random) -> str:
    return re.sub(" ", lambda _: random.choice([" ", "  ", "\n", "\t ", " "]), text)


_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()


def _in_words(n: int) -> str:
    for size, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{_in_words(n // size)} {name}" + (
                f" {_in_words(n % size)}" if n % size else ""
            )
    if n >= 20:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    return _ONES[n]


_AMOUNT = re.compile(r"(?<![\d/.,-])\d{1,2}(?:,\d{2})*,\d{3}(?![\d,.]|-\d)")
_CODE = re.compile(r"(?<![\w/.,:-])\d{3,}(?![\w/,%:-]|\.\d)")


def _amounts_in_words(text: str, _: Random) -> str:
    return _AMOUNT.sub(lambda m: _in_words(int(m.group().replace(",", ""))), text)


def _western_grouping(text: str, _: Random) -> str:
    return _AMOUNT.sub(lambda m: f"{int(m.group().replace(',', '')):,}", text)


def _codes_spelled(text: str, _: Random) -> str:
    """Read digit groups out one by one: 4821 is "four eight two one"."""
    return _CODE.sub(lambda m: " ".join(_ONES[int(digit)] for digit in m.group()), text)


def _split_at_sentences(script: Script, random: Random) -> Script:
    """Cut turns where a sentence ends, as a recogniser does at a pause."""
    turns, origin = [], []
    for (speaker, text, confidence), source in zip(script.turns, script.origin, strict=True):
        for piece in re.split(r"(?<=[a-zA-Z][.?!])\s+", text):
            if turns and origin[-1] == source and random.random() < 0.3:
                turns[-1] = (speaker, f"{turns[-1][1]} {piece}", confidence)
                continue
            turns.append((speaker, piece, confidence))
            origin.append(source)
    return replace(script, turns=tuple(turns), origin=tuple(origin))


def _with_backchannel(script: Script, random: Random) -> Script:
    """Let the customer murmur after the agent has finished speaking."""
    turns, origin = list(script.turns), list(script.origin)
    ends = [
        i + 1
        for i, (speaker, _, _) in enumerate(turns)
        if speaker is Speaker.AGENT and (i + 1 == len(turns) or turns[i + 1][0] is not speaker)
    ]
    if ends:
        at = random.choice(ends)
        turns.insert(at, (Speaker.CUSTOMER, random.choice(["hmm", "achha", "ok"]), None))
        origin.insert(at, None)
    return replace(script, turns=tuple(turns), origin=tuple(origin))


def _other_confidence(script: Script, random: Random) -> Script:
    turns = tuple((speaker, text, round(random.random(), 2)) for speaker, text, _ in script.turns)
    return replace(script, turns=turns)


TRANSFORMS: dict[str, Transform] = {
    "upper case": _text(lambda text, _: text.upper()),
    "lower case": _text(lambda text, _: text.lower()),
    "title case": _text(lambda text, _: text.title()),
    "no punctuation": _text(_without_punctuation),
    "fillers": _text(_with_fillers),
    "odd spaces": _text(_with_odd_spaces),
    "amounts in words": _text(_amounts_in_words),
    "western grouping": _text(_western_grouping),
    "codes spelled out": _text(_codes_spelled),
    "split turns": _split_at_sentences,
    "backchannel": _with_backchannel,
    "other ASR confidence": _other_confidence,
}
