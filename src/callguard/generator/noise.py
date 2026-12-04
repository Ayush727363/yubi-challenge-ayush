"""ASR noise, code-switching, disfluency and turn splitting.

Noise changes how something is written down, never what was said. Slot values are left alone, no
word is dropped, and a turn is split only between two pieces. Labels need no remapping because they
travel with their piece.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from random import Random

from callguard.generator.script import Piece, Script, Segment, Utterance


@dataclass(frozen=True, slots=True)
class NoiseLevel:
    """Probabilities per call (``plain``), per piece, per word and per gap between pieces."""

    plain: float  # no capitals and no punctuation
    filler: float
    stutter: float
    misheard: float
    switched: float
    split: float
    confidence: tuple[float, float]


LEVELS: Mapping[str, NoiseLevel] = {
    "none": NoiseLevel(0.0, 0.0, 0.0, 0.0, 0.0, 0.1, (0.93, 0.99)),
    "light": NoiseLevel(0.5, 0.15, 0.01, 0.04, 0.05, 0.25, (0.80, 0.97)),
    "heavy": NoiseLevel(0.9, 0.35, 0.04, 0.12, 0.10, 0.5, (0.55, 0.90)),
}

# Words without a meaning of their own, so they cannot count as an answer.
FILLERS = ("umm", "uh", "er", "matlab", "yaani", "you know", "woh", "dekhiye")
# What a recogniser writes instead: other words or other spellings. No negation, number, secret or
# name of a fact is in here.
MISHEARD = {
    "their": "there",
    "your": "you're",
    "you're": "your",
    "hear": "here",
    "right": "write",
    "to": "too",
    "loan": "lone",
    "please": "pleased",
    "call": "cold",
    "calling": "falling",
    "main": "mein",
    "mein": "main",
    "hai": "he",
    "hain": "hai",
    "aapka": "apka",
    "aapke": "apke",
    "aapki": "apki",
    "aapko": "apko",
    "hamare": "humare",
    "kripya": "kripaya",
    "karna": "karana",
    "bahut": "bohot",
    "theek": "thik",
    "kijiye": "kijie",
    "dijiye": "dijie",
}
SWITCHED = {
    "please": "zara",
    "today": "aaj",
    "now": "abhi",
    "and": "aur",
    "but": "lekin",
    "because": "kyunki",
    "also": "bhi",
    "aaj": "today",
    "abhi": "now",
    "aur": "and",
    "lekin": "but",
    "parivaar": "family",
    "dhanyavaad": "thank you",
    "kripya": "please",
}
_WORD = re.compile(r"[A-Za-z']+")
_PUNCTUATION = re.compile(r"[.,!?;:]+")


def add_noise(script: Script, level: NoiseLevel, random: Random) -> Script:
    """Return the script as a speech recogniser could have written it down."""
    is_plain = random.random() < level.plain
    utterances: list[Utterance] = []
    for utterance in script.utterances:
        parts: list[list[Piece]] = [[]]
        for piece in utterance.pieces:
            if parts[-1] and random.random() < level.split:
                parts.append([])
            parts[-1].append(_noisy(piece, level, is_plain, random))
        for part in parts:
            confidence = round(random.uniform(*level.confidence), 2)
            utterances.append(replace(utterance, pieces=tuple(part), confidence=confidence))
    return Script(tuple(utterances))


def _noisy(piece: Piece, level: NoiseLevel, is_plain: bool, random: Random) -> Piece:
    def change_word(match: re.Match[str]) -> str:
        word = match[0]
        key = word.lower()
        if key in SWITCHED and random.random() < level.switched:
            return _like(word, SWITCHED[key])
        if key in MISHEARD and random.random() < level.misheard:
            return _like(word, MISHEARD[key])
        return f"{word} {word.lower()}" if random.random() < level.stutter else word

    segments = [s if s.fixed else Segment(_WORD.sub(change_word, s.text)) for s in piece.segments]
    if random.random() < level.filler:
        segments = _insert_filler(segments, random)
    if is_plain:
        segments = [s if s.fixed else Segment(_plain(s.text)) for s in segments]
    return replace(piece, segments=tuple(segments))


def _insert_filler(segments: list[Segment], random: Random) -> list[Segment]:
    """Put a filler between two words of one segment, or in front of everything."""
    filler = random.choice(FILLERS)
    places = [
        (i, m.start())
        for i, s in enumerate(segments)
        if not s.fixed
        for m in re.finditer(" ", s.text)
    ]
    if not places:
        return [Segment(f"{filler} "), *segments]
    i, at = random.choice(places)
    text = segments[i].text
    changed = Segment(f"{text[:at]} {filler}{text[at:]}")
    return [*segments[:i], changed, *segments[i + 1 :]]


def _plain(text: str) -> str:
    return _PUNCTUATION.sub("", text.lower())


def _like(original: str, word: str) -> str:
    return word.capitalize() if original[0].isupper() else word
